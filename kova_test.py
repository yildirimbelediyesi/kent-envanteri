# -*- coding: utf-8 -*-
#
# KOVA KARAR SİSTEMİ ÖLÇÜMÜ (2026-11-13) — doğru cevap: Claude'un Mapillary fotoğraflarından verdiği kararlar.
# Test: DİZİ bazında ayrılmış, sınıflandırıcının hiç görmediği diziler.
#   A) yalnız Qwen (eski): kova -> kabul, kova değil -> ret, göremiyorum -> şüpheli
#   B) yalnız sınıflandırıcı: bant (kabul / ret / şüpheli)
#   C) birleşik (yeni): sınıflandırıcı emin -> karar; arası -> Qwen; ikisi çelişir ya da Qwen göremiyorum -> şüpheli
#   python kova_test.py
import json
import os
import sys
from collections import Counter

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import dukkan_oku as d  # noqa: E402

MK = os.path.join(_KOKIN, "_modeller", "siniflandirici")


def birlesik(p, q, kabul, ret):
    if p >= kabul:
        return 1
    if p <= ret:
        return 0
    s = (q or {}).get("sonuc")
    if s == "cop_kovasi" and p >= 0.35:
        return 1
    if s == "baska_nesne" and p <= 0.65:
        return 0
    return None                                     # şüpheli


def main():
    v = d._oku_json(os.path.join(MK, "veri.json"))
    tt = d._oku_json(os.path.join(MK, "test_tahmin.json"))["kova"]
    rap = d._oku_json(os.path.join(MK, "rapor.json"))["kova"]
    q = d._oku_json(os.path.join(d.KLASOR, "kova_qwen_yerel.json"))
    kume = [r for r in v["kova"] if r["test"] and r["kirp"] in tt]
    sist = {
        "A yalnız Qwen": lambda r: {"cop_kovasi": 1, "baska_nesne": 0}.get((q.get(r["kirp"]) or {}).get("sonuc")),
        "B yalnız sınıflandırıcı": lambda r: 1 if tt[r["kirp"]] >= rap["esik_kabul"] else (
            0 if tt[r["kirp"]] <= rap["esik_ret"] else None),
        "C birleşik": lambda r: birlesik(tt[r["kirp"]], q.get(r["kirp"]), rap["esik_kabul"], rap["esik_ret"]),
    }
    print(f"test kova adayı {len(kume)} (gerçek kova {sum(r['y'] for r in kume)})")
    out = {}
    for ad, fn in sist.items():
        c = Counter()
        for r in kume:
            k = fn(r)
            c["supheli" if k is None else ("dogru" if k == r["y"] else
                                           ("yanlis_kabul" if k == 1 else "yanlis_ret"))] += 1
        oto = len(kume) - c["supheli"]
        out[ad] = dict(c)
        print(f"  {ad}: otomatik karar %{100 * oto / len(kume):.0f} · otomatik kararda hata %"
              f"{100 * (c['yanlis_kabul'] + c['yanlis_ret']) / max(1, oto):.1f} "
              f"(yanlış kabul {c['yanlis_kabul']}, yanlış ret {c['yanlis_ret']}) · insana kalan {c['supheli']}")
    return out


if __name__ == "__main__":
    main()
