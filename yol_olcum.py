# -*- coding: utf-8 -*-
# YOL HASARI MODEL ÖLÇÜMÜ (2026-11-19) — Claude etiketli Yıldırım ölçüm seti (104 kare, eğitime girmedi).
# Kare düzeyi: H = belirgin hasar (belediye için sayılır), N = hasar yok, h = yalnız kılcal, ? = belirsiz.
# Ölçüm: H kareleri bulundu mu (duyarlılık), N karelerinde alarm var mı (yanlış alarm). h / ? sayılmaz.
#   C:\yv\Scripts\python.exe yol_olcum.py <model.pt> [<model2.pt> ...]  [--sayfa]
import json
import os
import sys

import cv2
import numpy as np
from ultralytics import YOLO

K = os.path.dirname(os.path.abspath(__file__))
EVAL = os.path.join(K, "_sentetik", "yol_kaynak")
GT = r"C:\yolveri\yildirim\eval_kare_gt.json"
ESIKLER = (0.15, 0.25, 0.35, 0.5)


def tahmin(model, yol, esik):
    r = model.predict(yol, conf=esik, device=0, verbose=False)[0]
    h = r.orig_shape[0]
    out = []
    for c, s, b in zip(r.boxes.cls, r.boxes.conf, r.boxes.xyxy):
        b = [float(v) for v in b]
        if (b[1] + b[3]) / 2 < 0.45 * h:            # ufuk üstü (yol_durumu ile aynı kural)
            continue
        out.append((int(c), float(s), b))
    return out


def main():
    gt = json.load(open(GT))
    modeller = [a for a in sys.argv[1:] if a.endswith(".pt")]
    sonuc = {}
    for mp in modeller:
        m = YOLO(mp)
        ad = os.path.basename(os.path.dirname(os.path.dirname(mp))) if "weights" in mp else os.path.basename(mp)
        sonuc[ad] = {}
        for e in ESIKLER:
            tp = fn = fp = tn = 0
            for k, g in gt.items():
                if g not in ("H", "N"):
                    continue
                var = bool(tahmin(m, os.path.join(EVAL, k + ".png"), e))
                tp += var and g == "H"
                fn += (not var) and g == "H"
                fp += var and g == "N"
                tn += (not var) and g == "N"
            sonuc[ad][e] = dict(bulunan=f"{tp}/{tp + fn}", yanlis_alarm=f"{fp}/{fp + tn}")
            print(f"{ad:28s} eşik {e:.2f}: belirgin hasar bulundu {tp}/{tp + fn} · hasarsız karede alarm {fp}/{fp + tn}")
        if "--sayfa" in sys.argv:
            sayfa(m, ad, gt)
    json.dump(sonuc, open(os.path.join(r"C:\yolveri\yildirim", "olcum.json"), "w"), indent=1, ensure_ascii=False)


def sayfa(m, ad, gt, esik=0.25):
    """Görsel denetim: tespitli tüm kareler + kaçırılan H kareleri (çerçeve rengi: yeşil H, kırmızı N, sarı h/?)."""
    sl = os.path.join(r"C:\yolveri\yildirim\sayfa", "olcum_" + ad)
    os.makedirs(sl, exist_ok=True)
    sec = []
    for k, g in sorted(gt.items()):
        t = tahmin(m, os.path.join(EVAL, k + ".png"), esik)
        if t or g == "H":
            sec.append((k, g, t))
    W, H = 720, 372
    for p in range(0, len(sec), 6):
        tv = np.full((3 * (H + 26), 2 * W, 3), 30, np.uint8)
        for j, (k, g, t) in enumerate(sec[p:p + 6]):
            im = cv2.imread(os.path.join(EVAL, k + ".png"))
            for c, s, b in t:
                cv2.rectangle(im, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])), (0, 0, 255), 2)
                cv2.putText(im, f"{'BETC'[c]} {s:.2f}", (int(b[0]), max(14, int(b[1]) - 4)), 0, 0.6, (0, 0, 255), 2)
            im = cv2.resize(im, (W, H))
            renk = {"H": (0, 200, 0), "N": (0, 0, 220)}.get(g, (0, 220, 255))
            r, c = divmod(j, 2)
            y, x = r * (H + 26) + 26, c * W
            tv[y:y + H, x:x + W] = im
            cv2.rectangle(tv, (x, y), (x + W - 1, y + H - 1), renk, 3)
            cv2.putText(tv, f"{p + j} {k} gt={g} tespit={len(t)}", (x + 4, y - 6), 0, 0.65, renk, 2)
        cv2.imwrite(os.path.join(sl, f"s{p // 6:02d}.jpg"), tv, [cv2.IMWRITE_JPEG_QUALITY, 85])
    print(ad, ":", len(sec), "kare ->", sl)


if __name__ == "__main__":
    main()
