# -*- coding: utf-8 -*-
#
# DÜKKÂN OKUMA KONTROLLERİ (kullanıcı onayı 2026-11-12: 1, 2, 6, 7, 8 her okumada; 3, 4, 9 ilk turdan sonra)
#   1 tutarlılık : aynı yerin 2 kırpıntısı varsa okunan adlar örtüşüyor mu?
#   2 eski kıyas : eski düzenin işletme listesinde (isletmeler.geojson) 15 m içinde benzer ad var mı?
#                  -> uyumlu / farkli (yeni açılmış ya da okuma hatası) / eskide_yok
#   6 sayı       : bir kırpıntıda >5 dükkân (komşu karışması) ya da 0 dükkân
#   7 örnek      : rastgele örnek listesi (Claude gözle bakar)
#   8 şüpheli    : 1/2/6'dan işaretlenenler (Claude gözle bakar)
#   python dukkan_kontrol.py      -> _canli/yildirim_v2/kontrol.json + özet

import difflib
import json
import math
import os
import random
import sys
from collections import Counter, defaultdict

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import dukkan_oku as d  # noqa: E402

ESKI_YOL = os.path.join(_KOKIN, "isletmeler.geojson")
CIKTI = os.path.join(d.KLASOR, "kontrol.json")


def _ad(s):
    return " ".join(d._norm(s))


def _benzer(a, b):
    a, b = _ad(a), _ad(b)
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def main():
    yer, okuma = d._oku_json(d.YER_YOL), d._oku_json(d.OKUMA_YOL)
    eski = [(f["geometry"]["coordinates"][1], f["geometry"]["coordinates"][0], f["properties"].get("ad") or "",
             f["properties"].get("tabela_metni") or "")
            for f in (d._oku_json(ESKI_YOL).get("features", []) if d.ilce_ayar.VARSAYILAN else [])]   # eski liste yalnız Yıldırım
    yer_ok = defaultdict(list)
    okuma = {k: o for k, o in okuma.items() if o.get("yer") in yer}     # ilçe dışı okumalar sayılmaz
    for k, o in okuma.items():
        yer_ok[o["yer"]].append((k, o["dukkanlar"]))
    sonuc = {"tutarsiz": [], "sayi_fazla": [], "sayi_sifir": [], "eski": Counter(), "eski_farkli": []}
    for y, lst in yer_ok.items():
        v = yer[y]
        # 1 tutarlılık
        if len(lst) == 2 and lst[0][1] and lst[1][1]:
            a = [x["ad"] or x["metin"] for x in lst[0][1]]
            b = [x["ad"] or x["metin"] for x in lst[1][1]]
            if max((_benzer(p, q) for p in a for q in b), default=0) < 0.6:
                sonuc["tutarsiz"].append({"yer": y, "kirp": [lst[0][0], lst[1][0]], "a": a, "b": b})
        for k, dk in lst:
            # 6 sayı
            if len(dk) > 5:
                sonuc["sayi_fazla"].append({"yer": y, "kirp": k, "n": len(dk)})
            if not dk:
                sonuc["sayi_sifir"].append({"yer": y, "kirp": k})
            # 2 eski kıyas
            for x in dk:
                ad = x["ad"] or x["metin"]
                yakin = [e for e in eski if d._m((e[0], e[1]), (v["lat"], v["lon"])) <= 15]
                if not yakin:
                    sonuc["eski"]["eskide_yok"] += 1
                    continue
                en = max(max(_benzer(ad, e[2]), _benzer(ad, e[3])) for e in yakin)
                if en >= 0.7:
                    sonuc["eski"]["uyumlu"] += 1
                else:
                    sonuc["eski"]["farkli"] += 1
                    sonuc["eski_farkli"].append({"yer": y, "kirp": k, "okunan": ad,
                                                 "eski": [e[2] or e[3][:40] for e in yakin][:4]})
    rnd = random.Random(7)
    dolu = [k for k, o in okuma.items() if o["dukkanlar"]]
    sonuc["ornek"] = rnd.sample(dolu, min(24, len(dolu)))
    sonuc["eski"] = dict(sonuc["eski"])
    d._yaz_json(CIKTI, sonuc)
    top = sum(sonuc["eski"].values())
    print(f"okunan kırpıntı {len(okuma)} · yer {len(yer_ok)}")
    print(f"1 tutarsız (2 kırpıntılı yer): {len(sonuc['tutarsiz'])}")
    print(f"6 >5 dükkân: {len(sonuc['sayi_fazla'])} · dükkânsız kırpıntı: {len(sonuc['sayi_sifir'])} "
          f"(%{100 * len(sonuc['sayi_sifir']) / max(1, len(okuma)):.0f})")
    print(f"2 eski listeyle: " + ", ".join(f"{k} {v} (%{100 * v / max(1, top):.0f})" for k, v in sonuc["eski"].items()))


if __name__ == "__main__":
    main()
