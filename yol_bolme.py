# -*- coding: utf-8 -*-
# YOL HASARI — SOKAK BAZLI BÜYÜK ÖLÇÜM SETİ (2026-11-20)
# Bir noktanın arka karesi 25 m gerideki noktanın ön karesiyle aynı yolu görür -> kare değil SOKAK ayrılır.
# Ayrılan sokakların bütün kareleri (ön + arka) ölçüme gider, eğitime hiç girmez.
# Kare GT (Claude kutu etiketlerinden): H = belirgin hasar (B/E/T/C), h = yalnız kılcal, ? = belirsiz, N = hasar yok.
# Not: GT yalnız aday kutulardan türetilir -> hiç aday çıkmamış hasar "N" sayılır (duyarlılık biraz iyimser).
#   C:\yv\Scripts\python.exe yol_bolme.py          listeler: C:\yolveri\bolme\{A_train,B_train,olcum}.txt + gt
#   A = yalnız tur 1 verisi, B = tur 1 + tur 2; ikisi de ayrılan sokaklar hariç, aynı RDD 5000 ile.
import json
import os
import random
import glob

KL = r"C:\yolveri\yildirim"
OUT = r"C:\yolveri\bolme"
HEDEF_H = 70                       # ölçüm setinde en az bu kadar belirgin hasarlı kare


def main():
    on = json.load(open(os.path.join(KL, "oneri.json"), encoding="utf-8"))
    et = json.load(open(os.path.join(KL, "etiket.json"), encoding="utf-8"))
    gt = {}
    for k, v in on.items():
        if v["bolum"] != "train":
            continue
        kod = [et.get(f"{k}#{j}", "") for j in range(len(v["kutular"]))]
        if any(c in ("B", "E", "T", "C") for c in kod):
            gt[k] = "H"
        elif any(c == "?" for c in kod):
            gt[k] = "?"
        elif any(c.endswith("h") for c in kod):
            gt[k] = "h"
        else:
            gt[k] = "N"
    sokak = {}
    for k in gt:
        sokak.setdefault(k.split("_")[0], []).append(k)
    ad = sorted(sokak)
    random.Random(11).shuffle(ad)
    olcum, h = [], 0
    for s in ad:
        if h >= HEDEF_H:
            break
        olcum += sokak[s]
        h += sum(gt[k] == "H" for k in sokak[s])
    ol = set(olcum)
    img = lambda k: os.path.join(KL, "ds", "train", "images", k + ".jpg")
    os.makedirs(OUT, exist_ok=True)
    rdd = sorted(set(p for p in open(r"C:\yolveri\rdd_train.txt", encoding="utf-8").read().split("\n") if p))
    random.Random(0).shuffle(rdd)
    rdd = rdd[:5000]
    A = [img(k) for k in gt if k not in ol and not k.endswith("_g")]
    B = [img(k) for k in gt if k not in ol]
    for ad_, liste, kat in (("A_train", A, 3), ("B_train", B, 2)):     # tur1/tur2 ile aynı tekrar oranı
        L = liste * kat + rdd
        random.Random(1).shuffle(L)
        open(os.path.join(OUT, ad_ + ".txt"), "w", encoding="utf-8").write("\n".join(L))
        open(os.path.join(OUT, ad_ + ".yaml"), "w", encoding="utf-8").write(
            f"path: C:/yolveri\ntrain: bolme/{ad_}.txt\nval: yildirim/ds/eval/images\nnames:\n"
            "  0: boyuna_catlak\n  1: enine_catlak\n  2: timsah_sirti\n  3: cukur\n")
    open(os.path.join(OUT, "olcum.txt"), "w", encoding="utf-8").write("\n".join(img(k) for k in olcum))
    json.dump({k: gt[k] for k in olcum}, open(os.path.join(OUT, "olcum_gt.json"), "w"), indent=0)
    from collections import Counter
    print(f"ölçüm: {len(ol)} kare / {len({k.split('_')[0] for k in ol})} sokak, GT {dict(Counter(gt[k] for k in ol))}")
    print(f"A eğitim {len(A)} Yıldırım kare · B eğitim {len(B)} Yıldırım kare (+ RDD 5000)")


if __name__ == "__main__":
    main()
