# -*- coding: utf-8 -*-
#
# İLÇE AYARI — bütün hat (SAM 3 tarama, dükkân okuma, kova doğrulama, teyit) ilçeyi BURADAN alır.
# 2026-11-13 (kullanıcı: "başka ilçe taraması yapıldığında sıkıntı çıkarmasın"): önceden Yıldırım'a sabit
# yazılmış sınır dosyası, merkez koordinatı, çıktı klasörü ve istemdeki belediye adı buraya taşındı.
#
# Seçim (öncelik sırası): --ilce=Osmangazi --il=Bursa [--mahalle=Kayhan]  >  ortam ENVANTER_ILCE / ENVANTER_IL  >  Yıldırım / Bursa
# Yıldırım geriye uyumludur: _mly_onbellek/ ve _canli/yildirim_v2/ aynen kullanılır.
# Başka ilçe: _mly_onbellek/<il>_<ilce>/ (sınır, Mapillary karoları, Overture, OSM) ve _canli/<il>_<ilce>/
# Yalnız standart kütüphane + shapely (C:\yv ve sistem python'unda çalışır).

import json
import os
import sys
import unicodedata

_KOKIN = os.path.dirname(os.path.abspath(__file__))


def _arg(ad, ortam, varsayilan):
    for a in sys.argv:
        if a.startswith(f"--{ad}="):
            return a.split("=", 1)[1]
    return os.environ.get(ortam) or varsayilan


IL = _arg("il", "ENVANTER_IL", "Bursa")
ILCE = _arg("ilce", "ENVANTER_ILCE", "Yıldırım")


def ascii_ad(s):
    s = s.replace("ı", "i").replace("İ", "I")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return "".join(c if c.isalnum() else "_" for c in s).strip("_")


MAHALLE = _arg("mahalle", "ENVANTER_MAHALLE", "")   # deneme: yalnız bu mahalle (sınır = mahalle poligonu)
SLUG = ascii_ad(ILCE)
VARSAYILAN = (IL, ILCE) == ("Bursa", "Yıldırım")
ONBELLEK = os.path.join(_KOKIN, "_mly_onbellek") if VARSAYILAN \
    else os.path.join(_KOKIN, "_mly_onbellek", f"{ascii_ad(IL)}_{SLUG}")
KLASOR = os.path.join(_KOKIN, "_canli", "yildirim_v2" if VARSAYILAN else f"{ascii_ad(IL)}_{SLUG}")
if MAHALLE:
    KLASOR = os.path.join(_KOKIN, "_canli", f"{ascii_ad(IL)}_{SLUG}_{ascii_ad(MAHALLE)}")
# 2026-11-25: uçtan uca test için klasör geçersiz kılma (tests/uctan_uca_test.py geçici bir klasörde çalışır).
# Ortam değişkeni tanımlı değilse hiçbir şey değişmez. Yama (monkeypatch) yerine içe aktarma anında okunur,
# çünkü YER_YOL gibi türetilmiş yollar KLASOR'dan hemen sonra hesaplanır.
if os.environ.get("ENVANTER_ONBELLEK"):
    ONBELLEK = os.environ["ENVANTER_ONBELLEK"]
if os.environ.get("ENVANTER_KLASOR"):
    KLASOR = os.environ["ENVANTER_KLASOR"]
BELEDIYE = f"{ILCE} Belediyesi"
SECICI = (f'area["name"="{IL}"]["admin_level"="4"]->.il;'
          f'rel(area.il)["name"="{ILCE}"]["admin_level"="6"]->.ilce;'
          '.ilce map_to_area->.a;')
SINIR_YOL = os.path.join(ONBELLEK, "osm_mahalleler.json")


def me():
    """mapillary_envanter'i bu ilçeye ayarlı döndür (sınır sorgusu + karo önbelleği klasörü)."""
    import mapillary_envanter as m
    os.makedirs(ONBELLEK, exist_ok=True)
    m.ONBELLEK = ONBELLEK
    m._ILCE_SECICI = SECICI
    return m


_SINIR = None


def sinir():
    """(ilçe poligonu, [(mahalle adı, poligon)]) — yoksa OSM'den bir kez indirilir."""
    global _SINIR
    if _SINIR is None:
        from shapely.geometry import shape
        if not os.path.exists(SINIR_YOL):
            me().osm_mahalleler(False)
        with open(SINIR_YOL, encoding="utf-8") as f:
            v = json.load(f)
        ilce = shape(v["ilce"])
        mah = [(m["ad"], shape(m["geom"])) for m in v["mahalleler"]]
        mah = [(a, g) for a, g in mah if not g.is_empty and ilce.contains(g.representative_point())]
        if MAHALLE:                                   # deneme: bütün hat yalnız bu mahallenin sınırında çalışır
            sec = [(a, g) for a, g in mah if ascii_ad(a).startswith(ascii_ad(MAHALLE))]
            if not sec:
                raise SystemExit(f"mahalle bulunamadı: {MAHALLE}")
            ilce, mah = sec[0][1], sec[:1]
        _SINIR = (ilce, mah)
    return _SINIR


def icinde(lon, lat):
    from shapely.geometry import Point
    return sinir()[0].contains(Point(lon, lat))


def mahalle(lon, lat):
    from shapely.geometry import Point
    p = Point(lon, lat)
    return next((a for a, g in sinir()[1] if g.contains(p)), None)


def merkez():
    """Yerel metrik koordinat başlangıcı (Yıldırım'da eski sabit korunur: önbellekteki konumlar değişmesin)."""
    if VARSAYILAN:
        return 29.10, 40.19
    b = sinir()[0].bounds
    return round(b[0], 3), round(b[1], 3)


if __name__ == "__main__":
    i, m = sinir()
    print(f"{IL}/{ILCE}: {len(m)} mahalle · sınır kutusu {tuple(round(x, 4) for x in i.bounds)}\n"
          f"  önbellek {ONBELLEK}\n  çıktı    {KLASOR}")
