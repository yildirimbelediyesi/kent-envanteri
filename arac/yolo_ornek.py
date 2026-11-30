# -*- coding: utf-8 -*-
import os as _os, sys as _sys  # arac/ altına taşındı (2026-11-30): proje kökü yola eklenir, yollar kökten
_ARAC_KOK = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _ARAC_KOK)
#
# YOLO sonuçlarını Yıldırım doğrulama görüntülerinde göster + SAM 3 ile hız kıyası (C:\yv, GPU)
# ------------------------------------------------------------------------------------------
# Doğrulama etiketleri SAM 3 + takip + Yıldırım AI süzgecinden geldi (elle değil). Bu yüzden
# "yanlış" denen YOLO kutularının bir kısmı SAM 3'ün kaçırdığı gerçek nesneler olabilir.
# Çizim: yeşil = eşleşti, kırmızı = YOLO buldu / etikette yok, sarı = etikette var / YOLO kaçırdı.
#
# Çıktı: _egitim/yolo_ornek/{dogru,kacirilan,fazla}/*.jpg, ozet.json
# Kullanım: C:\yv\Scripts\python.exe yolo_ornek.py [--ad=ilk] [--sam3=20]

import json
import os
import random
import sys
import time

from PIL import Image, ImageDraw

KOK = _ARAC_KOK
VAL = r"C:\yolveri\birlesik\val"
SINIFLAR = ["kova", "tabela"]
CIKTI = os.path.join(KOK, "_egitim", "yolo_ornek")
ORNEK = 12
CONF = 0.25
RENK = {"eslesti": (40, 200, 60), "fazla": (230, 40, 40), "kacirilan": (250, 200, 0)}


def _iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    i = ix * iy
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i + 1e-9)


def _etiket(ad, W, H):
    yol = os.path.join(VAL, "labels", ad + ".txt")
    out = []
    for s in open(yol).read().split("\n") if os.path.exists(yol) else []:
        p = s.split()
        if len(p) == 5:
            c, x, y, w, h = int(p[0]), *map(float, p[1:])
            out.append((c, [(x - w / 2) * W, (y - h / 2) * H, (x + w / 2) * W, (y + h / 2) * H]))
    return out


def _ciz(gorsel, kutular, yol):
    im = Image.open(gorsel).convert("RGB")
    d = ImageDraw.Draw(im)
    for tur, c, b in kutular:
        d.rectangle(b, outline=RENK[tur], width=3)
        d.text((b[0] + 3, max(0, b[1] - 12)), SINIFLAR[c], fill=RENK[tur])
    im.save(yol, quality=88)


def main():
    from ultralytics import YOLO
    a = dict(x.split("=", 1) for x in sys.argv[1:] if x.startswith("--") and "=" in x)
    model = YOLO(os.path.join(KOK, "_modeller", "kova_tabela_yolo", a.get("--ad", "ilk") + ".pt"))
    gorseller = sorted(os.path.join(VAL, "images", f) for f in os.listdir(os.path.join(VAL, "images")))
    model.predict(gorseller[0], device=0, verbose=False)              # ısınma
    sayac = {s: {"eslesti": 0, "fazla": 0, "kacirilan": 0} for s in SINIFLAR}
    kume = {"dogru": [], "kacirilan": [], "fazla": []}
    t0 = time.time()
    for g in gorseller:
        r = model.predict(g, conf=CONF, device=0, verbose=False)[0]
        H, W = r.orig_shape
        tahmin = [(int(c), b) for c, b in zip(r.boxes.cls.tolist(), r.boxes.xyxy.tolist())]
        gercek = _etiket(os.path.splitext(os.path.basename(g))[0], W, H)
        kullanildi, kutular = set(), []
        for c, b in tahmin:
            en = max(((i, _iou(b, gb)) for i, (gc, gb) in enumerate(gercek) if gc == c and i not in kullanildi),
                     key=lambda x: x[1], default=(None, 0))
            tur = "eslesti" if en[1] >= 0.5 else "fazla"
            if tur == "eslesti":
                kullanildi.add(en[0])
            kutular.append((tur, c, b))
        kutular += [("kacirilan", gc, gb) for i, (gc, gb) in enumerate(gercek) if i not in kullanildi]
        for tur, c, _ in kutular:
            sayac[SINIFLAR[c]][tur] += 1
        turler = {t for t, _, _ in kutular}
        if "fazla" in turler:
            kume["fazla"].append((g, kutular))
        elif "kacirilan" in turler:
            kume["kacirilan"].append((g, kutular))
        elif turler:
            kume["dogru"].append((g, kutular))
    yolo_sn = (time.time() - t0) / len(gorseller)

    random.seed(0)
    for k, liste in kume.items():
        os.makedirs(os.path.join(CIKTI, k), exist_ok=True)
        for g, kutular in random.sample(liste, min(ORNEK, len(liste))):
            _ciz(g, kutular, os.path.join(CIKTI, k, os.path.basename(g)))

    # SAM 3 hızı aynı görüntülerde (canli_ilce ile aynı istemler)
    sam3_sn = None
    n = int(a.get("--sam3", 20))
    if n:
        from ultralytics.models.sam import SAM3SemanticPredictor
        import sam3_etiketle
        p = SAM3SemanticPredictor(overrides=dict(model=sam3_etiketle.MODEL_YOL, task="segment", mode="predict",
                                                 conf=0.3, half=True, save=False, verbose=False))
        istem = sam3_etiketle.ISTEM["kova"] + sam3_etiketle.ISTEM["tabela"] + sam3_etiketle.KARISTIRICI
        ornek = random.sample(gorseller, n)
        p.set_image(ornek[0]), p(text=istem)                              # ısınma
        t0 = time.time()
        for g in ornek:
            p.set_image(g)
            p(text=istem)
        sam3_sn = (time.time() - t0) / n

    ozet = {"goruntu": len(gorseller), "conf": CONF, "sayac": sayac,
            "kume": {k: len(v) for k, v in kume.items()},
            "yolo_sn_goruntu": round(yolo_sn, 4), "sam3_sn_goruntu": sam3_sn and round(sam3_sn, 3)}
    with open(os.path.join(CIKTI, "ozet.json"), "w", encoding="utf-8") as f:
        json.dump(ozet, f, ensure_ascii=False, indent=1)
    print(json.dumps(ozet, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
