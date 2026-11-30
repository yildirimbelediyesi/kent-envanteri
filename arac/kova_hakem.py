# -*- coding: utf-8 -*-
import os as _os, sys as _sys  # arac/ altına taşındı (2026-11-30): proje kökü yola eklenir, yollar kökten
_ARAC_KOK = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _ARAC_KOK)
#
# Kova HAKEM sayfası — "kova mı, hangi biçim?" (ilçe taraması nesneleri; YOLO eğitimi + sınavı)
# -------------------------------------------------------------------------------------------
# Kullanıcı isteği (2026-11-04): 3 gruptan 50'şer kritik soru; kullanıcının cevabı yapay zekâyla
# (Yıldırım AI v3) çelişirse sistem gerekçesini açıklar ve "emin misiniz? bu X olabilir" diye
# ikinci kez sorar. Gruplar kullanıcıya GÖSTERİLMEZ (karışık sıra):
#   supheli : AI kova değil / göremiyorum dedi, biçim belirsiz, SAM 3 puanı düşük ya da az gözlem
#   yeni    : envanterde olmayan ve AI'nın kova dediği (gerçek mi, yanlış alarm mı?)
#   kontrol : envanterle eşleşen, AI'nın emin olduğu (AI'nın doğruluğunu ölçmek için)
#
# Girdi : _arsiv/canli_eski/yildirim/nesneler_zengin.geojson (eski _canli/yildirim; canli_yollari.calisma), kova_ai.json (canli_zenginlestir.py --sinif=kova)
# Çıktı : _egitim/kova_hakem/secim.json, cevap.json
# Çalıştırma: python kova_hakem.py   -> http://127.0.0.1:8005

import json
import os
import random

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse

import canli_yollari

_KOKIN = _ARAC_KOK
TARAMA = canli_yollari.calisma("yildirim")            # 2026-11-30: _arsiv/canli_eski/yildirim (taşındı)
KLASOR = os.path.join(_KOKIN, "_egitim", "kova_hakem")
SECIM_YOL = os.path.join(KLASOR, "secim.json")
CEVAP_YOL = os.path.join(KLASOR, "cevap.json")
GRUP_ADET = 50

SECENEK = [  # tuş, kod, ad, ayırt edici işaret (gerekçe açıklamasında kullanılır)
    ("1", "metal_konteyner", "Metal konteyner", "büyük, 4 tekerlekli, yukarı açılan kapaklı metal gövde"),
    ("2", "tekerlekli_plastik", "Tekerlekli plastik kova", "2 tekerlekli, kapaklı plastik kova"),
    ("3", "direk_kovasi", "Direk kovası", "direğe ya da duvara asılı küçük kova; renk (turuncu, sarı…) ve malzeme (plastik, delikli metal) değişebilir"),
    ("4", "park_kovasi", "Park kovası", "ahşap çıtalı silindir (direğe takılı olsa bile) ya da ayaklı / çerçeveli metal silindir"),
    ("5", "can_kumbara", "Çan cam kumbarası", "çan / şişe biçimli, üstte yuvarlak delikler, çoğu yeşil-beyaz 'CAM' logolu; boyalı-desenli olabilir"),
    ("6", "giyim_kumbarasi", "Giyim kumbarası", "insan boyunda uzun kutu, çoğu ev biçimli çatılı, önde kıyafet atma kapağı; renk değişir"),
    ("7", "kutu_kumbara", "Geri dönüşüm kumbarası", "bel-göğüs boyunda geniş kutu, bombeli ya da döner kapaklı ağız, çoğu mavi; çatısız"),
    ("8", "yeralti", "Yeraltı konteyneri", "yeraltı konteynerinin yer üstündeki atma ağzı"),
    ("9", "diger", "Diğer kova", "listede olmayan bir kova biçimi"),
    ("0", "degil", "Kova değil", "pano, dolap, kasa vb.; tekerlek ya da atma ağzı yok"),
    ("e", "emin_degil", "Emin değilim", ""),
]
AD = {k: a for _, k, a, _ in SECENEK}
ISARET = {k: i for _, k, _, i in SECENEK}

