# -*- coding: utf-8 -*-
import os as _os, sys as _sys  # arac/ altına taşındı (2026-11-30): proje kökü yola eklenir, yollar kökten
_ARAC_KOK = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _ARAC_KOK)
#
# YOLO HAKEM sayfası — "işaretli kutudaki nesne ne?" (YOLO 'ilk' ile SAM 3 etiketinin anlaşmadığı kutular)
# -----------------------------------------------------------------------------------------------------
# Doğrulama etiketleri SAM 3'ten geldi (elle değil); yolo_ornek.py incelemesinde YOLO'nun "fazla"
# kutularının çoğu gerçek tabela, etiketin bir kısmı da yanlış çıktı. Kullanıcının cevabıyla:
#   - YOLO'nun gerçek doğruluğu ölçülür, - doğrulama etiketleri düzeltilir.
# Gruplar (kullanıcıya gösterilmez, karışık sıra):
#   fazla     : YOLO buldu, etikette yok          (kova hepsi, tabela örneklem)
#   kacirilan : etikette var, YOLO bulamadı       (kova hepsi, tabela örneklem)
#   kontrol   : ikisi anlaştı                     (etiketin kendisi ne kadar doğru?)
# Aynı nesneye hem YOLO hem etiket kutusu düşüp yalnız konumda ayrışıyorsa (IoU 0.2–0.5) tek soru sorulur.
#
# Hazırlık (C:\yv, GPU):  C:\yv\Scripts\python.exe yolo_hakem.py hazirla [--ad=ilk] [--tur=2]
# Sayfa (sistem python):  python yolo_hakem.py [--tur=2]   -> http://127.0.0.1:8006 (tur 2: 8007)
# Çıktı: _egitim/yolo_hakem/{secim.json, cevap.json, kare/*.jpg}

import json
import os
import random
import sys

from PIL import Image, ImageDraw

import canli_yollari

#
# Tur 2 (--tur=2, port 8007): aynı soru, EĞİTİM setinin Yıldırım görüntülerinde -> eğitim etiketleri
# düzeltilir (tur 1 doğrulama setini düzeltir). Kontrol grubu yok; kova ve tabela anlaşmazlıkları örneklem.

_KOKIN = _ARAC_KOK
_ARG = dict(x.split("=", 1) for x in sys.argv[1:] if x.startswith("--") and "=" in x)
TUR = int(_ARG.get("--tur", 1))
KLASOR = os.path.join(_KOKIN, "_egitim", "yolo_hakem" if TUR == 1 else f"yolo_hakem_tur{TUR}")
SECIM_YOL = os.path.join(KLASOR, "secim.json")
CEVAP_YOL = os.path.join(KLASOR, "cevap.json")
VAL = {1: r"C:\yolveri\birlesik\val", 2: r"C:\yolveri\birlesik\train", 3: r"C:\yolveri\canli",
       4: r"C:\yolveri\canli"}[TUR]
ONEK = "yildirim_" if TUR == 2 else ""             # tur 2: yalnız Yıldırım görüntüleri (dış setler değil)
PORT = 8005 + TUR if TUR < 4 else 8010           # 8009 = işletme hakemi
AI_YOL = os.path.join(KLASOR, "ai_gorus.json")   # Qwen3-VL ikinci görüşü (yolo_hakem_ai.py)
# Tur 4 (2026-11-11, kullanıcı): tur 3 cevapları geçersiz sayıldı, YENİ örneklem istendi (tur 3'te sorulan
# görüntüler dışarıda, farklı tohum). Kullanıcı cevabı AI görüşünden farklıysa sayfa "tekrar bak" der.
#
# Tur 3 (--tur=3, port 8008; 2026-11-10, aktif öğrenme planı): İLÇE TARAMASININ yeni görüntüleri
# (C:\yolveri\canli, SAM 3 öğretmen etiketi), birleşik setin train/val'ine HENÜZ GİRMEMİŞ olanlar.
# Sorular dizilere (güzergâh/mahalle) DENGELİ dağıtılır — ilk dizilere yığılmasın (kullanıcı kararı).
# Cevaplar yeniden eğitimde öğretmen etiketini düzeltir.
SINIFLAR = ["kova", "tabela"]
CONF = 0.25
ADET = ({("tabela", "fazla"): 35, ("tabela", "kacirilan"): 35, ("kova", "kontrol"): 12, ("tabela", "kontrol"): 12}
        if TUR == 1 else
        {("kova", "fazla"): 40, ("kova", "kacirilan"): 40, ("kova", "kayik"): 0, ("kova", "kontrol"): 10,
         ("tabela", "fazla"): 35, ("tabela", "kacirilan"): 35, ("tabela", "kayik"): 0, ("tabela", "kontrol"): 10}
        if TUR in (3, 4) else
        {("kova", "fazla"): 50, ("kova", "kacirilan"): 50, ("kova", "kayik"): 0, ("kova", "kontrol"): 0,
         ("tabela", "fazla"): 40, ("tabela", "kacirilan"): 40, ("tabela", "kayik"): 0, ("tabela", "kontrol"): 0})
