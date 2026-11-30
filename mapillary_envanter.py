# -*- coding: utf-8 -*-
#
# Mapillary hazır nesne ENVANTERİ — mahalle / sokak bazında sayım
# ----------------------------------------------------------------
# Mapillary görüntüleri kendi modeliyle işleyip nesneleri (çöp kovası, mağaza
# tabelası, reklam tabelası, sokak lambası, rögar…) haritaya nokta olarak
# koyar. Bu betik o noktaları Yıldırım için toplar, OSM mahalle sınırları ve
# sokaklarıyla eşleştirir, ayrıca her mahallede sokakların ne kadarının
# görüntülendiğini (kapsama) hesaplar. Kapsama olmadan sayı yanıltır:
# "12 kova" ile "12 kova, sokakların %30'u tarandı" aynı şey değildir.
#
# Kaynaklar:
#   * Mapillary vektör karoları (z14):
#       mly_map_feature_point -> nesne noktaları (value, first/last_seen_at)
#       mly1_public           -> görüntü noktaları (captured_at, is_pano)
#     Not: Graph API'nin /images?bbox= aramasi bu token ile her yerde 0 donuyor;
#     karolar ise eksiksiz. Bu yuzden yalniz karo kullanilir.
#   * OSM Overpass: mahalle sınırları (admin_level=8) ve sokaklar.
#   * Yakın API /rpc/adres_yakin: nesneye en yakın kapı (kapı no, UAVT).
#     Yalnız belediyenin izinli IP'lerinden çalışır; dakikada 60 istek.
#
# Her nesne için ayrıca: Google / Yandex / OSM harita linki ve Mapillary
# fotoğraf linki. Fotoğraf, nesneye en yakın ve ona bakan görüntüdür
# (Graph API'nin nesne->görüntü sorgusu bu token ile 400 donuyor).
#
# Çıktılar (bu dosyanın yanına):
#   mapillary_envanter.sqlite   -> nesneler + mahalle_ozet tabloları
#   mapillary_envanter.xlsx     -> "Mahalle Özeti" + "Nesneler" (tıklanır linkler)
#   mapillary_nesneler.geojson  -> harita/QGIS için
#   mahalle_ozet.csv            -> Excel için mahalle tablosu (türev; git dışı, .gitignore.
#                                  Güncel kapsama: kapsama.py -> _canli/yildirim_v2/kapsama.json)
#
# Kullanım:  python mapillary_envanter.py            (önbellek varsa kullanır)
#            python mapillary_envanter.py --yenile   (Mapillary/OSM'yi yeniden indirir)
#            --adres=cop_kovasi                      (varsayılan: yalnız kovalara adres)
#            --adres=cop_kovasi,magaza_tabelasi      (virgüllü tür listesi)
#            --adres=hepsi | --adres=yok
#   Adres sonuçları _mly_onbellek/adres.json'da tutulur; yarıda kesilirse
#   kaldığı yerden devam eder, --yenile bu önbelleği silmez.

import csv
import json
import math
import os
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

import mapbox_vector_tile as mvt
import requests
from dotenv import load_dotenv
from shapely.geometry import LineString, Point, mapping, shape
from shapely.ops import polygonize, unary_union
from shapely.strtree import STRtree

_KOKIN = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(_KOKIN, ".env"))

TOKEN = os.getenv("MAPILLARY_TOKEN", "")
YAKIN_BASE_URL = os.getenv("YAKIN_BASE_URL", "https://api.yildirim.city/yakin/v1").rstrip("/")
YAKIN_API_KEY = os.getenv("YAKIN_API_KEY", "").strip()
ONBELLEK = os.path.join(_KOKIN, "_mly_onbellek")
DB_YOL = os.path.join(_KOKIN, "mapillary_envanter.sqlite")
XLSX_YOL = os.path.join(_KOKIN, "mapillary_envanter.xlsx")
GEOJSON_YOL = os.path.join(_KOKIN, "mapillary_nesneler.geojson")
CSV_YOL = os.path.join(_KOKIN, "mahalle_ozet.csv")

ZOOM = 14
SOKAK_ESIK_M = 30        # nesneyi en fazla bu uzaklıktaki sokağa ata
FOTO_ESIK_M = 30         # fotoğraf linki için en fazla bu uzaklıktaki görüntü
FOTO_GORUS_DERECE = 50   # düz (pano olmayan) görüntüde nesne bu açı içinde olmalı
ADRES_YARICAP_M = 50     # Yakın API adres arama yarıçapı
KAPSAMA_ESIK_M = 25      # sokak noktasına bu kadar yakın görüntü varsa "görüntülenmiş"
KAPSAMA_ADIM_M = 10      # sokaklar bu aralıkla örneklenir
GUNCEL_YIL = 2024        # "güncel kapsama" için en eski çekim yılı

