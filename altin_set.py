# -*- coding: utf-8 -*-
#
# ALTIN SET — dükkân ad/tür doğruluğunu ÖLÇMEK için insan etiketli, dondurulmuş örneklem
# ---------------------------------------------------------------------------------------
# 300 dükkân, tür kaynağına göre katmanlı: kural kararı 100 · Claude göz kararı 100 ·
# görüntü tahmini (düşük güven) 100. Yarısı "gelistirme", yarısı "test" (test yalnız
# ölçüm için; kural/eşik ayarında KULLANILMAZ).
#
# Etiketleyici (kullanıcı) kırpıntıyı görür, MEVCUT AD VE TÜR GÖSTERİLMEZ (onaylamaya
# kayma olmasın). Her kayıt için: doğru ad, tür, ya da "dükkân değil" / "okunmuyor".
#
# Adımlar:
#   python altin_set.py sec          300 kaydı seç ve dondur (altin_set/secim.json; varsa dokunmaz)
#   python altin_set.py sayfa        etiketleme sayfası -> http://127.0.0.1:8004
#   python altin_set.py rapor        etiketlerle mevcut kayıtları kıyasla (Wilson %95 aralığı; tekrar.json'daki kayıtlar yok sayılır)
#   python altin_set.py kaynak A060 google_arama [okunan kısım]   mevcut etiketin ad kaynağını işaretle
#
# Klasör: _canli/yildirim_v2/altin_set/ (secim.json, etiket.json)

import json
import math
import os
import random
import re
import sys

KOK = os.path.dirname(os.path.abspath(__file__))
VERI = os.path.join(KOK, "_canli", "yildirim_v2")
KLASOR = os.path.join(VERI, "altin_set")
SECIM = os.path.join(KLASOR, "secim.json")
ETIKET = os.path.join(KLASOR, "etiket.json")
TEKRAR = os.path.join(KLASOR, "tekrar.json")
EXCEL = os.path.join(VERI, "yildirim_v2_envanter.xlsx")
# Ad kaynağı (2026-11-26): "ad" = nihai ad (eskisi gibi); "gorulen_ad" = fotoğrafta okunan kısım (ad harici bulunduysa).
# Okuma doğruluğu yalnız ad_kaynagi=="foto" kayıtlarla ölçülür; google_* / street_view adları "envanter doğruluğu"na girer.
AD_KAYNAKLARI = ("foto", "google_arama", "google_ai", "street_view", "diger", "belirtilmedi")
GEOJSON = os.path.join(VERI, "dukkanlar_teyit.geojson")

KATMANLAR = {"kural kararı": "kural", "göz kararı (Claude)": "claude_goz",
             "görüntü tahmini (düşük güven)": "goruntu"}
HER_KATMAN = 100
TOHUM = 20261125


def _tur_sozlugu():
    sys.path.insert(0, KOK)
    from isletme_kural import TURLER
    return TURLER


def _norm(s):
    s = (s or "").replace("İ", "i").replace("I", "ı").lower()
    s = s.replace("ı", "i").replace("ş", "s").replace("ğ", "g").replace("ü", "u").replace("ö", "o").replace("ç", "c")
    return re.sub(r"[^a-z0-9]+", "", s)


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    m = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, m - h), min(1.0, m + h))


def _kayitlar():
    """Excel (ad, tür, tür kaynağı) + geojson (kırpıntı, kanıt) -> koordinatla eşleştirilmiş liste."""
    import openpyxl
    TURLER = _tur_sozlugu()
    ters = {v: k for k, v in TURLER.items()}
    wb = openpyxl.load_workbook(EXCEL, read_only=True, data_only=True)
    satirlar = list(wb["Dükkânlar"].iter_rows(values_only=True))
    ust = satirlar[0]
    ix = {a: i for i, a in enumerate(ust)}
    with open(GEOJSON, encoding="utf-8") as f:
        gj = json.load(f)["features"]
    nokta = {}
    for ft in gj:
        lon, lat = ft["geometry"]["coordinates"][:2]
        nokta.setdefault((round(lat, 5), round(lon, 5)), []).append(ft["properties"])
    sonuc = []
    for r in satirlar[1:]:
        ad, tur_ad, kaynak = r[ix["Dükkân adı"]], r[ix["Tür"]], r[ix["Tür kaynağı"]]
        lat, lon = r[ix["Enlem"]], r[ix["Boylam"]]
        adaylar = nokta.get((round(lat, 5), round(lon, 5)), [])
        p = next((a for a in adaylar if a.get("ad") == ad), None)
        if not p:
            continue
        sonuc.append({"ad": ad, "tur": ters.get(tur_ad), "tur_ad": tur_ad, "tur_kaynak": kaynak,
                      "mahalle": r[ix["Mahalle"]], "lat": lat, "lon": lon,
                      "kirp": p["kirp"], "kanit": p.get("kanit", [])})
    return sonuc


