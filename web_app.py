# -*- coding: utf-8 -*-
#
# Yıldırım Kent Envanteri — WEB UYGULAMASI
# ----------------------------------------
# Analiz hattının çıktılarını (mapillary_envanter.sqlite, yol_durumu.geojson,
# kanıt kareleri) harita + arama + mahalle tablosu olarak sunar. Veriyi her
# istekte dosyadan okur: analizler yeniden çalışınca uygulama da günceldir.
#
# Belediye adres verisi içerdiği için yalnız bu bilgisayarda (127.0.0.1) açılır.
#
# Çalıştırma:   python web_app.py         -> http://127.0.0.1:8000
#
# Uçlar:
#   GET /                      arayüz (web/index.html)
#   GET /api/ozet              ilçe toplamları + mahalle tablosu
#   GET /api/nesneler          filtreli nesneler (GeoJSON)
#       ?katman=kova|tabela  &mahalle=  &kategori=  &q=  &min_m2=
#   GET /api/nesneler.csv      aynı filtre, CSV
#   GET /api/yol               yol parçaları (GeoJSON, puanlı)
#   GET /api/mahalleler        mahalle sınırları (GeoJSON)
#   GET /kare/{klasor}/{dosya} kanıt karesi (yalnız izinli klasörler)

import csv
import io
import json
import os
import sqlite3

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

_KOKIN = os.path.dirname(os.path.abspath(__file__))
DB_YOL = os.path.join(_KOKIN, "mapillary_envanter.sqlite")
YOL_GEOJSON = os.path.join(_KOKIN, "yol_durumu.geojson")
MAHALLE_YOL = os.path.join(_KOKIN, "_mly_onbellek", "osm_mahalleler.json")
WEB_KLASOR = os.path.join(_KOKIN, "web")
KARE_KLASORLERI = {"_kova_kareler", "_kova_kareler_sam3", "_kova_kareler_coklu",
                   "_tabela_kareler", "_yol_kareler_v5"}   # 2026-11-20: yol = yildirim_v2

KATMAN_TURLERI = {
    "kova": ("cop_kovasi",),
    "tabela": ("magaza_tabelasi", "reklam_tabelasi"),
}

# Kova BİÇİMİ (kova_tip; kova_dogrula.py). Kullanıcı kararı (2026-11-03): kovalar YALNIZ
# biçime göre sınıflandırılır; atık türü (kova_kategori) veride durur ama kullanılmaz.
BICIM_AD = {
    "metal_konteyner": "metal konteyner", "tekerlekli_plastik": "tekerlekli plastik kova",
    "direk_kovasi": "direk kovası", "park_kovasi": "park kovası",
    "can_kumbara": "çan cam kumbarası", "giyim_kumbarasi": "giyim kumbarası",
    "kutu_kumbara": "geri dönüşüm kumbarası", "yeralti": "yeraltı konteyner", "diger": "diğer",
}
# serbest aramada biçime karşılık gelen sözcükler (sıra önemli: özgül olan önce)
BICIM_SOZLUK = {
    "giyim_kumbarasi": ("giyim", "giysi", "kiyafet", "tekstil", "ayakkabi"),
    "can_kumbara": ("can kumbara", "cam", "sise"),
    "park_kovasi": ("park kova", "ahsap", "park"),
    "direk_kovasi": ("direk", "asili", "turuncu"),
    "tekerlekli_plastik": ("tekerlekli", "plastik kova"),
    "yeralti": ("yeralti",),
    "kutu_kumbara": ("kumbara", "geri donusum", "kagit", "pil", "ambalaj"),
    "metal_konteyner": ("metal", "konteyner"),
}

app = FastAPI(title="Yıldırım Kent Envanteri")


def _norm(s):
    tablo = str.maketrans("çğıöşüÇĞİIÖŞÜâîû", "cgiosucgiiosuaiu")
    return " ".join((s or "").translate(tablo).lower().split())


