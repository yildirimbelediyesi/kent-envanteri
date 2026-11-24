# -*- coding: utf-8 -*-
#
# Kendi modelimiz: "Bu gerçekten çöp kovası mı?" sınıflandırıcısı (YOLO-cls)
# --------------------------------------------------------------------------
# Mapillary'nin "trash-can" tespitlerinin ~%20'si dondurma dolabı, kulübe,
# elektrik kutusu vb. Bunu şimdilik kova_turu.py her kare için Yıldırım AI'ya
# soruyor. Bu betik, Yıldırım AI'nın verdiği etiketlerle (kova_turu.json)
# yerel bir sınıflandırıcı eğitir: GPU'da, ağsız, istek başına maliyetsiz.
#
#   cop_kovasi : durum == "tamam"      (tür ne olursa olsun)
#   cop_degil  : durum == "cop_degil"
#   ("gorunmuyor" / "foto_yok" eğitime girmez.)
#
# Tür (kağıt / cam / giyim) ayrımı EĞİTİLMEZ: cam ve giyimde 5'er örnek var.
# GoPro çekimleriyle örnek arttıkça TUR_SINIFLARI açılabilir.
#
# Etiketler Yıldırım AI'dan geldiği için ölçülen doğruluk "Yıldırım AI ile
# uyum"dur, saha doğruluğu değil.
#
# Girdi : _mly_onbellek/kova_turu.json, _kova_kareler/*.jpg
# Çıktı : _egitim/kova_cls/{train,val}/<sınıf>/*.jpg   (veri seti; yeniden kurulur)
#         _modeller/kova_cls/best.pt                   (eğitilen model)
#         _modeller/kova_cls/rapor.json                (doğrulama sonucu)
#
# Kullanım (YOLO yalnız C:\yv venv'inde):
#   C:\yv\Scripts\python.exe kova_egitim.py               (veri seti + eğitim + rapor)
#   C:\yv\Scripts\python.exe kova_egitim.py --epochs=5    (hızlı deneme)
#   C:\yv\Scripts\python.exe kova_egitim.py --sadece-rapor

import json
import os
import random
import shutil
import sys
from collections import Counter

_KOKIN = os.path.dirname(os.path.abspath(__file__))
SONUC_YOL = os.path.join(_KOKIN, "_mly_onbellek", "kova_turu.json")
VERI_KLASOR = os.path.join(_KOKIN, "_egitim", "kova_cls")
CALISMA_KLASOR = os.path.join(_KOKIN, "_egitim", "kosular")
MODEL_KLASOR = os.path.join(_KOKIN, "_modeller", "kova_cls")

TEMEL_MODEL = "yolo11s-cls.pt"   # ImageNet ön eğitimli, ~11 MB (ilk çalıştırmada iner)
IMGSZ = 224
VAL_ORAN = 0.2
TOHUM = 42                       # aynı bölünme her çalıştırmada
DURUM_SINIF = {"tamam": "cop_kovasi", "cop_degil": "cop_degil"}


def veri_seti_kur():
    """kova_turu.json -> sınıf başına tabakalı %80/%20 train/val klasörleri."""
    with open(SONUC_YOL, encoding="utf-8") as f:
        sonuc = json.load(f)
    gruplar = {}
    for kova_id, v in sonuc.items():
        sinif = DURUM_SINIF.get(v.get("durum"))
        kare = v.get("kare") and os.path.join(_KOKIN, v["kare"].replace("\\", os.sep))
        if sinif and kare and os.path.exists(kare):
            gruplar.setdefault(sinif, []).append((kova_id, kare))

    if os.path.isdir(VERI_KLASOR):
        shutil.rmtree(VERI_KLASOR)
    rnd = random.Random(TOHUM)
    sayim = Counter()
    for sinif, ogeler in gruplar.items():
        ogeler.sort()
        rnd.shuffle(ogeler)
        n_val = max(1, round(len(ogeler) * VAL_ORAN))
        for i, (kova_id, kare) in enumerate(ogeler):
            bolum = "val" if i < n_val else "train"
            hedef = os.path.join(VERI_KLASOR, bolum, sinif)
            os.makedirs(hedef, exist_ok=True)
            shutil.copy2(kare, os.path.join(hedef, kova_id + ".jpg"))
            sayim[(bolum, sinif)] += 1
    print("veri seti:", dict(sorted(sayim.items())))
    return sayim


def egit(epochs):
    from ultralytics import YOLO
    model = YOLO(TEMEL_MODEL)
    # workers=0: Windows'ta DataLoader alt süreçleri sorun çıkarıyor, veri küçük.
    model.train(data=VERI_KLASOR, epochs=epochs, imgsz=IMGSZ, batch=32,
                patience=15, seed=TOHUM, workers=0, device=0,
                project=CALISMA_KLASOR, name="kova_cls", exist_ok=True,
                fliplr=0.5, verbose=False, plots=False)
    en_iyi = os.path.join(CALISMA_KLASOR, "kova_cls", "weights", "best.pt")
    os.makedirs(MODEL_KLASOR, exist_ok=True)
    shutil.copy2(en_iyi, os.path.join(MODEL_KLASOR, "best.pt"))


def rapor():
    """Ayrılmış val kümesinde Yıldırım AI etiketleriyle uyum + karışıklık matrisi."""
    from ultralytics import YOLO
    model = YOLO(os.path.join(MODEL_KLASOR, "best.pt"))
    karisiklik = Counter()
    hatalar = []
    val = os.path.join(VERI_KLASOR, "val")
    for gercek in sorted(os.listdir(val)):
        dosyalar = [os.path.join(val, gercek, d) for d in sorted(os.listdir(os.path.join(val, gercek)))]
        for d, r in zip(dosyalar, model.predict(dosyalar, imgsz=IMGSZ, verbose=False, device=0)):
            tahmin = r.names[r.probs.top1]
            karisiklik[(gercek, tahmin)] += 1
            if tahmin != gercek:
                hatalar.append({"kova_id": os.path.basename(d)[:-4], "etiket": gercek,
                                "tahmin": tahmin, "guven": round(float(r.probs.top1conf), 2)})
    toplam = sum(karisiklik.values())
    dogru = sum(n for (g, t), n in karisiklik.items() if g == t)
    sonuc = {
        "val_ornek": toplam,
        "uyum_yuzde": round(100 * dogru / toplam, 1),
        "karisiklik": {f"{g}->{t}": n for (g, t), n in sorted(karisiklik.items())},
        "uyusmayanlar": hatalar,
    }
    with open(os.path.join(MODEL_KLASOR, "rapor.json"), "w", encoding="utf-8") as f:
        json.dump(sonuc, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in sonuc.items() if k != "uyusmayanlar"}, ensure_ascii=False))
    print("uyuşmayan:", len(hatalar))


if __name__ == "__main__":
    epochs = 40
    for a in sys.argv[1:]:
        if a.startswith("--epochs="):
            epochs = int(a.split("=", 1)[1])
    if "--sadece-rapor" not in sys.argv:
        veri_seti_kur()
        egit(epochs)
    rapor()