def sec():
    if os.path.exists(SECIM):
        print("secim.json zaten var (donmuş set); dokunulmadı.")
        return
    os.makedirs(KLASOR, exist_ok=True)
    kay = _kayitlar()
    print("eşleşen kayıt:", len(kay))
    rnd = random.Random(TOHUM)
    secilen = []
    for kaynak, kod in KATMANLAR.items():
        havuz = [k for k in kay if k["tur_kaynak"] == kaynak]
        rnd.shuffle(havuz)
        for i, k in enumerate(havuz[:HER_KATMAN]):
            k = dict(k)
            k["katman"] = kod
            k["bolum"] = "gelistirme" if i % 2 == 0 else "test"
            secilen.append(k)
        print(f"  {kod}: havuz {len(havuz)} -> {min(HER_KATMAN, len(havuz))}")
    rnd.shuffle(secilen)                      # etiketleyici katmanı göremesin
    for i, k in enumerate(secilen):
        k["id"] = f"A{i+1:03d}"
    with open(SECIM, "w", encoding="utf-8") as f:
        json.dump(secilen, f, ensure_ascii=False, indent=1)
    print(f"{len(secilen)} kayıt dondu -> {SECIM}")


def _oku(yol, bos):
    if os.path.exists(yol):
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    return bos


def _gorseller(k):
    """Önce geniş sahne (genis/…), sonra tabela kırpıntıları: tür çoğu zaman yazıdan değil cepheden anlaşılır."""
    yollar = []
    genis = "genis/" + os.path.basename(k["kirp"])
    if os.path.isfile(os.path.join(VERI, genis)):
        yollar.append(genis)
    yollar.append(k["kirp"])
    yollar += [x for x in k["kanit"] if x != k["kirp"]][:3]
    return yollar


def sayfa():
    import uvicorn
    from fastapi import Body, FastAPI, HTTPException
    from fastapi.responses import FileResponse, HTMLResponse
    secim = _oku(SECIM, [])
    if not secim:
        sys.exit("önce: python altin_set.py sec")
    TURLER = _tur_sozlugu()
    app = FastAPI()
    kimlik = {k["id"]: k for k in secim}

    @app.get("/api/liste")
    def liste():
        et = _oku(ETIKET, {})
        return {"sira": [k["id"] for k in secim], "etiketler": et,
                "turler": [[k, v] for k, v in TURLER.items()]}

    @app.get("/api/kare/{kid}/{i}")
    def kare(kid: str, i: int):
        k = kimlik.get(kid)
        if not k:
            raise HTTPException(404)
        yollar = _gorseller(k)
        if not 0 <= i < len(yollar):
            raise HTTPException(404)
        yol = os.path.join(VERI, yollar[i])
        if not os.path.isfile(yol):
            raise HTTPException(404)
        return FileResponse(yol, media_type="image/jpeg")

    @app.get("/api/kare_sayisi/{kid}")
    def kare_sayisi(kid: str):
        k = kimlik.get(kid)
        return {"n": len(_gorseller(k)) if k else 0}

    @app.post("/api/etiket")
    def etiket(veri: dict = Body(...)):
        kid = str(veri.get("id", ""))
        if kid not in kimlik:
            raise HTTPException(400)
        durum = veri.get("durum")
        if durum not in ("dukkan", "dukkan_degil", "okunmuyor"):
            raise HTTPException(400)
        dukkanlar = []
        if durum == "dukkan":
            for d in veri.get("dukkanlar") or []:
                ad, tur = (d.get("ad") or "").strip(), d.get("tur")
                kaynak = d.get("ad_kaynagi") or "foto"
                if not ad or tur not in TURLER or kaynak not in AD_KAYNAKLARI:
                    raise HTTPException(400)
                kayit = {"ad": ad, "tur": tur, "ad_kaynagi": kaynak}
                gorulen = (d.get("gorulen_ad") or "").strip()
                if gorulen:
                    kayit["gorulen_ad"] = gorulen
                dukkanlar.append(kayit)
            if not dukkanlar:
                raise HTTPException(400)
        et = _oku(ETIKET, {})
        et[kid] = {"durum": durum, "dukkanlar": dukkanlar}
        gecici = ETIKET + ".tmp"
        with open(gecici, "w", encoding="utf-8") as f:
            json.dump(et, f, ensure_ascii=False, indent=1)
        os.replace(gecici, ETIKET)
        return {"tamam": len(et)}

    @app.get("/", response_class=HTMLResponse)
    def arayuz():
        return SAYFA

    print("Altın set etiketleme: http://127.0.0.1:8004")
    uvicorn.run(app, host="127.0.0.1", port=8004, log_level="warning")