def _db():
    if not os.path.isfile(DB_YOL):
        raise HTTPException(503, "Envanter yok: önce mapillary_envanter.py çalıştırın.")
    db = sqlite3.connect(f"file:{DB_YOL}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def _kare_url(yol):
    if not yol:
        return None
    parca = yol.replace("\\", "/").split("/")
    return f"/kare/{parca[0]}/{parca[-1]}" if len(parca) >= 2 else None


def _sorgu_kur(katman, mahalle, kategori, q, min_m2):
    kosul, arg = [], []
    turler = KATMAN_TURLERI.get(katman)
    if not turler:
        raise HTTPException(400, "katman = kova | tabela")
    kosul.append(f"tur IN ({','.join('?' * len(turler))})")
    arg += turler
    if mahalle:
        kosul.append("mahalle = ?")
        arg.append(mahalle)
    if kategori and katman == "kova":                    # "kategori" parametresi = biçim kodu
        kosul.append("kova_tip = ?")
        arg.append(kategori)
    if min_m2 and katman == "tabela":
        kosul.append("tabela_alan_m2 >= ?")
        arg.append(min_m2)

    aranan_kategori = None
    if q:
        nq = _norm(q)
        if katman == "kova":
            aranan_kategori = next((b for b, sozler in BICIM_SOZLUK.items()
                                    if any(s in nq for s in sozler)), None)
        if aranan_kategori:
            kosul.append("kova_tip = ?")
            arg.append(aranan_kategori)
    # kategoriye denk gelmeyen metin Python'da süzülür (Türkçe harfler SQLite LIKE'ta tutmaz)
    return " AND ".join(kosul), arg, (q if q and not aranan_kategori else None), aranan_kategori


def _satirlar(katman, mahalle, kategori, q, min_m2):
    where, arg, metin_ara, aranan_kategori = _sorgu_kur(katman, mahalle, kategori, q, min_m2)
    db = _db()
    satirlar = [dict(r) for r in db.execute(f"SELECT * FROM nesneler WHERE {where}", arg)]
    db.close()
    for s in satirlar:
        if s.get("kova_tip") in BICIM_AD:
            s["kova_bicim"] = BICIM_AD[s["kova_tip"]]
    if metin_ara:
        nq = _norm(metin_ara)
        alanlar = ("tabela_isletme_adi", "tabela_metin", "sokak", "mahalle", "tam_adres",
                   "kova_nesne", "kova_yazi", "kova_bicim")
        satirlar = [s for s in satirlar if any(nq in _norm(s.get(a)) for a in alanlar)]
    return satirlar, aranan_kategori


@app.get("/")
def ana_sayfa():
    return FileResponse(os.path.join(WEB_KLASOR, "index.html"))


@app.get("/api/ozet")
def ozet():
    db = _db()
    mahalleler = [dict(r) for r in db.execute("SELECT * FROM mahalle_ozet ORDER BY mahalle")]
    db.close()
    toplam = {k: round(sum((m.get(k) or 0) for m in mahalleler), 1)
              for k in mahalleler[0] if k != "mahalle"} if mahalleler else {}
    km = sum(m["sokak_km"] for m in mahalleler) or 1
    toplam["kapsama_yuzde"] = round(sum(m["sokak_km"] * m["kapsama_yuzde"] for m in mahalleler) / km, 1)

    yol = {"incelenen_km": 0, "iyi": 0, "orta": 0, "kotu": 0, "hasar": 0}
    yol_mahalle = {}
    try:
        yol_parca = _pg_yol()
    except HTTPException:
        yol_parca = []                       # veritabanı kapalı: özetin yol kısmı boş kalır
    for ft in yol_parca:
        p = ft["properties"]
        km_p = p["incelenen_m"] / 1000
        hasar = p["cukur"] + p["timsah_sirti"] + p["boyuna_catlak"] + p["enine_catlak"]
        yol["incelenen_km"] += km_p
        yol[p["durum"]] += km_p
        yol["hasar"] += hasar
        ym = yol_mahalle.setdefault(p["mahalle"], {"yol_km": 0, "yol_hasar": 0, "yol_kotu_km": 0})
        ym["yol_km"] += km_p
        ym["yol_hasar"] += hasar
        if p["durum"] == "kotu":
            ym["yol_kotu_km"] += km_p
    for m in mahalleler:
        ym = yol_mahalle.get(m["mahalle"], {})
        m["yol_km"] = round(ym.get("yol_km", 0), 2)
        m["yol_hasar"] = ym.get("yol_hasar", 0)
    yol = {k: round(v, 2) for k, v in yol.items()}
    return {"toplam": toplam, "yol": yol, "mahalleler": mahalleler}


@app.get("/api/nesneler")
def nesneler(katman: str = "kova", mahalle: str = "", kategori: str = "", q: str = "",
             min_m2: float = Query(0, ge=0)):
    satirlar, aranan_kategori = _satirlar(katman, mahalle, kategori, q, min_m2)
    ozellikler = []
    for s in satirlar:
        p = {k: v for k, v in s.items() if k not in ("lon", "lat") and v is not None}
        p["kare_url"] = _kare_url(s.get("kova_kare") or s.get("tabela_kare"))
        ozellikler.append({"type": "Feature", "properties": p,
                           "geometry": {"type": "Point", "coordinates": [s["lon"], s["lat"]]}})
    return JSONResponse({"type": "FeatureCollection", "features": ozellikler,
                         "aranan_kategori": aranan_kategori})


@app.get("/api/nesneler.csv")
def nesneler_csv(katman: str = "kova", mahalle: str = "", kategori: str = "", q: str = "",
                 min_m2: float = Query(0, ge=0)):
    satirlar, _ = _satirlar(katman, mahalle, kategori, q, min_m2)
    sutunlar = (["tur", "kova_bicim", "kova_nesne", "mahalle", "sokak", "tam_adres", "lat", "lon",
                 "son_gorulen", "mapillary_url", "google_url"] if katman == "kova" else
                ["tur", "tabela_isletme_adi", "tabela_alan_m2", "tabela_genislik_m",
                 "tabela_yukseklik_m", "tabela_olcum_guven", "mahalle", "sokak", "lat", "lon",
                 "tabela_metin", "mapillary_url", "google_url"])
    tampon = io.StringIO()
    tampon.write("﻿")                       # Excel Türkçe karakterleri doğru açsın
    w = csv.DictWriter(tampon, fieldnames=sutunlar, delimiter=";", extrasaction="ignore")
    w.writeheader()
    w.writerows(satirlar)
    tampon.seek(0)
    return StreamingResponse(iter([tampon.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f"attachment; filename={katman}.csv"})


# ─── PostGIS (2026-11-23: harita envanteri ve yolu doğrudan tek kaynaktan okur; ara dosya yok) ──────
PG_CALISMA = "yildirim_v2"          # bu canlı çalışmanın verisi PostGIS'te
PG_BAGLANTI = dict(host=os.getenv("PGHOST", "127.0.0.1"), port=int(os.getenv("PGPORT", "5432")),
                   user=os.getenv("PGUSER", "envanter"), dbname=os.getenv("PGDATABASE", "yildirim"))


def _pg(sorgu):
    import psycopg
    try:
        with psycopg.connect(**PG_BAGLANTI, connect_timeout=3) as con:
            cur = con.execute(sorgu)
            kol = [d.name for d in cur.description]
            return [dict(zip(kol, r)) for r in cur]
    except psycopg.OperationalError:
        raise HTTPException(503, "Veritabanı kapalı: proje klasöründe 'pg baslat' komutunu çalıştırın.")


def _pg_yol():
    satir = _pg("SELECT mahalle, sokak, ornek, incelenen_m, puan, durum, cukur, timsah_sirti, boyuna_catlak, "
                "enine_catlak, adres, google_maps, mapillary, ST_AsGeoJSON(geom)::json AS g FROM yol_segment")
    return [{"type": "Feature", "geometry": s.pop("g"), "properties": s} for s in satir]


def _pg_yol_hasar():
    satir = _pg("SELECT tur, siddet, guven, kontrol, mahalle, sokak, adres, foto_tarih, google_maps, mapillary, "
                "ST_AsGeoJSON(geom)::json AS g FROM yol_hasar WHERE durum = 'aktif'")
    return [{"type": "Feature", "geometry": s.pop("g"), "properties": s} for s in satir]


@app.get("/api/yol_hasar")
def yol_hasar():
    return {"type": "FeatureCollection", "features": _pg_yol_hasar()}


def _pg_envanter():
    """envanter_cikti.yaz()'ın web geojson'u ile aynı alanlar (silinenler hariç)."""
    adres = lambda m: f"{m}, Yıldırım" if m else ""
    out = []
    for s in _pg("SELECT ad, tur_ad, tur_kaynak, teyit, guven, guven_neden, mahalle, foto_sayisi, kirp, kanit_kirp, kanit_durum, "
                 "google_maps, mapillary, ST_X(geom) lon, ST_Y(geom) lat FROM dukkanlar WHERE durum = 'aktif'"):
        out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [s["lon"], s["lat"]]},
                    "properties": {"sinif": "tabela", "ad": s["ad"], "tur_ad": s["tur_ad"], "tur_kaynak": s["tur_kaynak"],
                                   "teyit": s["teyit"],
                                   "guven": s["guven"], "guven_neden": s["guven_neden"],
                                   "tam_adres": adres(s["mahalle"]), "gozlem": s["foto_sayisi"], "kirp": s["kirp"],
                                   "kanit_kirp": s["kanit_kirp"], "kanit_durum": s["kanit_durum"],
                                   "google_url": s["google_maps"], "mapillary_url": s["mapillary"]}})
    for s in _pg("SELECT bicim, teyit, guven, mahalle, gozlem, kirp, google_maps, mapillary, "
                 "ST_X(geom) lon, ST_Y(geom) lat FROM kovalar WHERE durum = 'aktif'"):
        out.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [s["lon"], s["lat"]]},
                    "properties": {"sinif": "kova", "kova_mi": "evet", "kova_bicim": s["bicim"], "teyit": s["teyit"],
                                   "guven": s["guven"], "tam_adres": adres(s["mahalle"]), "gozlem": s["gozlem"],
                                   "kirp": s["kirp"], "google_url": s["google_maps"], "mapillary_url": s["mapillary"]}})
    return out


