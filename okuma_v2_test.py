# -*- coding: utf-8 -*-
#
# OKUMA v1 / v2 KARŞILAŞTIRMA — doğru cevap: Claude'un Mapillary fotoğraflarından verdiği kararlar.
# Test kümesi: siniflandirici.py'nin DİZİ bazında ayırdığı test dizilerindeki tabela kırpıntıları.
#   python okuma_v2_test.py oku [--limit=N]   -> v2 okumaları (okuma_v2.json, kaldığı yerden)
#   python okuma_v2_test.py olc               -> v1 vs v2 (+ sınıflandırıcı) ölçüm tablosu
# Ölçü (kırpıntı başına): doğru kabul (gerçek dükkân, en az bir DOĞRU ad) · kaçırılan · yanlış kabul (dükkân
# olmayan kırpıntıdan ad) · fazladan ad (gerçek dükkân kırpıntısında listede olmayan ek ad: logo, slogan...)

import json
import os
import sys
import time
from collections import Counter

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import dukkan_oku as d  # noqa: E402
import okuma_v2 as v2  # noqa: E402

VERI = os.path.join(_KOKIN, "_modeller", "siniflandirici", "veri.json")
LIMIT = next((int(a.split("=", 1)[1]) for a in sys.argv if a.startswith("--limit=")), None)


def test_kume():
    v = d._oku_json(VERI)
    return [r for r in v["dukkan"] if r["test"]]


def oku():
    sonuc = d._oku_json(v2.SONUC_YOL)
    isler = [r["kirp"] for r in test_kume() if r["kirp"] not in sonuc and os.path.exists(v2.genis_yol(r["kirp"]))]
    isler = isler[:LIMIT]
    print(f"{len(isler)} test kırpıntısı v2 ile okunacak", flush=True)
    t0 = time.time()
    for n, k in enumerate(isler, 1):
        try:
            sonuc[k] = v2.sor(k)
        except Exception as e:
            print("  hata:", str(e)[:100], flush=True)
            continue
        if n % 20 == 0 or n == len(isler):
            d._yaz_json(v2.SONUC_YOL, sonuc)
            print(f"  {n}/{len(isler)} · {(time.time() - t0) / n:.1f} sn", flush=True)
    d._yaz_json(v2.SONUC_YOL, sonuc)


def _v1_karar(o, mahalle_ad):
    out = []
    for x in o["dukkanlar"]:
        a = " ".join(d._norm(x["ad"] or x["metin"]))
        if len(a) < 3 or set(a.split()) <= d.GENEL or d._dukkan_degil(a, x["metin"] or "") or a in mahalle_ad:
            continue
        out.append(x["ad"] or x["metin"])
    return out


def olc():
    okuma = d._oku_json(d.OKUMA_YOL)
    s2 = d._oku_json(v2.SONUC_YOL)
    dk = d._oku_json(os.path.join(d.KLASOR, "dukkanlar_teyit.geojson"))["features"]
    dogru_ad = {}
    for f in dk:
        for k in f["properties"]["kanit"]:
            dogru_ad.setdefault(k, []).append(" ".join(d._norm(f["properties"]["ad"])))
    mahalle_ad = {" ".join(t for t in d._norm(a) if t not in ("mahallesi", "mahellesi", "mehallesi"))
                  for a, _ in d.ilce_ayar.sinir()[1]}
    kume = [r for r in test_kume() if r["kirp"] in s2]
    tablo = {}
    for ad, fn in (("v1 (eski)", lambda k: _v1_karar(okuma.get(k, {"dukkanlar": []}), mahalle_ad)),
                   ("v2 (yeni)", lambda k: [x["metin"] for x in v2.karar(s2[k])])):
        c = Counter()
        for r in kume:
            k = r["kirp"]
            adlar = [" ".join(d._norm(a)) for a in fn(k)]
            if r["y"] == 1:
                dogru = dogru_ad.get(k, [])
                isabet = [a for a in adlar if any(d._ayni(a, g) for g in dogru)]
                c["dogru_kabul" if isabet else "kacirilan"] += 1
                c["fazladan_ad"] += len(adlar) - len(isabet)
            else:
                c["yanlis_kabul" if adlar else "dogru_ret"] += 1
                c["yanlis_ad"] += len(adlar)
        pos = c["dogru_kabul"] + c["kacirilan"]
        neg = c["yanlis_kabul"] + c["dogru_ret"]
        top_ad = c["dogru_kabul"] + c["fazladan_ad"] + c["yanlis_ad"]
        tablo[ad] = {**c, "bulma_orani": round(c["dogru_kabul"] / max(1, pos), 3),
                     "yanlis_alarm_orani": round(c["yanlis_kabul"] / max(1, neg), 3),
                     "ad_dogrulugu": round(c["dogru_kabul"] / max(1, top_ad), 3)}
    print(f"test kırpıntısı {len(kume)} (gerçek dükkân {sum(r['y'] for r in kume)})")
    for ad, t in tablo.items():
        print(f"  {ad}: bulma %{100 * t['bulma_orani']:.0f} · dükkân olmayana ad verme %"
              f"{100 * t['yanlis_alarm_orani']:.0f} · çıkan adların doğru oranı %{100 * t['ad_dogrulugu']:.0f} · {dict(t)}")
    print("v2 nesne dağılımı:", dict(Counter(s2[r["kirp"]]["nesne"] for r in kume)))
    return tablo


if __name__ == "__main__":
    {"oku": oku, "olc": olc}[sys.argv[1]]()