def _dukkanlar(e):
    """Etiket kaydı -> [{ad, tur}] (eski tek-dükkân biçimi de okunur)."""
    if "dukkanlar" in e:
        return e["dukkanlar"]
    return [{"ad": e.get("ad", ""), "tur": e.get("tur")}] if e.get("ad") else []


def tekrar_haric():
    """tekrar.json: aynı dükkânın birden çok kaydı. Her grupta ilk kimlik asıl, kalanlar ölçümde yok sayılır."""
    return {i for g in _oku(TEKRAR, {}).get("gruplar", []) for i in g[1:]}


def kaynak_isaretle():
    """python altin_set.py kaynak A060 google_arama [gorulen_ad]  -> kaydın tüm dükkânlarına kaynak yazar."""
    if len(sys.argv) < 4 or sys.argv[3] not in AD_KAYNAKLARI:
        sys.exit("kullanım: python altin_set.py kaynak <ID> <" + "|".join(AD_KAYNAKLARI) + "> [fotoğrafta okunan kısım]")
    kid, kaynak = sys.argv[2], sys.argv[3]
    et = _oku(ETIKET, {})
    if kid not in et or not et[kid].get("dukkanlar"):
        sys.exit("etiketli dükkân kaydı yok: " + kid)
    for d in et[kid]["dukkanlar"]:
        d["ad_kaynagi"] = kaynak
        if len(sys.argv) > 4:
            d["gorulen_ad"] = " ".join(sys.argv[4:])
    gecici = ETIKET + ".tmp"
    with open(gecici, "w", encoding="utf-8") as f:
        json.dump(et, f, ensure_ascii=False, indent=1)
    os.replace(gecici, ETIKET)
    print("tamam", kid, kaynak)