@app.get("/api/yol")
def yol():
    return {"type": "FeatureCollection", "features": _pg_yol()}


def _isletmeler(tur, mahalle, q):
    """İşletmeler katmanı = PostGIS dukkanlar (Claude gözle kontrollü tek kaynak; 2026-11-23). Eski
    isletmeler.geojson (isletme_hat.py) artık kullanılmaz: ilan panosu / eski okumalar içeriyordu."""
    qn = _norm(q)
    out = []
    for s in _pg("SELECT ad, tur, tur_ad, mahalle, foto_sayisi, coalesce(kanit_kirp, kirp) AS kirp, google_maps, mapillary, "
                 "ST_X(geom) lon, ST_Y(geom) lat FROM dukkanlar WHERE durum = 'aktif'"):
        m = (s["mahalle"] or "").replace(" Mahallesi", "")
        p = {"ad": s["ad"], "tur": s["tur"], "tur_ad": s["tur_ad"], "alt_tur": "", "mahalle": s["mahalle"],
             "tam_adres": f"{m} Mah., Yıldırım/Bursa" if m else "Yıldırım/Bursa", "tur_kaynak": "claude_goz",
             "tabela_sayisi": s["foto_sayisi"], "tabela_metni": "", "google_url": s["google_maps"],
             "mapillary_url": s["mapillary"], "lat": s["lat"], "lon": s["lon"],
             "kare_url": f"/canli_kare/yildirim_v2/{os.path.basename(s['kirp'])}" if s["kirp"] else None}
        if mahalle and p["mahalle"] != mahalle:
            continue
        if tur and p["tur"] != tur:
            continue
        if qn and qn not in _norm(f'{p["ad"]} {p["tur_ad"]} {p["tam_adres"]}'):
            continue
        out.append(p)
    return out


