# -*- coding: utf-8 -*-
import os as _os, sys as _sys  # arac/ altına taşındı (2026-11-30): proje kökü yola eklenir, yollar kökten
_ARAC_KOK = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _ARAC_KOK)
#
# Dış veri setlerinin EKSİK sınıflarını SAM 3 ile etiketle (C:\yv, GPU)
# --------------------------------------------------------------------
# Tabela setlerinde (D, E) kovalar, kova setinde (B) tabelalar etiketsiz; YOLO bunları "arka plan"
# diye öğrenir. C (Singapur araç kamerası) etiketleri bozuk -> tamamen SAM 3 ile yeniden.
# Çıktı: C:\yolveri\dis\<set>\sam3_ek\<görüntü>.txt  (YOLO; sınıf 0 kova, 1 tabela) — yolo_egit.py
# bunları setin özgün etiketleriyle birleştirir (C'de özgün etiket kullanılmaz).
#
# Kullanım: C:\yv\Scripts\python.exe sam3_etiketle.py C_litterbin=kova,tabela D_signboard_cse428=kova ...

import os
import sys
import time

from ultralytics.models.sam import SAM3SemanticPredictor

KOK = r"C:\yolveri\dis"
MODEL_YOL = os.path.join(_ARAC_KOK, "_modeller", "sam3", "sam3.pt")
ISTEM = {
    "kova": ["trash can", "dumpster", "wheelie bin", "litter bin attached to a pole",
             "metal litter bin mounted on a pole", "wooden slatted litter bin", "recycling bin",
             "clothing donation bin", "bell-shaped glass recycling container"],
    "tabela": ["store sign", "shop signboard", "billboard"],
}
KARISTIRICI = ["electrical cabinet", "car", "person"]
ESIK = 0.5
MIN_PX = 12
SINIF_NO = {"kova": 0, "tabela": 1}


def _iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    i = ix * iy
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i + 1e-9)


def main():
    p = SAM3SemanticPredictor(overrides=dict(model=MODEL_YOL, task="segment", mode="predict", conf=0.3,
                                             half=True, save=False, verbose=False))
    for is_ in sys.argv[1:]:
        ad, siniflar = is_.split("=")
        siniflar = siniflar.split(",")
        istemler = [i for s in siniflar for i in ISTEM[s]] + KARISTIRICI
        sinif_of = {i: s for s in siniflar for i in ISTEM[s]}
        cikti = os.path.join(KOK, ad, "sam3_ek")
        os.makedirs(cikti, exist_ok=True)
        goruntuler = [os.path.join(d, f) for d, _, fs in os.walk(os.path.join(KOK, ad))
                      if os.path.basename(d) == "images" for f in fs]
        t0, yeni = time.time(), 0
        for n, g in enumerate(goruntuler, 1):
            hedef = os.path.join(cikti, os.path.splitext(os.path.basename(g))[0] + ".txt")
            if os.path.exists(hedef):
                continue
            p.set_image(g)
            r = p(text=istemler)[0]
            H, W = r.orig_shape
            ham = [] if r.boxes is None else [(r.names[int(c)], float(s), [float(v) for v in b]) for c, s, b in
                                              zip(r.boxes.cls.tolist(), r.boxes.conf.tolist(), r.boxes.xyxy.tolist())]
            bastir = [b for i, s, b in ham if i in KARISTIRICI and s >= 0.5]
            sec = []
            for istem, s, b in sorted(ham, key=lambda h: -h[1]):
                sinif = sinif_of.get(istem)
                if not sinif or s < ESIK or min(b[2] - b[0], b[3] - b[1]) < MIN_PX:
                    continue
                if any(_iou(b, x) > 0.6 for x in bastir) or any(_iou(b, x[1]) > 0.5 for x in sec):
                    continue
                sec.append((sinif, b))
            with open(hedef, "w") as f:
                for sinif, b in sec:
                    f.write(f"{SINIF_NO[sinif]} {(b[0] + b[2]) / 2 / W:.5f} {(b[1] + b[3]) / 2 / H:.5f} "
                            f"{(b[2] - b[0]) / W:.5f} {(b[3] - b[1]) / H:.5f}\n")
            yeni += len(sec)
            if n % 200 == 0:
                print(f"  {ad} {n}/{len(goruntuler)} · {yeni} kutu · {(time.time() - t0) / n:.2f} sn", flush=True)
        print(f"{ad}: {len(goruntuler)} görüntü, {yeni} yeni kutu", flush=True)


if __name__ == "__main__":
    main()