app = FastAPI()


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


def _kovalar():
    # adresler henüz yazılmadıysa ham tarama çıktısı (adres sonra görünür)
    gj = _oku(os.path.join(TARAMA, "nesneler_zengin.geojson")) or _oku(os.path.join(TARAMA, "nesneler.geojson"),
                                                                        {"features": []})
    ai = _oku(os.path.join(TARAMA, "kova_ai.json"))
    return {str(f["properties"]["no"]): (f["properties"], ai.get(str(f["properties"]["no"]), {}))
            for f in gj["features"] if f["properties"]["sinif"] == "kova"}


def _ai_etiket(s):
    """AI sonucu -> seçenek kodu ('degil', biçim kodu, 'kova' (biçimsiz) ya da 'belirsiz')."""
    if s.get("durum") == "cop_degil":
        return "degil"
    if s.get("durum") == "tamam":
        return s.get("bicim") or "kova"
    return "belirsiz"


def secim_yap():
    if os.path.exists(SECIM_YOL):
        return _oku(SECIM_YOL)
    k = _kovalar()
    rnd = random.Random(4)
    supheli = [n for n, (p, s) in k.items()
               if _ai_etiket(s) in ("degil", "belirsiz", "kova", "diger")
               or p.get("en_yuksek_puan", 1) < 0.6 or p.get("gozlem", 9) <= 2]
    supheli.sort(key=lambda n: (_ai_etiket(k[n][1]) != "degil", rnd.random()))   # önce "kova değil"ler
    supheli = supheli[:GRUP_ADET]
    kalan = [n for n in k if n not in supheli]
    yeni = [n for n in kalan if k[n][0].get("envanter") == "yeni_aday" and _ai_etiket(k[n][1]) not in ("degil", "belirsiz")]
    kontrol = [n for n in kalan if k[n][0].get("envanter") == "eslesti" and k[n][0].get("gozlem", 0) >= 3
               and _ai_etiket(k[n][1]) not in ("degil", "belirsiz")]
    secim = {n: "supheli" for n in supheli}
    secim.update({n: "yeni" for n in rnd.sample(yeni, min(GRUP_ADET, len(yeni)))})
    secim.update({n: "kontrol" for n in rnd.sample(kontrol, min(GRUP_ADET, len(kontrol)))})
    _yaz(SECIM_YOL, secim)
    return secim


def _gerekce(ai, s, cevap):
    nesne = s.get("nesne") or "tanım yok"
    if ai == "degil":
        return (f"Sistem bunu <b>kova değil</b> olarak gördü: “{nesne}”. Kovada tekerlek, atma ağzı ya da "
                f"üstten açılan kapak olur; elektrik panosu ise beton kaide üstünde, önden kapılıdır.")
    if cevap == "degil":
        bic = AD.get(ai, "kova")
        return (f"Sistem bunu <b>{bic}</b> olarak gördü: “{nesne}”."
                + (f" Ayırt edici işaret: {ISARET[ai]}." if ai in ISARET and ISARET[ai] else ""))
    return (f"Sistem bunu <b>{AD.get(ai, ai)}</b> olarak gördü: “{nesne}”. "
            f"{AD.get(ai, ai)}: {ISARET.get(ai, '')}; sizin seçtiğiniz {AD.get(cevap, cevap)}: {ISARET.get(cevap, '')}.")


@app.get("/api/liste")
def liste():
    secim, k, cevap = secim_yap(), _kovalar(), _oku(CEVAP_YOL)
    sira = sorted(secim)
    random.Random(11).shuffle(sira)
    return {"sira": [{"no": n, "adres": k[n][0].get("tam_adres") or "", "cevap": cevap.get(n)} for n in sira if n in k],
            "secenek": [{"tus": t, "kod": c, "ad": a} for t, c, a, _ in SECENEK]}


@app.get("/kare/{no}")
def kare(no: str):
    k = _kovalar()
    if no not in k:
        raise HTTPException(404)
    return FileResponse(os.path.join(TARAMA, k[no][0]["kirp"]), media_type="image/jpeg")


