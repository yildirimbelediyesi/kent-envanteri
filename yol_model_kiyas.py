# -*- coding: utf-8 -*-
# YOL HASARI MODEL KIYASI (2026-11-18) — hazır modelleri Yıldırım karelerinde yan yana çalıştırır.
#   eski   : _modeller/rdd/YOLOv8_Small_RDD.pt (lisanssız prototip)
#   tamako : TamAko783/YOLO26s_RDD_Base (AGPL-3.0)
#   vinoth : vinothvikas1987/pothole-detection-yolov8 (Apache-2.0; 4 = Other: rögar/yama/çizgi)
# Kareler: _sentetik/yol_kaynak/*.png (Yıldırım, ileri bakış) + _yol_kareler/*.jpg
# Çıktı  : _egitim/yol_kiyas/sonuc.json + sayfa_*.jpg (her satır: eski | tamako | vinoth)
#   C:\yv\Scripts\python.exe yol_model_kiyas.py [--conf=0.25]
import glob, json, os, sys, time
import cv2
import numpy as np
from ultralytics import YOLO

K = os.path.dirname(os.path.abspath(__file__))
MODELLER = {
    "eski": os.path.join(K, "_modeller", "rdd", "YOLOv8_Small_RDD.pt"),
    "tamako": os.path.join(K, "_modeller", "yol_aday", "tamako", "YOLO26s_RDD_Base.pt"),
    "vinoth": os.path.join(K, "_modeller", "yol_aday", "vinoth", "best.pt"),
}
CIKTI = os.path.join(K, "_egitim", "yol_kiyas")
RENK = {0: (255, 200, 0), 1: (0, 200, 255), 2: (0, 140, 255), 3: (0, 0, 255), 4: (180, 180, 180)}


def tur(ad):
    a = ad.lower()
    if "long" in a: return 0
    if "trans" in a: return 1
    if "allig" in a: return 2
    if "pot" in a: return 3
    return 4


def main():
    conf = float(next((x.split("=")[1] for x in sys.argv if x.startswith("--conf=")), 0.25))
    kareler = sorted(glob.glob(os.path.join(K, "_sentetik", "yol_kaynak", "*.png"))) + \
        sorted(glob.glob(os.path.join(K, "_yol_kareler", "*.jpg")))
    os.makedirs(CIKTI, exist_ok=True)
    sonuc = {os.path.basename(k): {} for k in kareler}
    sure = {}
    for ad, yol in MODELLER.items():
        m = YOLO(yol)
        m.predict(kareler[0], conf=conf, device=0, verbose=False)   # ısınma
        t = time.time()
        for k in kareler:
            r = m.predict(k, conf=conf, device=0, verbose=False, imgsz=640)[0]
            sonuc[os.path.basename(k)][ad] = [
                {"tur": tur(r.names[int(c)]), "ad": r.names[int(c)], "p": round(float(s), 3),
                 "kutu": [round(float(v)) for v in b]}
                for c, s, b in zip(r.boxes.cls, r.boxes.conf, r.boxes.xyxy)]
        sure[ad] = round((time.time() - t) / len(kareler), 3)
    json.dump({"conf": conf, "sure_sn": sure, "kareler": sonuc}, open(os.path.join(CIKTI, "sonuc.json"), "w",
              encoding="utf-8"), ensure_ascii=False, indent=1)
    # özet
    for ad in MODELLER:
        say = [0] * 5
        for v in sonuc.values():
            for x in v[ad]: say[x["tur"]] += 1
        dolu = sum(1 for v in sonuc.values() if v[ad])
        print(f"{ad:7s} {sure[ad]} sn/kare · kutulu kare {dolu}/{len(kareler)} · boyuna {say[0]} enine {say[1]} "
              f"timsah {say[2]} cukur {say[3]} diger {say[4]}")
    # sayfalar: yalnız en az bir modelin bir şey bulduğu kareler, 4 satır/sayfa
    secili = [k for k in kareler if any(sonuc[os.path.basename(k)].values())]
    satirlar = []
    for k in secili:
        img = cv2.imread(k)
        paneller = []
        for ad in MODELLER:
            p = img.copy()
            for x in sonuc[os.path.basename(k)][ad]:
                x1, y1, x2, y2 = x["kutu"]
                cv2.rectangle(p, (x1, y1), (x2, y2), RENK[x["tur"]], 3)
                cv2.putText(p, f"{['boy','enn','tms','CKR','dgr'][x['tur']]} {x['p']:.2f}", (x1, max(18, y1 - 5)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, RENK[x["tur"]], 2)
            cv2.putText(p, f"{ad} | {os.path.basename(k)}", (8, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
            paneller.append(cv2.resize(p, (640, int(640 * p.shape[0] / p.shape[1]))))
        h = max(x.shape[0] for x in paneller)
        satirlar.append(np.hstack([cv2.copyMakeBorder(x, 0, h - x.shape[0] + 6, 0, 4, cv2.BORDER_CONSTANT)
                                   for x in paneller]))
    for i in range(0, len(satirlar), 4):
        grup = satirlar[i:i + 4]
        w = max(x.shape[1] for x in grup)
        cv2.imwrite(os.path.join(CIKTI, f"sayfa_{i // 4 + 1:02d}.jpg"),
                    np.vstack([cv2.copyMakeBorder(x, 0, 0, 0, w - x.shape[1], cv2.BORDER_CONSTANT) for x in grup]),
                    [cv2.IMWRITE_JPEG_QUALITY, 85])
    print(len(secili), "kare sayfaya yazıldı ->", CIKTI)


if __name__ == "__main__":
    main()