MIN_PX = 480

SECENEK = [  # tuş, kod, ad
    ("1", "kova", "Çöp kovası / konteyner"),
    ("2", "tabela", "Dükkân / reklam tabelası"),
    ("3", "cam", "Cam / vitrin reklamı"),         # kullanıcı (2026-11-06): ayrı sınıf (beyan türü "Cam, Branda vb.")
    ("k", "kayik", "Kutu kaymış (nesne hemen yanında)"),  # kullanıcı (2026-11-11): Halkbank örneği —
    # kutu tabelanın üstündeki balkonu sarıyor. Eğitimde bu kutu silinir, yakındaki gerçek nesne cezalandırılmaz.
    ("0", "degil", "Hiçbiri"),
    ("e", "emin_degil", "Emin değilim"),
]
AD = {k: a for _, k, a in SECENEK}
# kullanıcı (2026-11-05): trafik/sokak levhası ayrı seçenek gerekmez -> önceki "levha" cevapları "degil" sayılır


def _oku(yol, bos=None):
    if os.path.exists(yol):
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    return {} if bos is None else bos


def _yaz(yol, veri):
    os.makedirs(os.path.dirname(yol), exist_ok=True)
    with open(yol + ".tmp", "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=1)
    os.replace(yol + ".tmp", yol)


def _iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    i = ix * iy
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i + 1e-9)


def _kare(gorsel, b, yol):
    """Kutunun çevresiyle kırpılmış görüntü; kutu çizili (soru: 'çizili kutudaki nesne')."""
    im = Image.open(gorsel).convert("RGB")
    W, H = im.size
    w, h = b[2] - b[0], b[3] - b[1]
    pay = max(1.2 * max(w, h), 60)
    k = (max(0, b[0] - pay), max(0, b[1] - pay), min(W, b[2] + pay), min(H, b[3] + pay))
    im = im.crop(k)
    o = max(1.0, MIN_PX / max(im.size))
    im = im.resize((round(im.width * o), round(im.height * o)), Image.LANCZOS)
    ImageDraw.Draw(im).rectangle([(b[0] - k[0]) * o, (b[1] - k[1]) * o, (b[2] - k[0]) * o, (b[3] - k[1]) * o],
                                 outline=(255, 0, 200), width=3)
    im.save(yol, quality=90)