# Mapillary değeri -> raporda kullanılan kısa ad. Listede olmayanlar da
# veritabanına yazılır (tur = ham değer), yalnız CSV sütunu açılmaz.
TURLER = {
    "object--trash-can": "cop_kovasi",
    "object--sign--store": "magaza_tabelasi",
    "object--sign--advertisement": "reklam_tabelasi",
    "object--banner": "afis",
    "object--billboard": "bilboard",
    "object--street-light": "sokak_lambasi",
    "object--manhole": "rogar",
    "object--fire-hydrant": "yangin_muslugu",
    "object--bench": "bank",
    "object--bike-rack": "bisiklet_parki",
    "object--junction-box": "elektrik_kutusu",
    "object--cctv-camera": "kamera",
    "object--phone-booth": "telefon_kulubesi",
    "object--mailbox": "posta_kutusu",
}

# Kapsama ve sokak ataması için araç yolları (yaya yolu, patika vb. hariç)
YOL_SINIFLARI = "primary|secondary|tertiary|residential|unclassified|living_street|trunk"

_UA = {"User-Agent": "yildirim-kent-envanteri/0.1"}
_OVERPASS = "https://overpass-api.de/api/interpreter"
_ILCE_SECICI = ('area["name"="Bursa"]["admin_level"="4"]->.il;'
                'rel(area.il)["name"="Yıldırım"]["admin_level"="6"]->.ilce;'
                '.ilce map_to_area->.a;')


# ─── Yardımcılar ────────────────────────────────────────────────────────────
def _ms_tarih(ms):
    if not ms:
        return None
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d")


class Yerel:
    """lon/lat -> metre (ilçe ölçeğinde eşdikdörtgen yaklaşımı yeterli)."""
    def __init__(self, lon0, lat0):
        self.lon0, self.lat0 = lon0, lat0
        self.kx = 111320.0 * math.cos(math.radians(lat0))
        self.ky = 110540.0

    def m(self, lon, lat):
        return ((lon - self.lon0) * self.kx, (lat - self.lat0) * self.ky)


def _onbellekli_json(ad, uret, yenile):
    yol = os.path.join(ONBELLEK, ad)
    if not yenile and os.path.isfile(yol):
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    veri = uret()
    with open(yol, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False)
    return veri


def _overpass(sorgu):
    for deneme in range(3):
        r = requests.post(_OVERPASS, data={"data": sorgu}, headers=_UA, timeout=300)
        if r.ok:
            return r.json()["elements"]
        print(f"  overpass {r.status_code}, tekrar deneniyor…")
        time.sleep(10 * (deneme + 1))
    r.raise_for_status()


# ─── 1. OSM: ilçe, mahalleler, sokaklar ─────────────────────────────────────
def _iliski_poligonu(el):
    """Overpass 'out geom' ilişkisinden (outer üyeler) poligon kurar."""
    cizgiler = [LineString([(p["lon"], p["lat"]) for p in uye["geometry"]])
                for uye in el.get("members", [])
                if uye.get("type") == "way" and uye.get("role") in ("outer", "")
                and len(uye.get("geometry", [])) >= 2]
    return unary_union(list(polygonize(unary_union(cizgiler))))


def osm_mahalleler(yenile):
    def uret():
        ilce = _overpass(f'[out:json][timeout:180];{_ILCE_SECICI}.ilce;out geom;')
        mah = _overpass(f'[out:json][timeout:180];{_ILCE_SECICI}'
                        'rel(area.a)["boundary"="administrative"]["admin_level"="8"];out geom;')
        return {"ilce": mapping(_iliski_poligonu(ilce[0])),
                "mahalleler": [{"ad": e["tags"].get("name", "?"),
                                "geom": mapping(_iliski_poligonu(e))} for e in mah]}
    veri = _onbellekli_json("osm_mahalleler.json", uret, yenile)
    ilce = shape(veri["ilce"])
    # rel(area) sınırı paylaşan komşu ilçe mahallelerini de getirir: içte kalanı tut
    mahalleler = []
    for m in veri["mahalleler"]:
        g = shape(m["geom"])
        if not g.is_empty and ilce.contains(g.representative_point()):
            mahalleler.append({"ad": _mahalle_adi(m["ad"]), "geom": g})
    return ilce, mahalleler


def _mahalle_adi(ad):
    # OSM'de "Mahallesi" / yazım hatalı "Mahellesi", "Mehallesi" ekleri var
    for ek in (" Mahallesi", " Mahellesi", " Mehallesi"):
        if ad.endswith(ek):
            return ad[: -len(ek)]
    return ad


def osm_sokaklar(yenile):
    def uret():
        els = _overpass(f'[out:json][timeout:300];{_ILCE_SECICI}'
                        f'way(area.a)["highway"~"^({YOL_SINIFLARI})$"];out geom;')
        return [{"ad": e.get("tags", {}).get("name", ""),
                 "koord": [(p["lon"], p["lat"]) for p in e["geometry"]]}
                for e in els if len(e.get("geometry", [])) >= 2]
    return _onbellekli_json("osm_sokaklar.json", uret, yenile)


