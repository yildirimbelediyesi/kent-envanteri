# -*- coding: utf-8 -*-
#
# KIRPINTI KAYNAĞI + GENİŞ KIRPINTI (2026-11-13). canli_ilce.py kırpıntının hangi kare/görüş/kutudan geldiğini
# yazmıyordu. Burada kare önbelleğinden (tespit_onbellek) geri bulunur: kırpıntı boyutu = kutu + pay
# (pay = 0.3*max(w,h)+10, kare 960x640'a kırpılmış) -> aynı karede aynı sınıftan boyutu tutan kutu.
#   python kirp_kaynak.py esle        -> <ilçe>/kirp_kaynak.json {kirp: {foto, ofset, kutu}}
#   python kirp_kaynak.py genis       -> panoramayı MAPILLARY'den indirir (yalnız gerekli kareler, sonra siler),
#                                        her kırpıntı için geniş görüntü: kutunun 1.6 katı genişlik, ALTINA 2.5 kat
#                                        (dükkân kapısı/vitrini görünsün: ATM / şube / pano ayrımı) -> genis/<ad>.jpg
# Yalnız ilçe sınırı içi kırpıntılar. canli_ilce'nin Mapillary yardımcılarını kullanır (C:\yv).

import json
import os
import sys
import time
from collections import defaultdict

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import ilce_ayar  # noqa: E402

KLASOR = ilce_ayar.KLASOR
KAYNAK_YOL = os.path.join(KLASOR, "kirp_kaynak.json")
GENIS_KLASOR = os.path.join(KLASOR, "genis")
GW, GH, FOV = 960, 640, 100


def _oku(yol):
    if os.path.exists(yol):
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _yaz(yol, v):
    with open(yol + ".tmp", "w", encoding="utf-8") as f:
        json.dump(v, f, ensure_ascii=False)
    os.replace(yol + ".tmp", yol)


def _beklenen(b):
    pay = 0.3 * max(b[2] - b[0], b[3] - b[1]) + 10
    x0, y0 = max(0, b[0] - pay), max(0, b[1] - pay)
    x1, y1 = min(GW, b[2] + pay), min(GH, b[3] + pay)
    return round(x1 - x0), round(y1 - y0)


def esle():
    from PIL import Image
    nes = {}
    for f in os.listdir(os.path.join(KLASOR, "diziler")):
        for n in _oku(os.path.join(KLASOR, "diziler", f)).get("nesneler", []):
            if n.get("kirp") and n.get("foto_id"):
                nes[n["kirp"]] = n
    gerek = defaultdict(list)                        # dizi -> [(kirp, foto, sinif)]
    for k, n in nes.items():
        gerek[os.path.basename(k).split("_")[0]].append((k, str(n["foto_id"]), n["sinif"]))
    sonuc, bulunamadi = _oku(KAYNAK_YOL), 0
    for f in os.listdir(os.path.join(KLASOR, "tespit_onbellek")):
        dz = f[:8]
        if dz not in gerek:
            continue
        isler = [x for x in gerek[dz] if x[0] not in sonuc]
        if not isler:
            continue
        kare = {}
        for satir in open(os.path.join(KLASOR, "tespit_onbellek", f), encoding="utf-8"):
            try:
                x = json.loads(satir)
            except ValueError:
                continue
            kare[x["k"]["id"]] = x
        for kirp, foto, sinif in isler:
            x = kare.get(foto)
            if not x or not os.path.exists(os.path.join(KLASOR, kirp)):
                bulunamadi += 1
                continue
            w, h = Image.open(os.path.join(KLASOR, kirp)).size
            aday = [(abs(_beklenen(b)[0] - w) + abs(_beklenen(b)[1] - h), int(of), b)
                    for of, lst in x["t"].items() for s, p, b in lst if s == sinif]
            if not aday:
                bulunamadi += 1
                continue
            fark, of, b = min(aday, key=lambda a: a[0])
            if fark > 3:
                bulunamadi += 1
                continue
            sonuc[kirp] = {"foto": foto, "ofset": of, "kutu": [round(v, 1) for v in b], "pusula": x["k"]["pusula"]}
    _yaz(KAYNAK_YOL, sonuc)
    print(f"eşlenen kırpıntı {len(sonuc)} / {len(nes)} · bulunamayan {bulunamadi}")


def _hedefler():
    """Geniş görüntüsü gereken kırpıntılar: okunan tabela kırpıntıları + ilçe içi kova kırpıntıları."""
    import dukkan_oku as d
    hed = set(d._oku_json(d.OKUMA_YOL)) | {k for v in d._oku_json(d.YER_YOL).values() for k in v["kirpintilar"]}
    for f in d._oku_json(os.path.join(KLASOR, "nesneler.geojson")).get("features", []):
        p = f["properties"]
        if p["sinif"] == "kova" and ilce_ayar.icinde(*f["geometry"]["coordinates"]):
            hed.add(p["kirp"])
    return hed


