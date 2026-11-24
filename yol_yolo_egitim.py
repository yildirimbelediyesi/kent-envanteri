# -*- coding: utf-8 -*-
#
# YOL HASARI dedektörü (YOLO) eğitimi — RDD2022 + onaylı yapay örnekler (C:\yv, GPU)
# ---------------------------------------------------------------------------------
# Eski yol modeli (_modeller/rdd/YOLOv8_Small_RDD.pt) lisanssız; bu betik açık
# lisanslı RDD2022 (CC BY-SA 4.0, Arya ve ark.; dronefreak/RDD2022 YOLO dışa aktarımı)
# ile kendi modelimizi eğitir.
#   Sınıflar: 0 boyuna_catlak, 1 enine_catlak, 2 timsah_sirti, 3 cukur (RDD2022 ile aynı)
#   Ülkeler : Czech, India, Japan, United, China_MotorBike (Norveç otoyolu ve drone yok)
#             India eğitimde HINDISTAN_KAT kez sayılır (Türkiye'ye en yakın bozulma düzeyi)
#   Yapay   : _sentetik/yol_onay.json'da "iyi" denen örnekler; çukur -> 3, timsah sırtı -> 2
#             (rögar / yama RDD sınıfı değil; yeterli onaylı örnek olursa ayrıca eklenir)
# Yapay örnekler YALNIZ eğitimde; doğrulama yalnız GERÇEK (RDD valid) karelerde.
#
# Kullanım:
#   C:\yv\Scripts\python.exe yol_yolo_egitim.py veri                 liste dosyalarını kur
#   C:\yv\Scripts\python.exe yol_yolo_egitim.py egit --ad=rdd        yalnız RDD2022
#   C:\yv\Scripts\python.exe yol_yolo_egitim.py egit --ad=rdd_yapay --sentetik --baslangic=<pt> --epochs=15
# Çıktı: C:\yolveri\ (listeler, yapay örnek kopyaları), _modeller/yol_yolo/<ad>.pt

import json
import os
import shutil
import sys

_KOKIN = os.path.dirname(os.path.abspath(__file__))
RDD = r"C:\rdd2022\data"
VERI = r"C:\yolveri"                         # kısa yol (Windows uzun yol sınırı)
SENTETIK = os.path.join(_KOKIN, "_sentetik", "yol")
ONAY_YOL = os.path.join(_KOKIN, "_sentetik", "yol_onay.json")
MODEL_KLASOR = os.path.join(_KOKIN, "_modeller", "yol_yolo")
ULKELER = ("Czech", "India", "Japan", "United", "China_MotorBike")
HINDISTAN_KAT = 2
SINIFLAR = ["boyuna_catlak", "enine_catlak", "timsah_sirti", "cukur"]
YAPAY_SINIF = {0: 3, 1: 2}                   # comfy_yapay_hasar.py sınıfı -> RDD sınıfı (çukur, timsah)
# Kullanıcı onayı (2026-11-03, 44 örnek): çukur %91, timsah sırtı %100, yama %93, rögar %40 iyi.
# Bakılmamış örneklerden yalnız bu türler kabul edilir; rögar dışarıda. Yama RDD sınıfı değil
# (gerçek RDD karelerindeki yamalar etiketsiz -> çelişki), YAPAY_SINIF'ta olmadığı için girmez.
ONAYSIZ_KABUL = {"cukur", "timsah_sirti"}


def _goruntuler(bolum):
    kok = os.path.join(RDD, "images", bolum)
    for dizin, _, dosyalar in os.walk(kok):
        for d in sorted(dosyalar):
            if d.endswith(".jpg") and d.startswith(ULKELER):
                etiket = os.path.join(dizin.replace(os.sep + "images" + os.sep, os.sep + "labels" + os.sep),
                                      d[:-4] + ".txt")
                if os.path.exists(etiket):
                    yield os.path.join(dizin, d)