# ─── 2. Mapillary vektör karoları ──────────────────────────────────────────
def _karo_no(lon, lat, z):
    n = 2 ** z
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return x, y


def _karo_lonlat(x, y, z, px, py, extent):
    n = 2 ** z
    fx, fy = x + px / extent, y + py / extent
    lon = fx / n * 360 - 180
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * fy / n))))
    return lon, lat


def _karo_indir(katman_url, ad, x, y, yenile):
    yol = os.path.join(ONBELLEK, f"{ad}_{ZOOM}_{x}_{y}.pbf")
    if not yenile and os.path.isfile(yol):
        with open(yol, "rb") as f:
            return f.read()
    for deneme in range(4):
        r = requests.get(katman_url.format(z=ZOOM, x=x, y=y),
                         params={"access_token": TOKEN}, timeout=60)
        if r.status_code == 200:
            with open(yol, "wb") as f:
                f.write(r.content)
            return r.content
        if r.status_code in (204, 404):     # boş karo
            with open(yol, "wb") as f:
                pass
            return b""
        time.sleep(2 * (deneme + 1))
    raise RuntimeError(f"karo indirilemedi {ad} {x}/{y}: {r.status_code}")


def _karo_noktalari(icerik, katman, x, y):
    if not icerik:
        return
    d = mvt.decode(icerik, default_options={"y_coord_down": True})
    lay = d.get(katman)
    if not lay:
        return
    ext = lay.get("extent", 4096)
    for f in lay["features"]:
        g = f["geometry"]
        if g["type"] != "Point":
            continue
        lon, lat = _karo_lonlat(x, y, ZOOM, g["coordinates"][0], g["coordinates"][1], ext)
        yield lon, lat, f["properties"]


def mapillary_topla(ilce, yenile):
    minx, miny, maxx, maxy = ilce.bounds
    x0, y1 = _karo_no(minx, miny, ZOOM)
    x1, y0 = _karo_no(maxx, maxy, ZOOM)
    karolar = [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]
    print(f"  {len(karolar)} karo × 2 katman")

    nesneler, goruntuler = {}, {}
    for i, (x, y) in enumerate(karolar, 1):
        p = _karo_indir("https://tiles.mapillary.com/maps/vtp/mly_map_feature_point/2/{z}/{x}/{y}",
                        "nesne", x, y, yenile)
        for lon, lat, ozl in _karo_noktalari(p, "point", x, y):
            nesneler[ozl["id"]] = (lon, lat, ozl)          # karo sınırındaki tekrarlar id ile teke iner
        g = _karo_indir("https://tiles.mapillary.com/maps/vtp/mly1_public/2/{z}/{x}/{y}",
                        "goruntu", x, y, yenile)
        for lon, lat, ozl in _karo_noktalari(g, "image", x, y):
            goruntuler[ozl["id"]] = (lon, lat, ozl)
        if i % 20 == 0 or i == len(karolar):
            print(f"  {i}/{len(karolar)} karo · {len(nesneler)} nesne · {len(goruntuler)} görüntü")
    return nesneler, goruntuler


# ─── 3. Eşleştirme ─────────────────────────────────────────────────────────
class MahalleBul:
    def __init__(self, mahalleler):
        self.m = mahalleler
        self.agac = STRtree([m["geom"] for m in mahalleler])

    def __call__(self, lon, lat):
        p = Point(lon, lat)
        for i in self.agac.query(p, predicate="intersects"):
            return self.m[i]["ad"]
        return None


class SokakBul:
    """Metrik uzayda en yakın adlı sokak (SOKAK_ESIK_M içinde)."""
    def __init__(self, sokaklar, yerel):
        self.ad = []
        geo = []
        for s in sokaklar:
            if s["ad"]:
                self.ad.append(s["ad"])
                geo.append(LineString([yerel.m(*k) for k in s["koord"]]))
        self.agac = STRtree(geo)
        self.yerel = yerel

    def __call__(self, lon, lat):
        p = Point(self.yerel.m(lon, lat))
        i, mesafe = self.agac.query_nearest(p, max_distance=SOKAK_ESIK_M, return_distance=True)
        if len(i) == 0:
            return None, None
        return self.ad[int(i[0])], round(float(mesafe[0]), 1)