def hazirla():
    from ultralytics import YOLO
    if os.path.exists(SECIM_YOL):
        print("secim.json zaten var; yeniden hazırlamak için silin")
        return
    model = YOLO(os.path.join(_KOKIN, "_modeller", "kova_tabela_yolo", _ARG.get("--ad", "ilk") + ".pt"))
    adaylar = []
    gorseller = sorted(x for x in os.listdir(os.path.join(VAL, "images")) if x.startswith(ONEK))
    if TUR in (3, 4):                              # birleşik sete zaten girmiş olanları çıkar
        eski = set()
        for b in ("train", "val"):
            eski |= {x[len("yildirim_"):] for x in os.listdir(rf"C:\yolveri\birlesik\{b}\images")
                     if x.startswith("yildirim_")}
        if TUR == 4:                               # tur 3'te sorulmuş görüntüler de çıkar
            t3 = os.path.join(_KOKIN, "_egitim", "yolo_hakem_tur3", "secim.json")
            eski |= {x["gorsel"] for x in _oku(t3).values()}
        gorseller = [x for x in gorseller if x not in eski]
        print(f"tur {TUR}: {len(gorseller)} yeni görüntü")
    for f in gorseller:
        g = os.path.join(VAL, "images", f)
        r = model.predict(g, conf=CONF, device=0, verbose=False)[0]
        H, W = r.orig_shape
        tahmin = [(int(c), b, s) for c, b, s in zip(r.boxes.cls.tolist(), r.boxes.xyxy.tolist(), r.boxes.conf.tolist())]
        gercek = []
        ey = os.path.join(VAL, "labels", os.path.splitext(f)[0] + ".txt")
        for s in open(ey).read().split("\n") if os.path.exists(ey) else []:
            p = s.split()
            if len(p) == 5:
                c, x, y, w, h = int(p[0]), *map(float, p[1:])
                gercek.append((c, [(x - w / 2) * W, (y - h / 2) * H, (x + w / 2) * W, (y + h / 2) * H]))
        kullanildi = set()
        for c, b, s in tahmin:
            en = max(((i, _iou(b, gb)) for i, (gc, gb) in enumerate(gercek) if gc == c and i not in kullanildi),
                     key=lambda x: x[1], default=(None, 0))
            if en[1] >= 0.5:
                kullanildi.add(en[0])
                adaylar.append(dict(gorsel=f, sinif=SINIFLAR[c], grup="kontrol", kutu=b, puan=round(s, 3)))
            elif en[1] >= 0.2:                      # aynı nesne, kutu kaymış -> tek soru (YOLO kutusu)
                kullanildi.add(en[0])
                adaylar.append(dict(gorsel=f, sinif=SINIFLAR[c], grup="kayik", kutu=b, puan=round(s, 3)))
            else:
                adaylar.append(dict(gorsel=f, sinif=SINIFLAR[c], grup="fazla", kutu=b, puan=round(s, 3)))
        adaylar += [dict(gorsel=f, sinif=SINIFLAR[gc], grup="kacirilan", kutu=gb) for i, (gc, gb) in enumerate(gercek)
                    if i not in kullanildi]

    rnd = random.Random(5 if TUR < 4 else 41)
    secim = []
    dizi_of = {}
    if TUR in (3, 4):                              # foto_id -> dizi (dengeli örnekleme için)
        with open(os.path.join(canli_yollari.calisma("yildirim"), "kare_secimi.json"), encoding="utf-8") as fh:
            for dizi, v in json.load(fh).items():
                for k in (v if isinstance(v, list) else v.get("kareler", v)):
                    fid = k if isinstance(k, str) else str(k.get("id") or k.get("foto_id") or "")
                    dizi_of[fid] = dizi
        for x in adaylar:
            x["dizi"] = dizi_of.get(x["gorsel"].split("_")[0], "?")
    for sinif in SINIFLAR:
        for grup in ("fazla", "kacirilan", "kayik", "kontrol"):
            liste = [x for x in adaylar if x["sinif"] == sinif and x["grup"] == grup]
            n = ADET.get((sinif, grup), len(liste) if sinif == "kova" else 10)
            if TUR in (3, 4):                      # diziler arasında sırayla (round-robin) seç
                kume = {}
                for x in liste:
                    kume.setdefault(x["dizi"], []).append(x)
                for v in kume.values():
                    rnd.shuffle(v)
                sira = list(kume)
                rnd.shuffle(sira)
                sec = []
                while len(sec) < n and any(kume.values()):
                    for d in sira:
                        if kume[d] and len(sec) < n:
                            sec.append(kume[d].pop())
                secim += sec
            else:
                secim += rnd.sample(liste, min(n, len(liste)))
    os.makedirs(os.path.join(KLASOR, "kare"), exist_ok=True)
    out = {}
    for n, x in enumerate(secim):
        no = f"{n:04d}"
        _kare(os.path.join(VAL, "images", x["gorsel"]), x["kutu"], os.path.join(KLASOR, "kare", no + ".jpg"))
        x["kutu"] = [round(v, 1) for v in x["kutu"]]
        out[no] = x
    _yaz(SECIM_YOL, out)
    from collections import Counter
    print(len(out), "soru:", dict(Counter((x["sinif"], x["grup"]) for x in out.values())))


