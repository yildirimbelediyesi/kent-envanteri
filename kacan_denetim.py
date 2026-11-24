# -*- coding: utf-8 -*-
#
# KAÇAN DÜKKÂN DENETİMİ (2026-11-17; kullanıcı: "Mapillary'de olup dükkân sayılmayan yer var mı?")
# 1) kare  : taranan güzergâhtan RASTGELE N Mapillary 360° karesi indirilir (panorama sonra silinir); 3 görüş
#            yan yana + o karenin 60 m çevresindeki LİSTEDEKİ dükkân adları altına yazılır -> Claude/insan karede
#            görünen her dükkânı listeyle karşılaştırır: bulundu / KAÇTI (bulma oranı ölçülür).
#   C:\yv\Scripts\python.exe kacan_denetim.py kare [N]   -> <ilçe>/_kontrol/kacan_kare_NN.jpg + kacan_kare.json
# 2) yer   : SAM 3'ün bulduğu ama son listede dükkânı OLMAYAN yerlerin kırpıntıları (boş/silinmiş okumalar)
#   python kacan_denetim.py yer                          -> <ilçe>/_kontrol/kacan_yer_NN.jpg + kacan_yer.json
# 3) ipucu : Overture/OSM'de olup taranan sokakta (25 m) listede OLMAYAN işletmeler -> o noktanın Mapillary
#            kırpıntısı/karesi gösterilir; karar YALNIZ fotoğrafa göre (harita karar kaynağı değil).
#   python kacan_denetim.py ipucu                        -> _kontrol/kacan_ipucu.json (+ kare listesi)

import json
import math
import os
import random
import sys

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import dukkan_oku as d  # noqa: E402

KL = os.path.join(d.KLASOR, "_kontrol")


def _liste():
    g = d._oku_json(os.path.join(d.KLASOR, "dukkanlar_teyit.geojson"))["features"]
    return [(f["geometry"]["coordinates"][1], f["geometry"]["coordinates"][0], f["properties"]["ad"]) for f in g]


def kare(n=40):
    from PIL import Image, ImageDraw, ImageFont
    import canli_ilce as ci
    from pano_bakis import bakis
    os.makedirs(KL, exist_ok=True)
    os.makedirs(ci.GECICI, exist_ok=True)
    secim = d._oku_json(os.path.join(d.KLASOR, "kare_secimi.json"))
    kareler = sorted({g for v in secim.values() for g in v})
    rnd = random.Random(int(os.environ.get("KACAN_TOHUM", "2026")))   # yeni örnek için farklı tohum
    rnd.shuffle(kareler)
    liste = _liste()
    font = ImageFont.truetype("arial.ttf", 15)
    out, i = [], 0
    for gid in kareler:
        if len(out) >= n:
            break
        k = ci._guvenli(ci._kare_bilgi, gid)
        if not k or not os.path.exists(k["yol"]):
            continue
        try:
            pano = Image.open(k["yol"])
            gorus = [bakis(pano, k["pusula"], (k["pusula"] + of) % 360, pitch=0, fov=100, genislik=960, yukseklik=640)
                     for of in (-90, 0, 90, 180)]
        finally:
            os.remove(k["yol"])
        yakin = sorted({a for la, lo, a in liste if d._m((la, lo), (k["lat"], k["lon"])) <= 60})
        i += 1
        W = 700
        sh = Image.new("RGB", (W * 2, 467 * 2 + 70), "white")
        for j, gr in enumerate(gorus):
            g = gr.resize((W, 467))
            sh.paste(g, ((j % 2) * W, (j // 2) * 467))
        dr = ImageDraw.Draw(sh)
        dr.text((5, 467 * 2 + 4), f"KARE {i}  ({k['lat']:.5f},{k['lon']:.5f})  LİSTEDE 60 m içinde ({len(yakin)}):",
                fill="red", font=font)
        dr.text((5, 467 * 2 + 26), " · ".join(yakin)[:230] or "(yok)", fill="blue", font=font)
        dr.text((5, 467 * 2 + 46), " · ".join(yakin)[230:460], fill="blue", font=font)
        sh.save(os.path.join(KL, f"kacan_kare_{i:02d}.jpg"), quality=82)
        out.append({"no": i, "id": gid, "lat": k["lat"], "lon": k["lon"], "listede_yakin": yakin})
        print(f"  kare {i}/{n}", flush=True)
    with open(os.path.join(KL, "kacan_kare.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=0)
    print("bitti", len(out), "kare ->", KL)


def yer():
    """Dükkânı listede olmayan SAM 3 yerlerinin geniş görüntüleri (kontrol_sayfa ile aynı biçim)."""
    import kontrol_sayfa as ks
    yer_ = d._oku_json(d.YER_YOL)
    okuma = d._oku_json(d.OKUMA_YOL)
    kanit = {k for f in d._oku_json(os.path.join(d.KLASOR, "dukkanlar_teyit.geojson"))["features"]
             for k in f["properties"]["kanit"]}
    L = []
    for y, v in yer_.items():
        if any(k in kanit for k in v["kirpintilar"]):
            continue
        k = v["kirpintilar"][0]
        adlar = [x["ad"] or x["metin"] for kk in v["kirpintilar"] for x in okuma.get(kk, {}).get("dukkanlar", [])]
        L.append({"ad": (" | ".join(adlar) or "(boş okundu)")[:40], "kirp": k, "kanit": v["kirpintilar"], "yer": y})
    print(f"dükkânı listede olmayan yer: {len(L)} / {len(yer_)}")
    ks._sayfalar("kacan_yer", L)


def ipucu():
    import numpy as np
    g = d._oku_json(os.path.join(d.KLASOR, "nesneler.geojson"))["features"]
    rota = np.array([f["geometry"]["coordinates"][::-1] for f in g if f["properties"]["sinif"] == "tabela"])
    liste = _liste()
    ov = d._oku_json(os.path.join(d.ilce_ayar.ONBELLEK, "overture_places.json"))
    osm = d._oku_json(os.path.join(d.ilce_ayar.ONBELLEK, "osm_dukkanlar.json"))
    aday = []
    for r in [x for x in ov if x.get("ad")] + [x for x in osm if x.get("ad")]:
        if not d.ilce_ayar.icinde(r["lon"], r["lat"]):
            continue
        dd = np.hypot((rota[:, 0] - r["lat"]) * 110540, (rota[:, 1] - r["lon"]) * 111320 * math.cos(math.radians(40.19)))
        if dd.min() > 25:                                   # SAM 3'ün tabela gördüğü noktalara 25 m'den uzak
            continue
        a = " ".join(d._norm(r["ad"]))
        if any(d._m((la, lo), (r["lat"], r["lon"])) <= 80 and d._ayni(a, " ".join(d._norm(b))) for la, lo, b in liste):
            continue
        aday.append({"ad": r["ad"], "lat": r["lat"], "lon": r["lon"], "kategori": r.get("kategori") or r.get("tur")})
    os.makedirs(KL, exist_ok=True)
    with open(os.path.join(KL, "kacan_ipucu.json"), "w", encoding="utf-8") as f:
        json.dump(aday, f, ensure_ascii=False, indent=0)
    print("haritada olup listede olmayan (taranan noktaya 25 m):", len(aday))


if __name__ == "__main__":
    {"kare": lambda: kare(int(sys.argv[2]) if len(sys.argv) > 2 else 40), "yer": yer, "ipucu": ipucu}[sys.argv[1]]()
