# -*- coding: utf-8 -*-
# GOPRO ÇEKİM ÖNCELİĞİ (2026-11-23) — hangi sokaklar önce çekilmeli?
# Kapsama: sokak her 25 m örneklenir; 10 m içinde 2024+ Mapillary 360° fotoğrafı varsa o nokta "kapsanmış".
# Öncelik (kapsanmayan sokaklar):
#   1 = ana yol (trunk / primary / secondary / tertiary): trafik, otobüs, ticaret, yol hasarı en önemli
#   2 = görüntüsü hiç olmayan mahallelerin ara yolları
#   3 = diğer ara yollar
# Çıktı: _egitim/gopro_oncelik.geojson (+ özet yazdırır). Ağ: yalnız OSM Overpass (yol sınıfı, bir kez, önbellek).
#   python gopro_oncelik.py
import json
import math
import os
import sys
import time
from collections import defaultdict

from shapely.geometry import LineString, shape

K = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, K)
import mapillary_envanter as me  # noqa: E402

ADIM, ESIK = 25, 10
ANA = {"trunk", "primary", "secondary", "tertiary"}
CIKTI = os.path.join(K, "_egitim", "gopro_oncelik.geojson")


def sokaklar_sinifli():
    def uret():
        els = me._overpass(f'[out:json][timeout:300];{me._ILCE_SECICI}'
                           f'way(area.a)["highway"~"^({me.YOL_SINIFLARI})$"];out geom;')
        return [{"ad": e.get("tags", {}).get("name", ""), "sinif": e["tags"]["highway"],
                 "koord": [(p["lon"], p["lat"]) for p in e["geometry"]]}
                for e in els if len(e.get("geometry", [])) >= 2]
    return me._onbellekli_json("osm_sokaklar_sinif.json", uret, False)


def main():
    ilce, mahalleler = me.osm_mahalleler(False)
    sok = sokaklar_sinifli()
    _, goruntuler = me.mapillary_topla(ilce, False)
    c = ilce.centroid
    yerel = me.Yerel(c.x, c.y)
    mahalle_bul = me.MahalleBul(mahalleler)
    izgara = defaultdict(list)
    for gid, (lon, lat, o) in goruntuler.items():
        if not o.get("is_pano") or not o.get("captured_at"):
            continue
        if time.gmtime(o["captured_at"] / 1000).tm_year < 2024:
            continue
        x, y = yerel.m(lon, lat)
        izgara[(int(x // ESIK), int(y // ESIK))].append((x, y))

    def kapsandi(x, y):
        cx, cy = int(x // ESIK), int(y // ESIK)
        return any(math.hypot(gx - x, gy - y) <= ESIK for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                   for gx, gy in izgara.get((cx + dx, cy + dy), ()))

    ozellik, mah_top = [], defaultdict(lambda: [0.0, 0.0])
    for s in sok:
        cz = LineString([yerel.m(*k) for k in s["koord"]])
        n = max(1, int(cz.length // ADIM))
        kap = sum(kapsandi(*cz.interpolate((j + 0.5) / n, normalized=True).coords[0]) for j in range(n))
        orta = LineString(s["koord"]).interpolate(0.5, normalized=True)
        mah = mahalle_bul(orta.x, orta.y)
        if not mah:
            continue
        oran = kap / n
        mah_top[mah][0] += cz.length
        mah_top[mah][1] += cz.length * oran
        ozellik.append({"mah": mah, "ad": s["ad"], "sinif": s["sinif"], "m": cz.length, "oran": oran,
                        "koord": [[round(a, 5), round(b, 5)] for a, b in s["koord"]]})
    goruntusuz = {m for m, (t, k) in mah_top.items() if k / t < 0.02}
    out = []
    for f in ozellik:
        if f["oran"] >= 0.5:
            p = 0
        elif f["sinif"] in ANA:
            p = 1
        elif f["mah"] in goruntusuz:
            p = 2
        else:
            p = 3
        out.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": f["koord"]},
                    "properties": {"oncelik": p, "ad": f["ad"] or "(adsız)", "sinif": f["sinif"],
                                   "mahalle": f["mah"], "uzunluk_m": round(f["m"]),
                                   "kapsama": round(100 * f["oran"])}})
    json.dump({"type": "FeatureCollection", "features": out}, open(CIKTI, "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"))
    km = defaultdict(float)
    for f in out:
        km[f["properties"]["oncelik"]] += f["properties"]["uzunluk_m"] / 1000
    print("km:", {k: round(v, 1) for k, v in sorted(km.items())}, "· toplam", round(sum(km.values()), 1))
    print("görüntüsüz mahalle:", len(goruntusuz), "/", len(mah_top))
    mo = sorted(((m, t / 1000, 100 * k / t) for m, (t, k) in mah_top.items()), key=lambda r: r[2])
    json.dump([{"mahalle": m, "yol_km": round(t, 1), "kapsama": round(o, 1)} for m, t, o in mo],
              open(CIKTI.replace(".geojson", "_mahalle.json"), "w", encoding="utf-8"), ensure_ascii=False)
    print("-> ", CIKTI)


if __name__ == "__main__":
    main()