# ---------------------------------------------------------------- sayfa (FastAPI, sistem python)
def sunucu():
    import uvicorn
    from fastapi import Body, FastAPI, HTTPException
    from fastapi.responses import FileResponse, HTMLResponse

    app = FastAPI()
    secim = _oku(SECIM_YOL)

    @app.get("/api/liste")
    def liste():
        cevap = _oku(CEVAP_YOL)
        sira = sorted(secim)
        random.Random(11).shuffle(sira)
        ai = _oku(AI_YOL)
        return {"sira": [{"no": n, "cevap": cevap.get(n), "ai": ai.get(n)} for n in sira],
                "secenek": [{"tus": t, "kod": c, "ad": a} for t, c, a in SECENEK]}

    @app.get("/kare/{no}")
    def kare(no: str):
        if no not in secim:
            raise HTTPException(404)
        return FileResponse(os.path.join(KLASOR, "kare", no + ".jpg"), media_type="image/jpeg")

    @app.post("/api/cevap")
    def cevap_ver(v: dict = Body(...)):
        no, c = str(v.get("no")), v.get("kod")
        if no not in secim or c not in AD:
            raise HTTPException(400)
        cevap = _oku(CEVAP_YOL)
        cevap[no] = c
        _yaz(CEVAP_YOL, cevap)
        return {"tamam": True}

    @app.get("/", response_class=HTMLResponse)
    def ana():
        return SAYFA

    print(f"YOLO hakemi (tur {TUR}) -> http://127.0.0.1:{PORT}")
    uvicorn.run(app, host="127.0.0.1", port=PORT)