def rapor():
    secim = _oku(SECIM, [])
    et = _oku(ETIKET, {})
    if not et:
        sys.exit("etiket yok")
    haric = tekrar_haric()
    secim = [k for k in secim if k["id"] not in haric]
    print(f"tekrar kaydı ölçüm dışı: {len(haric)} (tekrar.json)")
    print(f"etiketlenen {sum(1 for k in secim if k['id'] in et)}/{len(secim)} (tekrarlar hariç)")
    gruplar = {}
    for k in secim:
        e = et.get(k["id"])
        if not e:
            continue
        for anahtar in ("tümü", k["katman"], k["bolum"], f'{k["katman"]}/{k["bolum"]}'):
            gruplar.setdefault(anahtar, []).append((k, e))
    print(f'{"grup":28} {"n":>4} {"dükkân değil":>13} {"ad doğru":>16} {"tür doğru":>16}')
    for anahtar in sorted(gruplar):
        liste = gruplar[anahtar]
        n = len(liste)
        dd = sum(1 for _, e in liste if e["durum"] == "dukkan_degil")
        gecerli = [(k, e) for k, e in liste if e["durum"] == "dukkan"]
        def _eslesen(k, e):
            ds = _dukkanlar(e)
            return next((d for d in ds if _norm(d["ad"]) == _norm(k["ad"])), None)
        ad_ok = sum(1 for k, e in gecerli if _eslesen(k, e))
        # tür: adı eşleşen dükkânın insan türü; eşleşme yoksa ilk dükkânın türü
        def _tur_dogru(k, e):
            d = _eslesen(k, e) or (_dukkanlar(e) or [{}])[0]
            return k["tur"] == d.get("tur")
        tur_ok = sum(1 for k, e in gecerli if _tur_dogru(k, e))
        m = len(gecerli)
        a_lo, a_hi = wilson(ad_ok, m)
        t_lo, t_hi = wilson(tur_ok, m)
        print(f"{anahtar:28} {n:>4} {dd:>13} {ad_ok:>4}/{m:<4} %{100*ad_ok/max(m,1):4.0f} [{100*a_lo:.0f}-{100*a_hi:.0f}]"
              f" {tur_ok:>4}/{m:<4} %{100*tur_ok/max(m,1):4.0f} [{100*t_lo:.0f}-{100*t_hi:.0f}]")
    def _eslesen_g(k, e):
        ds = _dukkanlar(e)
        return next((d for d in ds if _norm(d["ad"]) == _norm(k["ad"])), (ds or [{}])[0])
    # tür karışıklığı
    karisik = {}
    for k, e in gruplar["tümü"]:
        if e["durum"] == "dukkan":
            d = _eslesen_g(k, e)
            if k["tur"] != d.get("tur"):
                karisik[(k["tur"], d.get("tur"))] = karisik.get((k["tur"], d.get("tur")), 0) + 1
    if karisik:
        print("\nTür karışıklığı (kayıtlı -> insan):")
        for (a, b), n in sorted(karisik.items(), key=lambda x: -x[1])[:15]:
            print(f"  {a} -> {b}: {n}")