@app.post("/api/cevap")
def cevap_ver(v: dict = Body(...)):
    no, c = str(v.get("no")), v.get("kod")
    k = _kovalar()
    if no not in secim_yap() or no not in k or c not in AD:
        raise HTTPException(400)
    s = k[no][1]
    ai = _ai_etiket(s)
    uyusmaz = (c != "emin_degil" and ai != "belirsiz"
               and ((c == "degil") != (ai == "degil") or (ai not in ("degil", "kova") and c != "degil" and c != ai)))
    cevap = _oku(CEVAP_YOL)
    cevap[no] = {"ilk": c, "ai": ai, "son": c, "ikinci": None, "grup": secim_yap()[no]}
    _yaz(CEVAP_YOL, cevap)
    if not uyusmaz:
        return {"uyusmaz": False}
    return {"uyusmaz": True, "ai_kod": ai if ai != "kova" else "9", "ai_ad": AD.get(ai, "kova"),
            "gerekce": _gerekce(ai, s, c)}


@app.post("/api/ikinci")
def ikinci(v: dict = Body(...)):
    no, karar = str(v.get("no")), v.get("karar")
    cevap = _oku(CEVAP_YOL)
    if no not in cevap or karar not in ("eminim", "ai_hakli", "emin_degil"):
        raise HTTPException(400)
    c = cevap[no]
    c["ikinci"] = karar
    c["son"] = {"eminim": c["ilk"], "ai_hakli": c["ai"] if c["ai"] != "kova" else "diger",
                "emin_degil": "emin_degil"}[karar]
    _yaz(CEVAP_YOL, cevap)
    return {"tamam": True}


@app.get("/", response_class=HTMLResponse)
def ana():
    return SAYFA