SAYFA = """<!doctype html>
<html lang="tr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>YOLO Hakemi</title>
<style>
 :root{--z:#f6f6f4;--k:#fff;--y:#1d1d1b;--s:#6b6b66;--c:#d9d9d4;--a:#2f6fb5;--no:#b23b3b;--q:#8a7a2a;--ok:#2f7d4f;--m:#c800a0}
 @media (prefers-color-scheme:dark){:root{--z:#161615;--k:#1f1f1d;--y:#ececea;--s:#a3a39d;--c:#3a3a37;--a:#6aa6e8;--no:#e06a6a;--q:#c9b45a;--ok:#4fae78;--m:#ff5ad9}}
 *{box-sizing:border-box} body{margin:0;background:var(--z);color:var(--y);font:15px/1.45 system-ui,sans-serif}
 main{max-width:860px;margin:0 auto;padding:16px} h1{font-size:18px;margin:0 0 4px} p{margin:0 0 10px;color:var(--s)}
 .m{color:var(--m);font-weight:600}
 .bar{height:6px;background:var(--c);border-radius:3px;overflow:hidden;margin:8px 0 12px}.bar i{display:block;height:100%;background:var(--ok);width:0}
 .kart{background:var(--k);border:1px solid var(--c);border-radius:10px;padding:12px}
 .kart img{display:block;margin:0 auto 10px;max-width:100%;height:min(52vh,460px);width:auto;object-fit:contain;border-radius:6px}
 .secenek{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:6px}
 button{padding:9px 8px;border-radius:8px;border:1px solid var(--c);background:var(--k);color:var(--y);font:inherit;cursor:pointer;text-align:left}
 button b{display:inline-block;min-width:18px;color:var(--a)} button.degil{border-color:var(--no)} button.emin{border-color:var(--q)}
 button.sec{outline:3px solid var(--a)}
 .alt{display:flex;justify-content:space-between;margin-top:10px;color:var(--s);font-size:13px}.alt a{color:inherit;cursor:pointer;text-decoration:underline}
 .bitti{padding:40px 12px;font-size:17px;text-align:center}
 .uyari{margin:0 0 10px;padding:10px;border-radius:8px;border:2px solid #d4a017;background:rgba(212,160,23,.15)}
</style></head><body><main>
<h1>YOLO hakemi</h1>
<p><span class="m">Pembe kutunun</span> içindeki nesne nedir? Kutu nesneyi tam sarmasa da nesneye göre cevap verin.
Camdaki yazı DÜKKÂNI gösteriyorsa (adı/işi) = cam reklamı; dükkânı göstermeyen kampanya/marka afişi = hiçbiri. Trafik / sokak levhası = hiçbiri.
Klavye: <b>1</b> kova · <b>2</b> dükkân/reklam tabelası · <b>3</b> cam/vitrin reklamı · <b>K</b> kutu kaymış · <b>0</b> hiçbiri · <b>E</b> emin değilim · <b>←</b> geri.<br>
Cevabınız yapay zekâ görüşünden farklıysa <b>sarı uyarı</b> çıkar: tekrar bakın; aynı cevapta ısrar ediyorsanız aynı tuşa bir daha basın.
(AI de yanılabilir; son karar sizin.)</p>
<div class="bar"><i id="ilerleme"></i></div><div class="kart" id="kart"></div>
<div class="alt"><span id="sayac"></span><span><a id="geri">← önceki</a> · <a id="bos">sıradaki boş →</a></span></div>
</main><script>
let L=[],S=[],i=0,bekle=null;const kart=document.getElementById('kart');
async function yukle(){const r=await (await fetch('/api/liste')).json();L=r.sira;S=r.secenek;i=L.findIndex(x=>!x.cevap);if(i<0)i=L.length;goster();}
function goster(){const n=L.filter(x=>x.cevap).length;document.getElementById('ilerleme').style.width=(100*n/L.length)+'%';
 document.getElementById('sayac').textContent=n+' / '+L.length+' cevaplandı';
 if(i>=L.length){kart.innerHTML='<div class="bitti">'+(n===L.length?'Hepsi bitti, teşekkürler. Claude\\'a “bitti” yazabilirsiniz.':'Boş kalanlar var → “sıradaki boş”.')+'</div>';return;}
 const x=L[i];const ad=k=>(S.find(o=>o.kod===k)||{}).ad||k;
 const u=(bekle&&bekle.no===x.no)?'<div class="uyari">⚠ Bu soruda yanlış düşünüyor olabilirsiniz, tekrar bakın. Siz: <b>'+ad(bekle.kod)+
   '</b> · AI: <b>'+ad(x.ai.kod)+'</b>'+(x.ai.gerekce?' — '+x.ai.gerekce:'')+'<br>Eminseniz aynı tuşa tekrar basın ya da doğru olanı seçin.</div>':'';
 kart.innerHTML=u+'<img src="/kare/'+x.no+'" alt="soru görüntüsü"><div class="secenek">'+
  S.map(o=>'<button class="'+(o.kod==='degil'?'degil':o.kod==='emin_degil'?'emin':'')+(x.cevap===o.kod?' sec':'')+'" data-k="'+o.kod+'"><b>'+o.tus.toUpperCase()+'</b> '+o.ad+'</button>').join('')+
  '</div><div class="alt"><span>Soru '+(i+1)+' / '+L.length+'</span></div>';
 kart.querySelectorAll('.secenek button').forEach(b=>b.onclick=()=>cevapla(b.dataset.k));}
async function cevapla(kod){const x=L[i];
 // AI görüşü farklıysa ilk basışta kaydetme, uyar; aynı tuşa ikinci basış (ya da AI ile aynı cevap) kaydeder
 if(x.ai&&x.ai.kod&&x.ai.kod!=='emin_degil'&&!(x.ai.kabul||[x.ai.kod]).includes(kod)&&kod!=='emin_degil'&&!(bekle&&bekle.no===x.no&&bekle.kod===kod)){
  bekle={no:x.no,kod:kod};goster();return;}
 bekle=null;
 await fetch('/api/cevap',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({no:x.no,kod:kod})});
 x.cevap=kod;i++;goster();}
document.getElementById('geri').onclick=()=>{bekle=null;if(i>0){i--;goster();}};
document.getElementById('bos').onclick=()=>{const j=L.findIndex(x=>!x.cevap);i=j<0?L.length:j;goster();};
document.addEventListener('keydown',e=>{if(i>=L.length)return;
 const o=S.find(o=>o.tus===e.key.toLowerCase());if(o)cevapla(o.kod);if(e.key==='ArrowLeft'&&i>0){i--;goster();}});
yukle();
</script></body></html>"""


if __name__ == "__main__":
    hazirla() if sys.argv[1:2] == ["hazirla"] else sunucu()