@app.get("/api/isletmeler")
def isletmeler(tur: str = "", mahalle: str = "", q: str = ""):
    satir = _isletmeler(tur, mahalle, q)
    tum = _isletmeler("", mahalle, q)                  # tür sayıları seçili türden bağımsız
    sayim = {}
    for p in tum:
        sayim[p["tur"]] = sayim.get(p["tur"], 0) + 1
    return {"isletmeler": satir, "tur_sayim": sayim}


@app.get("/api/isletmeler.csv")
def isletmeler_csv(tur: str = "", mahalle: str = "", q: str = ""):
    satir = _isletmeler(tur, mahalle, q)
    tampon = io.StringIO()
    tampon.write("﻿")
    if satir:
        w = csv.DictWriter(tampon, fieldnames=list(satir[0].keys()), extrasaction="ignore")
        w.writeheader()
        w.writerows(satir)
    tampon.seek(0)
    return StreamingResponse(iter([tampon.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": "attachment; filename=isletmeler.csv"})


@app.get("/api/mahalleler")
def mahalleler():
    if not os.path.isfile(MAHALLE_YOL):
        return {"type": "FeatureCollection", "features": []}
    from mapillary_envanter import osm_mahalleler
    from shapely.geometry import mapping
    _, liste = osm_mahalleler(False)                # önbellekten; ilçe dışını ayıklar
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"mahalle": m["ad"]},
         "geometry": mapping(m["geom"].simplify(0.00005))} for m in liste]}