SAYFA = """<!doctype html>
<html lang="tr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kova Hakemi</title>
<style>
 :root{--z:#f6f6f4;--k:#fff;--y:#1d1d1b;--s:#6b6b66;--c:#d9d9d4;--a:#2f6fb5;--no:#b23b3b;--q:#8a7a2a;--ok:#2f7d4f}
 @media (prefers-color-scheme:dark){:root{--z:#161615;--k:#1f1f1d;--y:#ececea;--s:#a3a39d;--c:#3a3a37;--a:#6aa6e8;--no:#e06a6a;--q:#c9b45a;--ok:#4fae78}}
 *{box-sizing:border-box} body{margin:0;background:var(--z);color:var(--y);font:15px/1.45 system-ui,sans-serif}
 main{max-width:860px;margin:0 auto;padding:16px} h1{font-size:18px;margin:0 0 4px} p{margin:0 0 10px;color:var(--s)}
 .bar{height:6px;background:var(--c);border-radius:3px;overflow:hidden;margin:8px 0 12px}.bar i{display:block;height:100%;background:var(--ok);width:0}
 .kart{background:var(--k);border:1px solid var(--c);border-radius:10px;padding:12px}
 .kart img{display:block;margin:0 auto;max-width:100%;height:min(48vh,420px);width:auto;object-fit:contain;border-radius:6px}
 .adres{color:var(--s);font-size:13px;text-align:center;margin:6px 0 10px}
 .secenek{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:6px}
 button{padding:9px 8px;border-radius:8px;border:1px solid var(--c);background:var(--k);color:var(--y);font:inherit;cursor:pointer;text-align:left}
 button b{display:inline-block;min-width:18px;color:var(--a)} button.degil{border-color:var(--no)} button.emin{border-color:var(--q)}
 button.sec{outline:3px solid var(--a)}
 .itiraz{margin-top:12px;border:2px solid var(--q);border-radius:10px;padding:10px;background:color-mix(in srgb,var(--q) 8%,var(--k))}
 .itiraz .d{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px} .itiraz button{flex:1;min-width:170px;text-align:center;font-weight:600}
 .alt{display:flex;justify-content:space-between;margin-top:10px;color:var(--s);font-size:13px}.alt a{color:inherit;cursor:pointer;text-decoration:underline}
 .bitti{padding:40px 12px;font-size:17px;text-align:center}
</style></head><body><main>
<h1>Kova hakemi</h1>
<p>Fotoğraftaki nesne kova mı, hangi biçimde? Klavye: <b>1–9</b> biçim · <b>0</b> kova değil · <b>E</b> emin değilim · <b>←</b> geri. Cevabınız yapay zekâyla çelişirse gerekçesini gösterip bir kez daha soracağım.</p>
<div class="bar"><i id="ilerleme"></i></div><div class="kart" id="kart"></div>
<div class="alt"><span id="sayac"></span><span><a id="geri">← önceki</a> · <a id="bos">sıradaki boş →</a></span></div>
</main><script>
let L=[],S=[],i=0,bekle=false;const kart=document.getElementById('kart');
async function yukle(){const r=await (await fetch('/api/liste')).json();L=r.sira;S=r.secenek;i=L.findIndex(x=>!x.cevap);if(i<0)i=L.length;goster();}
function goster(){bekle=false;const n=L.filter(x=>x.cevap).length;document.getElementById('ilerleme').style.width=(100*n/L.length)+'%';
 document.getElementById('sayac').textContent=n+' / '+L.length+' kova';
 if(i>=L.length){kart.innerHTML='<div class="bitti">'+(n===L.length?'Hepsi bitti, teşekkürler. Claude\\'a “bitti” yazabilirsiniz.':'Boş kalanlar var → “sıradaki boş”.')+'</div>';return;}
 const x=L[i],s=x.cevap&&x.cevap.son;
 kart.innerHTML='<img src="/kare/'+x.no+'" alt="kova adayı"><div class="adres">'+(x.adres||'')+'</div><div class="secenek">'+
  S.map(o=>'<button class="'+(o.kod==='degil'?'degil':o.kod==='emin_degil'?'emin':'')+(s===o.kod?' sec':'')+'" data-k="'+o.kod+'"><b>'+o.tus.toUpperCase()+'</b> '+o.ad+'</button>').join('')+
  '</div><div id="itiraz"></div><div class="alt"><span>Soru '+(i+1)+' / '+L.length+'</span></div>';
 kart.querySelectorAll('.secenek button').forEach(b=>b.onclick=()=>cevapla(b.dataset.k));}
async function cevapla(kod){if(bekle)return;const x=L[i];
 const r=await (await fetch('/api/cevap',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({no:x.no,kod:kod})})).json();
 x.cevap={ilk:kod,son:kod};
 if(!r.uyusmaz){i++;return goster();}
 bekle=true;const sec=S.find(o=>o.kod===kod).ad;
 document.getElementById('itiraz').innerHTML='<div class="itiraz"><b>Emin misiniz?</b> Siz “'+sec+'” dediniz. '+r.gerekce+' Bu “'+r.ai_ad+'” olabilir.'+
  '<div class="d"><button data-c="eminim">1 · Eminim, “'+sec+'”</button><button data-c="ai_hakli">2 · Haklısın, “'+r.ai_ad+'”</button><button data-c="emin_degil">3 · Emin değilim</button></div></div>';
 document.querySelectorAll('.itiraz button').forEach(b=>b.onclick=()=>ikinci(b.dataset.c));}
async function ikinci(karar){const x=L[i];await fetch('/api/ikinci',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({no:x.no,karar:karar})});
 x.cevap.ikinci=karar;i++;goster();}
document.getElementById('geri').onclick=()=>{if(i>0){i--;goster();}};
document.getElementById('bos').onclick=()=>{const j=L.findIndex(x=>!x.cevap);i=j<0?L.length:j;goster();};
document.addEventListener('keydown',e=>{if(i>=L.length)return;
 if(bekle){if(e.key==='1')ikinci('eminim');if(e.key==='2')ikinci('ai_hakli');if(e.key==='3')ikinci('emin_degil');return;}
 const o=S.find(o=>o.tus===e.key.toLowerCase());if(o)cevapla(o.kod);if(e.key==='ArrowLeft'&&i>0){i--;goster();}});
yukle();
</script></body></html>"""


if __name__ == "__main__":
    import uvicorn
    print("Kova hakemi -> http://127.0.0.1:8005")
    uvicorn.run(app, host="127.0.0.1", port=8005)