SAYFA = """<!doctype html>
<html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Altın set etiketleme</title>
<style>
 :root{--z:#f6f6f4;--k:#fff;--y:#1d1d1b;--s:#6b6b66;--c:#d9d9d4;--a:#2a5db0}
 @media (prefers-color-scheme:dark){:root{--z:#161615;--k:#1f1f1d;--y:#ececea;--s:#a3a39d;--c:#3a3a37;--a:#6a9be0}}
 body{margin:0;background:var(--z);color:var(--y);font:16px system-ui,sans-serif}
 main{max-width:860px;margin:0 auto;padding:16px}
 .kart{background:var(--k);border:1px solid var(--c);border-radius:10px;padding:14px;margin-bottom:12px}
 .resimler{display:flex;gap:8px;flex-wrap:wrap}
 .resimler img{max-width:100%;max-height:340px;border:1px solid var(--c);border-radius:6px}
 label{display:block;margin:10px 0 4px;color:var(--s);font-size:14px}
 input,select{width:100%;box-sizing:border-box;padding:9px;font-size:16px;border:1px solid var(--c);border-radius:6px;background:var(--k);color:var(--y)}
 .sira{display:flex;gap:8px;margin-top:12px;flex-wrap:wrap}
 button{padding:10px 14px;font-size:15px;border:1px solid var(--c);border-radius:6px;background:var(--k);color:var(--y);cursor:pointer}
 button.ana{background:var(--a);color:#fff;border-color:var(--a)}
 .ust{display:flex;justify-content:space-between;color:var(--s);font-size:14px;margin-bottom:8px}
</style></head><body><main>
<div class="ust"><span id="say"></span><span>Mevcut ad/tür gizli: tabelada GÖRDÜĞÜNÜ yaz</span></div>
<div class="kart"><div class="resimler" id="resimler"></div>
 <div id="satirlar"></div>
 <div class="sira"><button id="ekle">+ Başka dükkân ekle (kırpıntıda 2 dükkân varsa)</button></div>
 <div class="sira">
  <button class="ana" id="kaydet">Kaydet ve sonraki</button>
  <button id="degil">Dükkân değil (ilan, marka, pano…)</button>
  <button id="okunmuyor">Okunmuyor / emin değilim</button>
  <button id="geri">Geri</button><button id="atla">Atla</button>
 </div></div></main>
<script>
let sira=[],et={},i=0,turler=[];
const $=s=>document.getElementById(s);
const KAYNAKLAR=[['foto','Fotoğraftan okudum'],['google_arama','Google araması'],['google_ai','Google AI / Lens'],['street_view','Street View'],['diger','Başka'],['belirtilmedi','(eski: belirtilmemiş)']];
function satirEkle(ad,tur,kaynak,gorulen){const d=document.createElement('div');d.className='sat';
 d.innerHTML='<label>Dükkân adı (tabelada yazdığı gibi; GENEL GÖRÜNTÜYE de bak)</label><input class="ad" autocomplete="off"><label>Tür (yazıdan anlaşılmıyorsa cepheden/içeriden karar ver)</label><select class="tur">'+turler.map(t=>`<option value="${t[0]}">${t[1]}</option>`).join('')+'</select><label>Ad nasıl bulundu</label><select class="kay">'+KAYNAKLAR.map(t=>`<option value="${t[0]}">${t[1]}</option>`).join('')+'</select><label>Fotoğrafta okunan kısım (yalnız ad dışarıdan bulunduysa)</label><input class="gor" autocomplete="off">';
 d.querySelector('.ad').value=ad||'';if(tur)d.querySelector('.tur').value=tur;d.querySelector('.kay').value=kaynak||'foto';d.querySelector('.gor').value=gorulen||'';$('satirlar').appendChild(d);}
function oku(){return [...document.querySelectorAll('.sat')].map(d=>({ad:d.querySelector('.ad').value,tur:d.querySelector('.tur').value,ad_kaynagi:d.querySelector('.kay').value,gorulen_ad:d.querySelector('.gor').value})).filter(x=>x.ad.trim());}
async function yukle(){const r=await (await fetch('/api/liste')).json();sira=r.sira;et=r.etiketler;turler=r.turler;
 i=sira.findIndex(k=>!et[k]);if(i<0)i=0;goster();}
function eskiDuz(e){if(!e)return [];if(e.dukkanlar)return e.dukkanlar;return e.ad?[{ad:e.ad,tur:e.tur}]:[];}
async function goster(){const k=sira[i];const n=(await (await fetch('/api/kare_sayisi/'+k)).json()).n;
 $('resimler').innerHTML=Array.from({length:n},(_,j)=>`<img src="/api/kare/${k}/${j}">`).join('');
 $('satirlar').innerHTML='';const ds=eskiDuz(et[k]);if(ds.length)ds.forEach(d=>satirEkle(d.ad,d.tur,d.ad_kaynagi||'belirtilmedi',d.gorulen_ad));else satirEkle('');
 $('say').textContent=`${i+1}/${sira.length} · etiketlenen ${Object.keys(et).length}`;document.querySelector('.ad').focus();}
async function yaz(durum){const k=sira[i];const ds=durum==='dukkan'?oku():[];
 if(durum==='dukkan'&&!ds.length){alert('Ad yaz ya da "Okunmuyor" de');return;}
 const r=await fetch('/api/etiket',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:k,durum,dukkanlar:ds})});
 if(!r.ok){alert('Kaydedilemedi');return;}
 et[k]={durum,dukkanlar:ds};if(i<sira.length-1)i++;goster();}
$('kaydet').onclick=()=>yaz('dukkan');$('degil').onclick=()=>yaz('dukkan_degil');
$('okunmuyor').onclick=()=>yaz('okunmuyor');$('ekle').onclick=()=>satirEkle('');
$('geri').onclick=()=>{if(i>0){i--;goster();}};$('atla').onclick=()=>{if(i<sira.length-1){i++;goster();}};
yukle();
</script></body></html>"""

if __name__ == "__main__":
    komut = sys.argv[1] if len(sys.argv) > 1 else ""
    {"sec": sec, "sayfa": sayfa, "rapor": rapor, "kaynak": kaynak_isaretle}.get(komut, lambda: print(__doc__ or "sec|sayfa|rapor"))()
