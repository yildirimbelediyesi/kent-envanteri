# -*- coding: utf-8 -*-
#
# Kova doğrulama 1. adım — SAM 3 ile kovayı bul, sıkı kırp (C:\yv venv, GPU)
# --------------------------------------------------------------------------
# kova_turu.py'nin her kova için çıkardığı Mapillary kırpıntısında (_kova_kareler)
# SAM 3'e kova biçimlerini ve "kova sanılan" nesneleri sorar.
#
# Sayım kuralı A (kullanıcı, 2026-11-02): "Bu noktada kova var mı?" — Mapillary
# noktası birkaç metre kayabildiği için karenin ortasına DEĞEN ya da ortanın hemen
# yanındaki kova da sayılır. Bu yüzden ortadaki en güçlü KOVA adayı seçilir
# (ortadaki nesne pano olsa bile bitişiğindeki kova). Aday yoksa kırpıntı yazılmaz;
# 2. adım (kova_dogrula.py) o zaman özgün kareyi Yıldırım AI'ya sorar.
#
# Girdi : _mly_onbellek/kova_turu.json (kare yolları), _modeller/sam3/sam3.pt
# Çıktı : _mly_onbellek/kova_sam3.json, _kova_kareler_sam3/<kova_id>.jpg
#
# Kullanım: C:\yv\Scripts\python.exe kova_sam3.py            (önbellekte olmayanlar)
#           C:\yv\Scripts\python.exe kova_sam3.py --yenile   (hepsi baştan)
#           C:\yv\Scripts\python.exe kova_sam3.py --coklu    (kova_coklu.py ek görüşleri
#                                       -> _mly_onbellek/kova_sam3_coklu.json)

import json
import os
import sys
import time
from collections import Counter

import torch
from PIL import Image
from ultralytics.models.sam import SAM3SemanticPredictor

_KOKIN = os.path.dirname(os.path.abspath(__file__))
KOVA_TURU_YOL = os.path.join(_KOKIN, "_mly_onbellek", "kova_turu.json")
SONUC_YOL = os.path.join(_KOKIN, "_mly_onbellek", "kova_sam3.json")
KIRP_KLASOR = os.path.join(_KOKIN, "_kova_kareler_sam3")
COKLU_YOL = os.path.join(_KOKIN, "_mly_onbellek", "kova_coklu.json")
COKLU_SONUC_YOL = os.path.join(_KOKIN, "_mly_onbellek", "kova_sam3_coklu.json")
MODEL_YOL = os.path.join(_KOKIN, "_modeller", "sam3", "sam3.pt")

# Kova biçimleri (kullanıcının örnekleri + Yıldırım AI tanımları). SAM 3 biçimi
# güvenilir ADLANDIRMAZ (testte gerçek konteynerlere "yeraltı" dedi); biçimi
# Yıldırım AI verir. Bu istemler yalnız kovayı BULMAK için.
POZITIF = ["trash can", "dumpster", "metal waste container with wheels", "wheelie bin",
           "litter bin attached to a pole", "wooden slatted litter bin", "recycling bin",
           "bell-shaped glass recycling container", "clothing donation bin",
           "underground waste container"]
NEGATIF = ["electrical cabinet", "ice cream freezer", "refrigerator", "kiosk", "bus shelter",
           "car", "crate", "bollard"]
ESIK = 0.3
ORTA_PAY = 0.25           # kural A: ortanın çevresinde kare boyunun %25'i
KIRPINTI_MIN_PX = 512     # kova_turu.py ile aynı
KAYIT_ARALIGI = 25


def _ortaya_degiyor(kutu, W, H):
    x0, y0, x1, y1 = kutu
    cx, cy, px, py = W / 2, H / 2, W * ORTA_PAY, H * ORTA_PAY
    return x0 <= cx + px and x1 >= cx - px and y0 <= cy + py and y1 >= cy - py