def genis():
    """Panorama Mapillary'den (thumb_original) indirilir; kırpıntı 3 görüşte şablon eşleştirmeyle bulunur
    (kare önbelleği olmayan ilk diziler için de çalışır); geniş görüntü kesilir; panorama silinir.
    Geniş: yanlara 0.5 kat, ALTINA 2 kat (kapı/vitrin: ATM / şube / pano ayrımı)."""
    import cv2
    import numpy as np
    from PIL import Image
    import canli_ilce as ci
    from pano_bakis import bakis
    os.makedirs(GENIS_KLASOR, exist_ok=True)
    os.makedirs(ci.GECICI, exist_ok=True)
    nes = {}
    for f in os.listdir(os.path.join(KLASOR, "diziler")):
        for n in _oku(os.path.join(KLASOR, "diziler", f)).get("nesneler", []):
            if n.get("kirp") and n.get("foto_id"):
                nes[n["kirp"]] = str(n["foto_id"])
    kay = _oku(KAYNAK_YOL)
    foto_isler = defaultdict(list)
    for kirp in _hedefler():
        if kirp in nes and not os.path.exists(os.path.join(GENIS_KLASOR, os.path.basename(kirp)))                 and os.path.exists(os.path.join(KLASOR, kirp)):
            foto_isler[nes[kirp]].append(kirp)
    test = set((_oku(os.path.join(_KOKIN, "_modeller", "siniflandirici", "veri.json")) or {}).get("test_dizi", []))
    foto_isler = dict(sorted(foto_isler.items(),            # sınıflandırıcı test dizileri önce (ölçüm için)
                             key=lambda kv: not any(os.path.basename(k)[:8] in test for k in kv[1])))
    print(f"{sum(len(v) for v in foto_isler.values())} geniş kırpıntı · {len(foto_isler)} panorama (Mapillary)",
          flush=True)
    import threading
    from concurrent.futures import ThreadPoolExecutor
    kilit = threading.Lock()
    say = {"bul": 0, "yok": 0, "n": 0}
    t0 = time.time()

    def isle(foto, isler):
        k = ci._guvenli(ci._kare_bilgi, foto)
        if not k or not os.path.exists(k["yol"]):
            with kilit:
                say["yok"] += len(isler)
            return
        try:
            pano = Image.open(k["yol"])
            gorus = {}
            for kirp in isler:
                sab = np.asarray(Image.open(os.path.join(KLASOR, kirp)).convert("L"))
                en = None
                ofsetler = [kay[kirp]["ofset"]] if kirp in kay else [-80, 0, 80]
                for of in ofsetler:
                    if of not in gorus:
                        gorus[of] = bakis(pano, k["pusula"], (k["pusula"] + of) % 360, pitch=0, fov=FOV,
                                          genislik=GW, yukseklik=GH)
                    g = np.asarray(gorus[of].convert("L"))
                    if sab.shape[0] > g.shape[0] or sab.shape[1] > g.shape[1]:
                        continue
                    r = cv2.matchTemplate(g, sab, cv2.TM_CCOEFF_NORMED)
                    _, m, _, xy = cv2.minMaxLoc(r)
                    if en is None or m > en[0]:
                        en = (m, of, xy)
                if not en or en[0] < 0.8:
                    with kilit:
                        say["yok"] += 1
                    continue
                m, of, (x, y) = en
                h, w = sab.shape
                x0, x1 = max(0, x - 0.5 * w), min(GW, x + 1.5 * w)
                y0, y1 = max(0, y - 0.2 * h), min(GH, y + h + max(2.0 * h, 120))
                gorus[of].crop((x0, y0, x1, y1)).save(os.path.join(GENIS_KLASOR, os.path.basename(kirp)),
                                                      quality=88)
                with kilit:
                    kay.setdefault(kirp, {"foto": foto, "ofset": of, "kutu": [x, y, x + w, y + h]})
                    say["bul"] += 1
        finally:
            try:
                os.remove(k["yol"])                       # disk: panorama tutulmaz
            except OSError:
                pass
            with kilit:
                say["n"] += 1
                if say["n"] % 100 == 0:
                    _yaz(KAYNAK_YOL, kay)
                    print(f"  {say['n']}/{len(foto_isler)} panorama · {(time.time() - t0) / say['n']:.2f} sn · "
                          f"bulunan {say['bul']} · bulunamayan {say['yok']}", flush=True)

    with ThreadPoolExecutor(4) as ex:                    # 4 eşzamanlı indirme (Mapillary)
        list(ex.map(lambda kv: isle(*kv), foto_isler.items()))
    bul, yok = say["bul"], say["yok"]
    _yaz(KAYNAK_YOL, kay)
    print(f"bitti: geniş {bul} · bulunamayan {yok}")


if __name__ == "__main__":
    {"esle": esle, "genis": genis}[sys.argv[1]]()
