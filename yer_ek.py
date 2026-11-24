# -*- coding: utf-8 -*-
#
# OKUNMAMIŞ TABELALAR (2026-11-17 kaçan dükkân denetimi: rastgele 30 Mapillary karesinde görünen dükkânların
# yalnız ~%40'ı listedeydi; kök neden: dukkan_oku.yerler 8 m zincirle sokağı birkaç "yere" indirip yer başına
# 1-2 kırpıntı okuyordu -> 7.752 tabelanın 2.070'i okunmuştu).
# Çözüm: ilçe içi bütün tabela tespitleri 3 m'de kümelenir; HİÇ okunmamış her kümeden en çok gözlemli/en büyük
# kırpıntı seçilir ve yeni "yer" (Z#####) olarak eklenir -> dukkan_oku.py oku bunları okur. Eski yerler ve
# Claude kararları değişmez.
#   python yer_ek.py
import glob
import os
import sys

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import dukkan_oku as d  # noqa: E402

KUME_M = 3.0


def main():
    from PIL import Image
    yer, okuma = d._oku_json(d.YER_YOL), d._oku_json(d.OKUMA_YOL)
    mevcut = {k for v in yer.values() for k in v["kirpintilar"]} | set(okuma)
    nes = [n for f in glob.glob(os.path.join(d.KLASOR, "diziler", "*.json"))
           for n in d._oku_json(f).get("nesneler", [])
           if n["sinif"] == "tabela" and n.get("kirp") and d.ilce_ayar.icinde(n["lon"], n["lat"])
           and os.path.exists(os.path.join(d.KLASOR, n["kirp"]))]
    ana = list(range(len(nes)))

    def bul(i):
        while ana[i] != i:
            ana[i] = ana[ana[i]]
            i = ana[i]
        return i
    sira = sorted(range(len(nes)), key=lambda i: nes[i]["lat"])
    for a in range(len(sira)):
        i = sira[a]
        for b in range(a + 1, len(sira)):
            j = sira[b]
            if nes[j]["lat"] - nes[i]["lat"] > KUME_M / 110540:
                break
            if d._m((nes[i]["lat"], nes[i]["lon"]), (nes[j]["lat"], nes[j]["lon"])) <= KUME_M:
                ana[bul(i)] = bul(j)
    kume = {}
    for i, n in enumerate(nes):
        kume.setdefault(bul(i), []).append(n)

    def puan(n):
        w, h = Image.open(os.path.join(d.KLASOR, n["kirp"])).size
        return (int(n.get("gozlem") or 1) >= 2, w * h)
    eklenen = 0
    no = max([int(k[1:]) for k in yer if k.startswith("Z")] or [0])
    for grp in kume.values():
        if any(n["kirp"] in mevcut for n in grp):
            continue
        en = max(grp, key=puan)
        no += 1
        yer[f"Z{no:05d}"] = {"lat": sum(n["lat"] for n in grp) / len(grp),
                             "lon": sum(n["lon"] for n in grp) / len(grp), "tabela_sayisi": len(grp),
                             "kirpintilar": [en["kirp"]], "dizi": os.path.basename(en["kirp"])[:8], "ek": True}
        eklenen += 1
    d._yaz_json(d.YER_YOL, yer)
    print(f"tabela {len(nes)} · küme {len(kume)} · eklenen yer {eklenen} · toplam yer {len(yer)}")


if __name__ == "__main__":
    main()