def _siki_kirp(img, kutu, yol):
    x0, y0, x1, y1 = kutu
    pay = 0.3 * max(x1 - x0, y1 - y0) + 10
    kirp = img.crop((max(0, x0 - pay), max(0, y0 - pay),
                     min(img.width, x1 + pay), min(img.height, y1 + pay)))
    if max(kirp.size) < KIRPINTI_MIN_PX:
        o = KIRPINTI_MIN_PX / max(kirp.size)
        kirp = kirp.resize((round(kirp.width * o), round(kirp.height * o)), Image.LANCZOS)
    kirp.save(yol, quality=90)


def _yaz(sonuc):
    gecici = SONUC_YOL + ".tmp"
    with open(gecici, "w", encoding="utf-8") as f:
        json.dump(sonuc, f, ensure_ascii=False, indent=1)
    os.replace(gecici, SONUC_YOL)


def _kareler():
    """anahtar -> kare yolu. --coklu: kova_coklu.py'nin ek görüşleri (<kova_id>_<foto_id>)."""
    if "--coklu" in sys.argv:
        with open(COKLU_YOL, encoding="utf-8") as f:
            coklu = json.load(f)
        return {f"{k}_{g['foto_id']}": g["kare"] for k, v in coklu.items() for g in v["gorusler"]}
    with open(KOVA_TURU_YOL, encoding="utf-8") as f:
        return {k: v["kare"] for k, v in json.load(f).items() if v.get("kare")}


def main():
    global SONUC_YOL
    if "--coklu" in sys.argv:
        SONUC_YOL = COKLU_SONUC_YOL
    sonuc = {}
    if os.path.exists(SONUC_YOL) and "--yenile" not in sys.argv:
        with open(SONUC_YOL, encoding="utf-8") as f:
            sonuc = json.load(f)
    isler = [(k, os.path.join(_KOKIN, kare.replace("\\", os.sep)))
             for k, kare in _kareler().items()
             if k not in sonuc and os.path.exists(os.path.join(_KOKIN, kare.replace("\\", os.sep)))]
    print(f"SAM 3: {len(isler)} kare ({len(sonuc)} önbellekte)")
    if not isler:
        return
    os.makedirs(KIRP_KLASOR, exist_ok=True)
    tahminci = SAM3SemanticPredictor(overrides=dict(
        model=MODEL_YOL, task="segment", mode="predict", conf=0.15,
        half=True, save=False, verbose=False))
    istemler = POZITIF + NEGATIF

    t_bas = time.time()
    for n, (kova_id, kare) in enumerate(isler, 1):
        tahminci.set_image(kare)
        r = tahminci(text=istemler)[0]
        H, W = r.orig_shape
        puan, aday = {}, None              # aday: (puan, kutu, istem) ortadaki en güçlü KOVA
        if r.boxes is not None:
            for c, p, k in zip(r.boxes.cls.tolist(), r.boxes.conf.tolist(), r.boxes.xyxy.tolist()):
                if not _ortaya_degiyor(k, W, H):
                    continue
                istem = r.names[int(c)]
                puan[istem] = max(puan.get(istem, 0), p)
                if istem in POZITIF and p >= ESIK and (aday is None or p > aday[0]):
                    aday = (p, k, istem)
        kirp = None
        if aday:
            kirp = os.path.join(KIRP_KLASOR, kova_id + ".jpg")
            _siki_kirp(Image.open(kare).convert("RGB"), aday[1], kirp)
        sonuc[kova_id] = {
            "kova_buldu": bool(aday),
            "poz": round(max([puan.get(i, 0) for i in POZITIF]), 3),
            "neg": round(max([puan.get(i, 0) for i in NEGATIF]), 3),
            "istem": aday[2] if aday else None,
            "kutu": [round(v) for v in aday[1]] if aday else None,
            "kirp": os.path.relpath(kirp, _KOKIN) if kirp else None,
        }
        if n % KAYIT_ARALIGI == 0 or n == len(isler):
            _yaz(sonuc)
            print(f"  {n}/{len(isler)}  ({(time.time() - t_bas) / n:.2f} sn/kare)")

    print(f"en çok GPU {torch.cuda.max_memory_allocated() / 2**30:.2f} GB")
    print("SAM 3 kova buldu:", dict(Counter(v["kova_buldu"] for v in sonuc.values())))


if __name__ == "__main__":
    main()