def veri():
    os.makedirs(VERI, exist_ok=True)
    egitim = []
    for yol in _goruntuler("train"):
        egitim += [yol] * (HINDISTAN_KAT if os.path.basename(yol).startswith("India") else 1)
    dogrulama = list(_goruntuler("valid"))
    with open(os.path.join(VERI, "rdd_train.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(egitim))
    with open(os.path.join(VERI, "rdd_val.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(dogrulama))

    # onaylı yapay örnekler: images/labels düzenine kopyala, sınıfı RDD'ye çevir
    onay = json.load(open(ONAY_YOL, encoding="utf-8")) if os.path.exists(ONAY_YOL) else {}
    yi, ye = os.path.join(VERI, "sentetik", "images"), os.path.join(VERI, "sentetik", "labels")
    shutil.rmtree(os.path.join(VERI, "sentetik"), ignore_errors=True)
    os.makedirs(yi), os.makedirs(ye)
    yapay = []
    for j in sorted(os.listdir(SENTETIK)):
        if not j.endswith(".json"):
            continue
        ad = j[:-5]
        tur = json.load(open(os.path.join(SENTETIK, j), encoding="utf-8"))["tur"]
        karar = onay.get(ad)
        # kullanıcı "iyi" dediyse; bakılmamışsa yalnız onaylı oranı yüksek türler (ONAYSIZ_KABUL)
        if not (karar == "iyi" or (karar is None and tur in ONAYSIZ_KABUL)):
            continue
        satirlar = []
        for s in open(os.path.join(SENTETIK, ad + ".txt")).read().split("\n"):
            p = s.split()
            if p and int(p[0]) in YAPAY_SINIF:
                satirlar.append(" ".join([str(YAPAY_SINIF[int(p[0])])] + p[1:]))
        if satirlar:
            shutil.copy2(os.path.join(SENTETIK, ad + ".png"), os.path.join(yi, ad + ".png"))
            open(os.path.join(ye, ad + ".txt"), "w").write("\n".join(satirlar) + "\n")
            yapay.append(os.path.join(yi, ad + ".png"))
    with open(os.path.join(VERI, "rdd_yapay_train.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(egitim + yapay))
    for ad, tr in (("rdd", "rdd_train.txt"), ("rdd_yapay", "rdd_yapay_train.txt")):
        with open(os.path.join(VERI, f"{ad}.yaml"), "w", encoding="utf-8") as f:
            f.write(f"path: {VERI}\ntrain: {tr}\nval: rdd_val.txt\nnames:\n" +
                    "".join(f"  {i}: {n}\n" for i, n in enumerate(SINIFLAR)))
    print(f"eğitim {len(egitim)} (India x{HINDISTAN_KAT}) · doğrulama {len(dogrulama)} · onaylı yapay {len(yapay)}")


def egit():
    from ultralytics import YOLO
    a = dict(x.split("=", 1) for x in sys.argv[2:] if x.startswith("--") and "=" in x)
    ad = a.get("--ad", "rdd")
    veri_yaml = os.path.join(VERI, "rdd_yapay.yaml" if "--sentetik" in sys.argv else "rdd.yaml")
    model = YOLO(a.get("--baslangic", "yolo11s.pt"))
    # 2026-11-18: hazır modelden ince ayar için --lr0 (ör. 0.001) -> SGD sabit düşük hız, kısa ısınma
    ek = dict(optimizer="SGD", lr0=float(a["--lr0"]), warmup_epochs=1) if "--lr0" in a else {}
    model.train(data=veri_yaml, epochs=int(a.get("--epochs", 40)), imgsz=640, batch=16, device=0,
                workers=4, patience=10, seed=0, project=os.path.join(VERI, "kosular"), name=ad,
                exist_ok=True, plots=False, verbose=False, **ek)
    os.makedirs(MODEL_KLASOR, exist_ok=True)
    shutil.copy2(os.path.join(VERI, "kosular", ad, "weights", "best.pt"), os.path.join(MODEL_KLASOR, ad + ".pt"))
    m = YOLO(os.path.join(MODEL_KLASOR, ad + ".pt")).val(data=os.path.join(VERI, "rdd.yaml"), device=0,
                                                         plots=False, verbose=False)
    print(f"{ad}: RDD valid mAP50 {m.box.map50:.3f} · mAP50-95 {m.box.map:.3f} · "
          + " · ".join(f"{SINIFLAR[i]} {v:.3f}" for i, v in enumerate(m.box.ap50)))


if __name__ == "__main__":
    {"veri": veri, "egit": egit}[sys.argv[1]]()