class GoruntuBul:
    """Nesne için Mapillary fotoğrafı seçer: FOTO_ESIK_M içinde, nesneyi
    görebilen (360° ya da kamera yönü nesneye dönük) görüntülerden önce en
    yeni yıl, sonra en yakın olan."""
    def __init__(self, goruntuler, yerel):
        self.yerel = yerel
        self.izgara = defaultdict(list)
        for gid, (lon, lat, ozl) in goruntuler.items():
            x, y = yerel.m(lon, lat)
            yil = (datetime.fromtimestamp(ozl["captured_at"] / 1000, timezone.utc).year
                   if ozl.get("captured_at") else 0)
            self.izgara[(int(x // FOTO_ESIK_M), int(y // FOTO_ESIK_M))].append(
                (x, y, str(gid), yil, bool(ozl.get("is_pano")), ozl.get("compass_angle")))

    def __call__(self, lon, lat):
        x, y = self.yerel.m(lon, lat)
        cx, cy = int(x // FOTO_ESIK_M), int(y // FOTO_ESIK_M)
        en_iyi = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for gx, gy, gid, yil, pano, yon in self.izgara.get((cx + dx, cy + dy), ()):
                    d = math.hypot(x - gx, y - gy)
                    if d > FOTO_ESIK_M:
                        continue
                    if not pano and yon is not None and d > 1:
                        aci = math.degrees(math.atan2(x - gx, y - gy)) % 360
                        if abs((aci - yon + 180) % 360 - 180) > FOTO_GORUS_DERECE:
                            continue
                    puan = (-yil, d)
                    if en_iyi is None or puan < en_iyi[0]:
                        en_iyi = (puan, gid)
        return en_iyi[1] if en_iyi else None


def harita_linkleri(lon, lat, goruntu_id):
    return {
        "mapillary_url": (f"https://www.mapillary.com/app/?pKey={goruntu_id}&focus=photo"
                          if goruntu_id else
                          f"https://www.mapillary.com/app/?lat={lat}&lng={lon}&z=19"),
        "google_url": f"https://www.google.com/maps/search/?api=1&query={lat},{lon}",
        "yandex_url": f"https://yandex.com/maps/?pt={lon},{lat}&z=19&l=map",
        "osm_url": f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=19/{lat}/{lon}",
    }


# ─── Yakın API: tam adres ──────────────────────────────────────────────────
def _tam_adres(k):
    tip = {"SOKAK": "Sk.", "CADDE": "Cd.", "BULVAR": "Bulv.", "MEYDAN": "Mey."}.get(
        (k.get("sokak_tipi") or "").upper(), (k.get("sokak_tipi") or "").title())
    return f"{k['mahalle']} Mah. {k['sokak']} {tip} No:{k['dis_kapi_no']}, Yıldırım/Bursa"


def adresleri_ekle(kayitlar, turlar):
    """Seçili türlerdeki nesnelere en yakın kapıyı ekler. Sonuçlar önbelleğe
    yazılır; 403/limit durumunda eldekilerle devam edilir."""
    yol = os.path.join(ONBELLEK, "adres.json")
    onbellek = {}
    if os.path.isfile(yol):
        with open(yol, encoding="utf-8") as f:
            onbellek = json.load(f)
    hedef = [k for k in kayitlar if turlar == "hepsi" or k["tur"] in turlar]
    eksik = [k for k in hedef if k["id"] not in onbellek]
    if eksik and not YAKIN_API_KEY:
        print("  YAKIN_API_KEY yok, adres atlandı")
        eksik = []
    if eksik:
        print(f"  {len(hedef)} nesne, {len(eksik)} tanesi sorgulanacak "
              f"(~{len(eksik) // 60 + 1} dk, dakikada 60 istek)")

    def kaydet():
        with open(yol, "w", encoding="utf-8") as f:
            json.dump(onbellek, f, ensure_ascii=False)

    ardisik_hata = 0
    for i, k in enumerate(eksik, 1):
        try:
            r = requests.get(f"{YAKIN_BASE_URL}/rpc/adres_yakin",
                             params={"lon": k["lon"], "lat": k["lat"],
                                     "yaricap_m": ADRES_YARICAP_M, "adet": 1},
                             headers={"X-API-Key": YAKIN_API_KEY, "Accept": "application/json"},
                             timeout=25)
            ardisik_hata = 0
        except requests.RequestException as e:
            # tek tük zaman aşımı işi bitirmesin; üst üste 5 hatada bırak
            ardisik_hata += 1
            print(f"  Yakın API bağlantı hatası ({type(e).__name__}) #{ardisik_hata}")
            if ardisik_hata >= 5:
                print("  Yakın API'ye ulaşılamıyor, adres yarıda kaldı")
                break
            time.sleep(5 * ardisik_hata)
            continue
        if r.status_code == 429:
            time.sleep(60)
            continue                            # bu nesne bir sonraki çalıştırmada
        if r.status_code in (401, 403):
            print(f"  Yakın API {r.status_code}: anahtar ya da IP izni yok, adres yarıda kaldı")
            break
        if not r.ok:
            continue
        sonuc = r.json()
        onbellek[k["id"]] = sonuc[0] if sonuc else None
        if i % 50 == 0:
            kaydet()
            print(f"  adres {i}/{len(eksik)}")
        kalan_gun = r.headers.get("X-RateLimit-Remaining-Day")
        if kalan_gun is not None and int(kalan_gun) < 20:
            print("  günlük Yakın API hakkı bitmek üzere, yarın devam edin")
            break
        time.sleep(1.05)
    kaydet()

    for k in hedef:
        a = onbellek.get(k["id"])
        if a:
            k.update({"kapi_no": a.get("dis_kapi_no"), "uavt_kodu": a.get("uavt_adres_kodu"),
                      "ada": a.get("ada"), "parsel": a.get("parsel"),
                      "kapi_mesafe_m": a.get("mesafe_m"), "tam_adres": _tam_adres(a),
                      "mahalle_belediye": a.get("mahalle")})


def _ad_anahtar(ad):
    tablo = str.maketrans("çğıöşüÇĞİIÖŞÜ", "cgiosucgiiosu")
    return "".join(c for c in (ad or "").translate(tablo).lower() if c.isalnum())


def belediye_mahallesini_uygula(kayitlar, mahalleler):
    """OSM mahalle sınırları belediyeninkiyle birebir değil. Adresi olan
    nesnede belediye mahallesi esas alınır (adı OSM'deki yazımla gösterilir)."""
    osm_ad = {_ad_anahtar(m["ad"]): m["ad"] for m in mahalleler}
    degisen = 0
    for k in kayitlar:
        ad = osm_ad.get(_ad_anahtar(k.get("mahalle_belediye")))
        if ad and ad != k["mahalle"]:
            k["mahalle"] = ad
            degisen += 1
    return degisen


# kova_turu.py sonucu -> özet sütunu
KOVA_KATEGORILERI = ["genel_atik", "kaagit_plastik", "metal", "cam", "giyim", "belirsiz"]
# Kullanıcı kararı (2026-11-03): kovalar YALNIZ BİÇİME göre sınıflandırılır (atık türü gösterilmez).
KOVA_BICIMLERI = ["metal_konteyner", "tekerlekli_plastik", "direk_kovasi", "park_kovasi", "can_kumbara",
                  "giyim_kumbarasi", "kutu_kumbara", "yeralti", "diger"]
YANLIS_TESPIT = "mly_yanlis_kova"     # Mapillary'nin kova dediği ama kova olmayan nesne
KOVA_TEKRAR = "kova_tekrar"          # kural A: yandaki kovayı gösteren, o kova zaten ayrı nokta


def kova_turlerini_ekle(kayitlar):
    yol = os.path.join(ONBELLEK, "kova_turu.json")
    if not os.path.isfile(yol):
        return 0
    with open(yol, encoding="utf-8") as f:
        turler = json.load(f)
    n = 0
    for k in kayitlar:
        t = turler.get(k["id"])
        if k["tur"] != "cop_kovasi" or not t:
            continue
        k.update({
            "kova_kategori": t["kategori"] if t["durum"] == "tamam" else t["durum"],
            "kova_nesne": t.get("nesne"), "kova_tip": t.get("tip"), "kova_renk": t.get("renk"),
            "kova_yazi": t.get("yazi"), "kova_kare": t.get("kanit_kare") or t.get("kare"),
            "kova_inceleme": 1 if t.get("inceleme") else None,   # oylar ayrıldı: insan kontrolü
            "kova_foto_kaynak": t.get("kaynak"), "kova_foto_tarih": t.get("foto_tarih"),
        })
        if t.get("kaynak") == "mapillary" and t.get("foto_id"):
            k["mapillary_url"] = f"https://www.mapillary.com/app/?pKey={t['foto_id']}&focus=photo"
        if t["durum"] == "cop_degil":
            # Mapillary dondurma dolabı vb. nesneleri kova sanıyor: sayımdan çıkar
            k["tur"] = YANLIS_TESPIT
        elif t["durum"] == "tekrar":
            # kova_coklu.py: aynı fiziksel kova başka bir Mapillary noktasında sayılıyor
            k["tur"] = KOVA_TEKRAR
        n += 1
    return n


def tabela_boyutlarini_ekle(kayitlar):
    """tabela_boyut.py sonucu (genişlik/yükseklik/alan) tabelalara eklenir."""
    yol = os.path.join(ONBELLEK, "tabela_boyut.json")
    if not os.path.isfile(yol):
        return 0
    with open(yol, encoding="utf-8") as f:
        boyutlar = json.load(f)
    n = 0
    for k in kayitlar:
        b = boyutlar.get(k["id"])
        if b and b["durum"] == "tamam":
            k.update({"tabela_genislik_m": b["genislik_m"], "tabela_yukseklik_m": b["yukseklik_m"],
                      "tabela_alan_m2": b["alan_m2"], "tabela_olcum_guven": b["guven"]})
            n += 1
        elif b:
            k["tabela_olcum_guven"] = "olculemedi"
        if b and b.get("foto_id"):
            k["mapillary_url"] = f"https://www.mapillary.com/app/?pKey={b['foto_id']}&focus=photo"

    # tabela_metin.py sonucu (okunan yazı, işletme adı; telefonlar maskeli)
    yol = os.path.join(ONBELLEK, "tabela_metin.json")
    if os.path.isfile(yol):
        with open(yol, encoding="utf-8") as f:
            metinler = json.load(f)
        for k in kayitlar:
            m = metinler.get(k["id"])
            if m and m.get("durum") == "tamam":
                k.update({"tabela_isletme_adi": m.get("isletme_adi") or None,
                          "tabela_metin": m.get("metin") or None, "tabela_kare": m.get("kare")})
    return n


def kapsama_hesapla(sokaklar, goruntuler, mahalle_bul, yerel):
    """Her mahallede sokak uzunluğunun yüzde kaçında KAPSAMA_ESIK_M içinde
    görüntü var: tüm yıllar ve GUNCEL_YIL sonrası ayrı ayrı."""
    hucre = KAPSAMA_ESIK_M
    izgara_tum, izgara_guncel = defaultdict(list), defaultdict(list)
    for lon, lat, ozl in goruntuler.values():
        x, y = yerel.m(lon, lat)
        anahtar = (int(x // hucre), int(y // hucre))
        izgara_tum[anahtar].append((x, y))
        if ozl.get("captured_at") and datetime.fromtimestamp(
                ozl["captured_at"] / 1000, timezone.utc).year >= GUNCEL_YIL:
            izgara_guncel[anahtar].append((x, y))

    def yakin_var(izgara, x, y):
        cx, cy = int(x // hucre), int(y // hucre)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for gx, gy in izgara.get((cx + dx, cy + dy), ()):
                    if (gx - x) ** 2 + (gy - y) ** 2 <= hucre * hucre:
                        return True
        return False

    sayac = defaultdict(lambda: [0, 0, 0])   # mahalle -> [örnek, kapsanan, güncel kapsanan]
    for s in sokaklar:
        cizgi_m = LineString([yerel.m(*k) for k in s["koord"]])
        cizgi_ll = LineString(s["koord"])
        adim = max(1, int(cizgi_m.length // KAPSAMA_ADIM_M))
        for j in range(adim + 1):
            oran = j / adim
            pm = cizgi_m.interpolate(oran, normalized=True)
            pl = cizgi_ll.interpolate(oran, normalized=True)
            mah = mahalle_bul(pl.x, pl.y)
            if mah is None:
                continue
            say = sayac[mah]
            say[0] += 1
            if yakin_var(izgara_tum, pm.x, pm.y):
                say[1] += 1
            if yakin_var(izgara_guncel, pm.x, pm.y):
                say[2] += 1
    return {m: {"sokak_km": round(v[0] * KAPSAMA_ADIM_M / 1000, 1),
                "kapsama_yuzde": round(100 * v[1] / v[0], 1) if v[0] else 0.0,
                "guncel_kapsama_yuzde": round(100 * v[2] / v[0], 1) if v[0] else 0.0}
            for m, v in sayac.items()}


# ─── 4. Yazım ──────────────────────────────────────────────────────────────
# nesneler tablosu / Excel "Nesneler" sayfası sütunları (sıra = çıktı sırası)
NESNE_SUTUNLARI = [
    ("id", "TEXT PRIMARY KEY"), ("tur", "TEXT"), ("kova_kategori", "TEXT"),
    ("kova_nesne", "TEXT"), ("kova_tip", "TEXT"), ("kova_renk", "TEXT"), ("kova_yazi", "TEXT"),
    ("kova_inceleme", "INTEGER"),
    ("mahalle", "TEXT"), ("mahalle_belediye", "TEXT"), ("sokak", "TEXT"),
    ("tam_adres", "TEXT"), ("kapi_no", "TEXT"), ("uavt_kodu", "INTEGER"),
    ("ada", "TEXT"), ("parsel", "TEXT"),
    ("kapi_mesafe_m", "REAL"), ("sokak_mesafe_m", "REAL"), ("lat", "REAL"), ("lon", "REAL"),
    ("ilk_gorulen", "TEXT"), ("son_gorulen", "TEXT"), ("mapillary_url", "TEXT"),
    ("google_url", "TEXT"), ("yandex_url", "TEXT"), ("osm_url", "TEXT"),
    ("mly_goruntu_id", "TEXT"), ("mly_deger", "TEXT"),
    ("kova_kare", "TEXT"), ("kova_foto_kaynak", "TEXT"), ("kova_foto_tarih", "TEXT"),
    ("tabela_genislik_m", "REAL"), ("tabela_yukseklik_m", "REAL"), ("tabela_alan_m2", "REAL"),
    ("tabela_olcum_guven", "TEXT"), ("tabela_isletme_adi", "TEXT"), ("tabela_metin", "TEXT"),
    ("tabela_kare", "TEXT"),
]


def _excel_yaz(kayitlar, satirlar, sutunlar, turlar):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    for sayfa, basliklar, veri in (
            ("Mahalle Özeti", sutunlar, satirlar),
            ("Nesneler", [c for c, _ in NESNE_SUTUNLARI],
             [k for k in kayitlar if k["tur"] in turlar])):
        ws = wb.active if sayfa == "Mahalle Özeti" else wb.create_sheet()
        ws.title = sayfa
        ws.append(basliklar)
        for h in ws[1]:
            h.font = Font(bold=True)
        link_sutun = {i + 1 for i, c in enumerate(basliklar) if c.endswith("_url")}
        for r, k in enumerate(veri, start=2):
            ws.append([k.get(c) for c in basliklar])
            for c in link_sutun:
                hucre = ws.cell(row=r, column=c)
                if hucre.value:
                    hucre.hyperlink = hucre.value
                    hucre.value = "aç"
                    hucre.style = "Hyperlink"
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
        for i, c in enumerate(basliklar, start=1):
            ws.column_dimensions[get_column_letter(i)].width = (
                6 if i in link_sutun else 45 if c == "tam_adres" else max(10, len(c) + 2))
    wb.save(XLSX_YOL)


def yaz(kayitlar, mahalleler, kapsama):
    # dosyayı silmek yerine tabloları yeniden kur: kova_turu / tabela_boyut
    # aynı anda okuyorsa Windows silmeye izin vermez
    db = sqlite3.connect(DB_YOL, timeout=60)
    db.execute("DROP TABLE IF EXISTS nesneler")
    db.execute("DROP TABLE IF EXISTS mahalle_ozet")
    adlar = [c for c, _ in NESNE_SUTUNLARI]
    db.execute(f"CREATE TABLE nesneler ({', '.join(f'{c} {t}' for c, t in NESNE_SUTUNLARI)})")
    db.executemany(f"INSERT INTO nesneler VALUES ({','.join('?' * len(adlar))})",
                   [[k.get(c) for c in adlar] for k in kayitlar])
    db.execute("CREATE INDEX ix_mah_tur ON nesneler(mahalle, tur)")

    turlar = list(dict.fromkeys(TURLER.values())) + [YANLIS_TESPIT, KOVA_TEKRAR]
    sayim = Counter((k["mahalle"], k["tur"]) for k in kayitlar)
    kova_sayim = Counter((k["mahalle"], k.get("kova_tip")) for k in kayitlar
                         if k["tur"] == "cop_kovasi")
    kova_sutun = [f"kova_{c}" for c in KOVA_BICIMLERI] + ["kova_bicim_bilinmiyor"]
    # ölçülen tabelaların toplam alanı (ölçülemeyenler alana katılmaz, adette sayılır)
    tabela_alan = defaultdict(float)
    for k in kayitlar:
        if k.get("tabela_alan_m2"):
            tabela_alan[(k["mahalle"], k["tur"])] += k["tabela_alan_m2"]
    satirlar = []
    for m in sorted(mahalleler, key=lambda m: m["ad"]):
        ad = m["ad"]
        kp = kapsama.get(ad, {"sokak_km": 0, "kapsama_yuzde": 0, "guncel_kapsama_yuzde": 0})
        satir = {"mahalle": ad, **kp}
        for t in turlar:
            satir[t] = sayim.get((ad, t), 0)
        for c in KOVA_BICIMLERI:
            satir[f"kova_{c}"] = kova_sayim.get((ad, c), 0)
        satir["kova_bicim_bilinmiyor"] = satir["cop_kovasi"] - sum(
            satir[f"kova_{c}"] for c in KOVA_BICIMLERI)
        for t in ("magaza_tabelasi", "reklam_tabelasi"):
            satir[f"{t}_m2"] = round(tabela_alan.get((ad, t), 0.0), 1)
        satirlar.append(satir)

    sutunlar = (["mahalle", "sokak_km", "kapsama_yuzde", "guncel_kapsama_yuzde", "cop_kovasi"]
                + kova_sutun + ["magaza_tabelasi", "magaza_tabelasi_m2",
                                "reklam_tabelasi", "reklam_tabelasi_m2"]
                + [t for t in turlar if t not in ("cop_kovasi", "magaza_tabelasi", "reklam_tabelasi")])
    db.execute(f"CREATE TABLE mahalle_ozet ({', '.join(c + ' ' + ('TEXT' if c == 'mahalle' else 'REAL') for c in sutunlar)})")
    db.executemany(f"INSERT INTO mahalle_ozet VALUES ({','.join('?' * len(sutunlar))})",
                   [[s[c] for c in sutunlar] for s in satirlar])
    db.commit()
    db.close()

    # utf-8-sig: Excel Türkçe karakterleri doğru açsın
    with open(CSV_YOL, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=sutunlar, delimiter=";")
        w.writeheader()
        w.writerows(satirlar)

    with open(GEOJSON_YOL, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": [
            {"type": "Feature",
             "geometry": {"type": "Point", "coordinates": [k["lon"], k["lat"]]},
             "properties": {c: k[c] for c in k if c not in ("lon", "lat")}}
            for k in kayitlar if k["tur"] in turlar]}, f, ensure_ascii=False)

    _excel_yaz(kayitlar, satirlar, sutunlar, turlar)
    return satirlar


def main():
    if not TOKEN:
        sys.exit("MAPILLARY_TOKEN .env içinde yok.")
    yenile = "--yenile" in sys.argv
    adres_secimi = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--adres=")),
                        "cop_kovasi")
    adres_turleri = ("hepsi" if adres_secimi == "hepsi" else
                     set() if adres_secimi == "yok" else set(adres_secimi.split(",")))
    os.makedirs(ONBELLEK, exist_ok=True)

    print("1/4 OSM mahalle sınırları ve sokaklar")
    ilce, mahalleler = osm_mahalleler(yenile)
    sokaklar = osm_sokaklar(yenile)
    print(f"  {len(mahalleler)} mahalle, {len(sokaklar)} yol parçası")

    print("2/4 Mapillary karoları")
    nesneler, goruntuler = mapillary_topla(ilce, yenile)

    print("3/4 Mahalle / sokak eşleştirme")
    c = ilce.centroid
    yerel = Yerel(c.x, c.y)
    mahalle_bul = MahalleBul(mahalleler)
    sokak_bul = SokakBul(sokaklar, yerel)
    goruntu_bul = GoruntuBul(goruntuler, yerel)
    kayitlar = []
    for nid, (lon, lat, ozl) in nesneler.items():
        mah = mahalle_bul(lon, lat)
        if mah is None:                       # ilçe dışı
            continue
        sokak, mesafe = sokak_bul(lon, lat)
        deger = ozl.get("value", "")
        lon, lat = round(lon, 7), round(lat, 7)
        gid = goruntu_bul(lon, lat)
        kayitlar.append({"id": str(nid), "tur": TURLER.get(deger, deger), "mly_deger": deger,
                         "mahalle": mah, "sokak": sokak, "sokak_mesafe_m": mesafe,
                         "lon": lon, "lat": lat,
                         "ilk_gorulen": _ms_tarih(ozl.get("first_seen_at")),
                         "son_gorulen": _ms_tarih(ozl.get("last_seen_at")),
                         "mly_goruntu_id": gid, **harita_linkleri(lon, lat, gid)})
    ilcedeki_goruntu = {k: v for k, v in goruntuler.items() if mahalle_bul(v[0], v[1])}
    kapsama = kapsama_hesapla(sokaklar, ilcedeki_goruntu, mahalle_bul, yerel)

    if adres_turleri:
        print(f"    Yakın API adresleri ({adres_secimi})")
        adresleri_ekle(kayitlar, adres_turleri)
        print(f"    belediye mahallesi esas alındı: {belediye_mahallesini_uygula(kayitlar, mahalleler)} nesnede mahalle değişti")
    print(f"    kova türü (kova_turu.py): {kova_turlerini_ekle(kayitlar)} kova")
    print(f"    tabela boyutu (tabela_boyut.py): {tabela_boyutlarini_ekle(kayitlar)} tabela")

    print("4/4 Yazım")
    satirlar = yaz(kayitlar, mahalleler, kapsama)

    tur_say = Counter(k["tur"] for k in kayitlar)
    print(f"\nYıldırım: {len(kayitlar)} nesne, {len(ilcedeki_goruntu)} görüntü")
    for t in dict.fromkeys(TURLER.values()):
        print(f"  {t:20s} {tur_say.get(t, 0)}")
    print("\nÇöp kovası en çok olan 10 mahalle (kapsama ile):")
    for s in sorted(satirlar, key=lambda s: -s["cop_kovasi"])[:10]:
        print(f"  {s['mahalle']:25s} {s['cop_kovasi']:4d} kova · kapsama %{s['kapsama_yuzde']}"
              f" (güncel %{s['guncel_kapsama_yuzde']})")
    print("\nKova biçimleri:", dict(Counter(k.get("kova_tip") or "bilinmiyor"
                                            for k in kayitlar if k["tur"] == "cop_kovasi")))
    print(f"Mapillary'nin kova dediği ama kova olmayan: {tur_say.get(YANLIS_TESPIT, 0)}")
    foto = sum(1 for k in kayitlar if k["mly_goruntu_id"])
    adresli = sum(1 for k in kayitlar if k.get("tam_adres"))
    print(f"\nFotoğraf linki: {foto}/{len(kayitlar)} · tam adres: {adresli}")
    print(f"\n-> {XLSX_YOL}\n-> {DB_YOL}\n-> {CSV_YOL}\n-> {GEOJSON_YOL}")


if __name__ == "__main__":
    main()
