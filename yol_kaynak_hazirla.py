# -*- coding: utf-8 -*-
#
# Yapay yol hasarı için KAYNAK kareler + YERLEŞİM planı (C:\yv, GPU)
# ------------------------------------------------------------------
# 1) yol_durumu.py'de YOLO'nun hiç aday bulmadığı (sağlam) örneklerden ADET kare seçilir,
#    aynı açıyla ham hali çizilir (960x496).
# 2) SAM 3 "asphalt road" maskesi: hasar yalnız asfaltın İÇİNE konur (kaldırım, araç değil).
# 3) Her kareye ORNEK_BASI hasar planlanır: tür rastgele (ağırlıklı), konum asfalt
#    içinde, boyut perspektife göre (alta yakın = büyük). Elipsin >=%97'si asfaltta olmalı.
#
# Çıktı: _sentetik/yol_kaynak/<anahtar>.png, _sentetik/yol_plan.json
# Sonra: C:\yv\Scripts\python.exe comfy_yapay_hasar.py --plan   (ComfyUI, ortak sunucu)

import json
import os
import random

import numpy as np
from ultralytics.models.sam import SAM3SemanticPredictor

import yol_durumu as yd
from comfy_yol_test import ham_kare

_KOKIN = os.path.dirname(os.path.abspath(__file__))
KAYNAK = os.path.join(_KOKIN, "_sentetik", "yol_kaynak")
PLAN_YOL = os.path.join(_KOKIN, "_sentetik", "yol_plan.json")
MODEL_YOL = os.path.join(_KOKIN, "_modeller", "sam3", "sam3.pt")
ADET, ORNEK_BASI = 100, 3
W, H = 960, 496
TUR_AGIRLIK = {"cukur": 0.3, "timsah_sirti": 0.25, "yama": 0.25, "rogar_cokmesi": 0.2}
TOHUM = 21


def main():
    rnd = random.Random(TOHUM)
    os.makedirs(KAYNAK, exist_ok=True)
    with open(yd.ORNEK_YOL, encoding="utf-8") as f:
        sonuc = json.load(f)
    ornekler, _ = yd.ornekler_uret()
    sira = {o["anahtar"]: o for o in ornekler}
    saglam = sorted(k for k, v in sonuc.items() if v.get("durum") == "tamam" and v.get("aday") == 0 and k in sira)
    rnd.shuffle(saglam)
    tahminci = SAM3SemanticPredictor(overrides=dict(model=MODEL_YOL, task="segment", mode="predict",
                                                    conf=0.3, half=True, save=False, verbose=False))
    plan, hazir = [], 0
    for k in saglam:
        if hazir >= ADET:
            break
        ad = k.replace(":", "_")
        yol = os.path.join(KAYNAK, ad + ".png")
        try:
            if not os.path.exists(yol):
                kare = ham_kare(sira[k])
                kare = kare.crop((0, kare.height - H, W, kare.height))
                kare.save(yol)
        except Exception as e:
            print("  atlandı", k, e)
            continue
        tahminci.set_image(yol)
        r = tahminci(text=["asphalt road"])[0]
        if r.masks is None or not len(r.masks):
            continue
        yol_maske = r.masks.data.cpu().numpy().astype(bool).any(axis=0)       # H x W
        if yol_maske[360:, :].mean() < 0.25:                                  # alt kısımda yeterli asfalt yok
            continue
        hazir += 1
        for _ in range(ORNEK_BASI):
            tur = rnd.choices(list(TUR_AGIRLIK), weights=list(TUR_AGIRLIK.values()))[0]
            for _deneme in range(40):
                cy = rnd.uniform(360, 478)
                olcek = (cy - 300) / 190                                       # 0.3 (uzak) .. 1.0 (yakın)
                rx = {"cukur": 60, "timsah_sirti": 120, "yama": 130, "rogar_cokmesi": 40}[tur] * olcek * rnd.uniform(0.7, 1.3)
                ry = rx * rnd.uniform(0.25, 0.35)
                cx = rnd.uniform(rx + 5, W - rx - 5)
                yy, xx = np.ogrid[:H, :W]
                elips = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 <= 1
                if elips.sum() and (yol_maske & elips).sum() / elips.sum() >= 0.97 and cy + ry < H - 2:
                    plan.append({"kare": ad, "tur": tur, "cx": round(cx), "cy": round(cy),
                                 "rx": round(rx), "ry": round(ry)})
                    break
        print(f"  {hazir}/{ADET} {k}")
    with open(PLAN_YOL, "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=0)
    from collections import Counter
    print(f"{hazir} kare, {len(plan)} hasar planı ->", PLAN_YOL, dict(Counter(p["tur"] for p in plan)))


if __name__ == "__main__":
    main()
