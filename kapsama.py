# -*- coding: utf-8 -*-
#
# SOKAK KAPSAMASI (2026-11-30) — hattın GERÇEKTEN taradığı güzergâhtan, mahalle başına.
#   kapsama % = OSM sokak uzunluğunun, taranan bir kareye <= KAPSAMA_ESIK_M uzaklıkta olan payı.
#   Girdi : <ilçe klasörü>/diziler/*.json  ("guzergah": [[lon, lat], ...] — canli_ilce.py her taranan kare için yazar)
#           <önbellek>/osm_sokaklar.json + osm_mahalleler.json (mapillary_envanter / ilce_ayar önbelleği)
#   Çıktı : <ilçe klasörü>/kapsama.json  (imza + üretim tarihi + mahalle tablosu)
#
# Neden bu kaynak: eski /api/ozet kapsamayı 2026-11-03 tarihli mapillary_envanter.sqlite'tan (Mapillary'de
# HERHANGİ bir görüntünün olduğu sokaklar) okuyordu; envanter sayıları ise yalnız taranan dizilerden gelir.
# Payda ile pay aynı kaynaktan olmalı. Yeni Mapillary / ek veri dizisi diziler/ klasörüne aynı biçimde yazıldığında
# imza (dosya sayısı + en yeni değişiklik zamanı) değişir ve kapsama kendiliğinden yeniden hesaplanır:
# envanter_cikti.yaz() her çıktıda yazar, web_app.py imza tutmazsa bellekte yeniden hesaplar. Elle bakım yok.
# Ağ isteği YAPMAZ: OSM önbellek dosyaları yoksa None döner (web "kapsama bilinmiyor" gösterir).

import json
import os
from datetime import datetime, timezone

SURUM = 1


def _mahalle_adi(ad):
    for ek in (" Mahallesi", " Mahellesi", " Mehallesi"):
        if ad and ad.endswith(ek):
            return ad[: -len(ek)]
    return ad or ""


def _kaynaklar(klasor, onbellek):
    dz = os.path.join(klasor, "diziler")
    diziler = sorted(os.path.join(dz, f) for f in os.listdir(dz) if f.endswith(".json")) if os.path.isdir(dz) else []
    sokak = os.path.join(onbellek, "osm_sokaklar.json")
    mahalle = os.path.join(onbellek, "osm_mahalleler.json")
    return diziler, sokak, mahalle


def imza(klasor, onbellek):
    """Girdiler değişince değişen kısa anahtar (dosya sayısı + boyut toplamı + en yeni mtime)."""
    diziler, sokak, mahalle = _kaynaklar(klasor, onbellek)
    st = [os.stat(p) for p in diziler + [x for x in (sokak, mahalle) if os.path.isfile(x)]]
    return f"v{SURUM}:{len(diziler)}:{sum(s.st_size for s in st)}:{max((s.st_mtime_ns for s in st), default=0)}"


def hesapla(klasor, onbellek):
    """-> dict (bkz. dosya başı) ya da None (OSM önbelleği yok)."""
    from shapely.geometry import LineString, shape
    import mapillary_envanter as me
    diziler, sokak_yol, mahalle_yol = _kaynaklar(klasor, onbellek)
    if not (os.path.isfile(sokak_yol) and os.path.isfile(mahalle_yol)):
        return None
    with open(mahalle_yol, encoding="utf-8") as f:
        mv = json.load(f)
    ilce = shape(mv["ilce"])
    mahalleler = []
    for m in mv["mahalleler"]:
        g = shape(m["geom"])
        if not g.is_empty and ilce.contains(g.representative_point()):
            mahalleler.append({"ad": _mahalle_adi(m["ad"]), "geom": g})
    with open(sokak_yol, encoding="utf-8") as f:
        sokaklar = json.load(f)
    nokta, kare, son = {}, 0, 0.0
    for i, p in enumerate(diziler):
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        kare += d.get("kare", 0)
        son = max(son, os.path.getmtime(p))
        for j, (lon, lat) in enumerate(d.get("guzergah", [])):
            nokta[(i, j)] = (lon, lat, {})              # tarih yok: "güncel" ayrımı yapılmaz
    c = ilce.centroid
    sonuc = me.kapsama_hesapla(sokaklar, nokta, me.MahalleBul(mahalleler), me.Yerel(c.x, c.y))
    tablo = {m["ad"]: {"sokak_km": sonuc.get(m["ad"], {}).get("sokak_km", 0.0),
                       "kapsama_yuzde": sonuc.get(m["ad"], {}).get("kapsama_yuzde", 0.0)} for m in mahalleler}
    km = sum(v["sokak_km"] for v in tablo.values())
    return {"imza": imza(klasor, onbellek), "uretim": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "yontem": f"taranan güzergâh (kare ≤ {me.KAPSAMA_ESIK_M} m) / OSM sokak uzunluğu",
            "dizi": len(diziler), "kare": kare, "guzergah_nokta": len(nokta),
            "son_tarama": datetime.fromtimestamp(son, timezone.utc).isoformat(timespec="seconds") if son else None,
            "toplam": {"sokak_km": round(km, 1),
                       "kapsama_yuzde": round(sum(v["sokak_km"] * v["kapsama_yuzde"] for v in tablo.values()) / km, 1)
                       if km else 0.0},
            "mahalleler": tablo}


def guncel(klasor, onbellek, yaz=True):
    """kapsama.json imzası tutuyorsa onu, değilse yeniden hesaplayıp (yaz=True ise atomik yazıp) döndürür."""
    yol = os.path.join(klasor, "kapsama.json")
    im = imza(klasor, onbellek)
    try:
        with open(yol, encoding="utf-8") as f:
            v = json.load(f)
        if v.get("imza") == im:
            return v
    except (OSError, ValueError):
        pass
    v = hesapla(klasor, onbellek)
    if v is not None and yaz:
        try:
            with open(yol + ".tmp", "w", encoding="utf-8") as f:
                json.dump(v, f, ensure_ascii=False, indent=1)
            os.replace(yol + ".tmp", yol)
        except OSError:
            pass                                        # salt okunur klasör: bellekte kullanılır
    return v


if __name__ == "__main__":
    import sys
    import time
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import ilce_ayar
    t = time.time()
    v = guncel(ilce_ayar.KLASOR, ilce_ayar.ONBELLEK)
    print(f"{time.time() - t:.1f} sn", json.dumps({k: x for k, x in (v or {}).items() if k != "mahalleler"},
                                                  ensure_ascii=False))