@app.get("/kare/{klasor}/{dosya}")
def kare(klasor: str, dosya: str):
    if klasor not in KARE_KLASORLERI or "/" in dosya or "\\" in dosya or ".." in dosya:
        raise HTTPException(404)
    yol = os.path.join(_KOKIN, klasor, dosya)
    if not os.path.isfile(yol):
        raise HTTPException(404)
    return FileResponse(yol, media_type="image/jpeg")


# ─── Canlı çekim (canli_hat.py + canli_zenginlestir.py çıktıları) ──────────
CANLI_KLASOR = os.path.join(_KOKIN, "_canli")


def _canli_calisma(ad):
    if not ad.replace("_", "").replace("-", "").isalnum():
        raise HTTPException(404)
    yol = os.path.join(CANLI_KLASOR, ad, "nesneler_zengin.geojson")       # eski çalışmalar (canli_zenginlestir)
    if not os.path.isfile(yol):
        yol = os.path.join(CANLI_KLASOR, ad, "nesneler.geojson")
    if not os.path.isfile(yol):
        raise HTTPException(404)
    return yol


@app.get("/api/canli")
def canli_liste():
    """Canlı hat çalıştırmaları (en yeni önce)."""
    if not os.path.isdir(CANLI_KLASOR):
        return []
    adlar = [d for d in os.listdir(CANLI_KLASOR)
             if os.path.isfile(os.path.join(CANLI_KLASOR, d, "nesneler.geojson"))]
    return sorted(adlar, key=lambda d: -os.path.getmtime(os.path.join(CANLI_KLASOR, d, "nesneler.geojson")))


@app.get("/api/canli/{ad}")
def canli_nesneler(ad: str):
    gj = None
    if ad == PG_CALISMA:                                 # doğrulanmış envanter: PostGIS
        try:
            gj = {"type": "FeatureCollection", "features": _pg_envanter()}
        except HTTPException as e:                       # PostGIS yoksa (örn. başka bilgisayar): envanter_cikti.py --dosya çıktısı
            if e.status_code != 503 or not os.path.isfile(os.path.join(CANLI_KLASOR, ad, "nesneler_zengin.geojson")):
                raise
    if gj is None:                                                # ham canlı tarama çıktıları (dosya)
        with open(_canli_calisma(ad), encoding="utf-8") as f:
            gj = json.load(f)
    for ft in gj["features"]:            # 2026-11-24: düzeltilmiş kanıt karesi (kanit_kirp) varsa o gösterilir; kirp anahtar kalır
        pr = ft["properties"]
        pr["kare_url"] = f"/canli_kare/{ad}/{os.path.basename(pr.get('kanit_kirp') or pr.get('kirp') or '')}"
    return JSONResponse(gj)


@app.get("/canli_kare/{ad}/{dosya}")
def canli_kare(ad: str, dosya: str):
    _canli_calisma(ad)
    if "/" in dosya or "\\" in dosya or ".." in dosya or not dosya.endswith(".jpg"):
        raise HTTPException(404)
    # geniş Mapillary görüntüsü varsa o (bağlam), yoksa kırpıntı, yoksa düzeltilmiş kanıt karesi (kirp_duzeltme, 2026-11-24)
    for alt in ("genis", "kirp", "kirp_duzeltme"):
        yol = os.path.join(CANLI_KLASOR, ad, alt, dosya)
        if os.path.isfile(yol):
            break
    else:
        raise HTTPException(404)
    return FileResponse(yol, media_type="image/jpeg")


if __name__ == "__main__":
    import uvicorn
    print("Yıldırım Kent Envanteri -> http://127.0.0.1:8000")
    uvicorn.run(app, host="127.0.0.1", port=8000)
