# -*- coding: utf-8 -*-
#
# SAM 3 AYARI (2026-11-11, kullanıcı: "YOLO'dan vazgeçtim; SAM 3 + Qwen düzenine geç, Claude kontrol etsin")
# ------------------------------------------------------------------------------------------------------
# Hakem tur 3 + tur 4 kararları (kullanıcı + Claude uzlaşması, yolo_uzlasma._nihai) DOĞRU CEVAP sayılır.
# 1) topla : her soru görüntüsünde SAM 3 BİR KEZ, geniş istem listesiyle (nesne + karıştırıcı) çalışır;
#            ham tespitler _egitim/sam3_ayar/ham.json'a yazılır (C:\yv, GPU, ~10 dk)
# 2) olc   : farklı ayarlar (eşik, istem alt kümesi, karıştırıcı bastırma) ham tespitler üzerinde ölçülür
#            (GPU gerekmez, saniyeler)
# Kural (kullanıcı): billboard / raket pano / durak / trafik ışığı / kiralık kâğıdı tabela DEĞİL;
# kova yalnız BİÇİMİYLE.
#   C:\yv\Scripts\python.exe sam3_ayar.py topla
#   python sam3_ayar.py olc

import itertools
import json
import os
import sys
from collections import Counter

_KOKIN = os.path.dirname(os.path.abspath(__file__))
KLASOR = os.path.join(_KOKIN, "_egitim", "sam3_ayar")
HAM_YOL = os.path.join(KLASOR, "ham.json")
CANLI = r"C:\yolveri\canli\images"
MODEL_YOL = os.path.join(_KOKIN, "_modeller", "sam3", "sam3.pt")

NESNE = {   # istem -> sınıf
    "trash can": "kova", "dumpster": "kova", "wheelie bin": "kova", "garbage container": "kova",
    "litter bin attached to a pole": "kova", "metal litter bin mounted on a pole": "kova",
    "wooden slatted litter bin": "kova", "park litter bin on a stand": "kova", "recycling bin": "kova",
    "clothing donation bin": "kova",
    "store sign": "tabela", "shop sign": "tabela", "storefront sign": "tabela", "shop name board": "tabela",
}
KARISTIRICI = [   # bunlar daha iyi açıklıyorsa nesne sayılmaz
    "electrical cabinet", "utility box", "car", "bus", "truck", "traffic light", "traffic sign", "road sign",
    "bus stop shelter", "billboard", "advertising poster", "flag", "planter", "bush", "pole", "street lamp",
    "refrigerator", "ice cream freezer", "bench", "concrete block", "balcony", "window", "air conditioner",
    "mailbox", "paper notice", "graffiti",
]
ISTEMLER = list(NESNE) + KARISTIRICI


def _oku(yol):
    if os.path.exists(yol):
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    i = ix * iy
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i + 1e-9)


def sorular():
    """[(gorsel, soru_sinifi, kutu_px, dogru)] dogru: 'nesne' (o sınıftan nesne var) | 'yok'"""
    sys.path.insert(0, _KOKIN)
    from yolo_uzlasma import _nihai
    out = []
    for tur in (3, 4):
        k = os.path.join(_KOKIN, "_egitim", f"yolo_hakem_tur{tur}")
        secim, cevap, ai = (_oku(os.path.join(k, f)) for f in ("secim.json", "cevap.json", "ai_gorus.json"))
        for no, x in secim.items():
            kod, _ = _nihai(cevap.get(no), ai.get(no))
            if kod in ("degil", "kayik"):
                out.append((x["gorsel"], x["sinif"], x["kutu"], "yok", f"{tur}/{no}"))
            elif kod in ("kova", "tabela"):
                out.append((x["gorsel"], kod, x["kutu"], "nesne", f"{tur}/{no}"))
                if kod != x["sinif"]:                # tabela sorusunda kova çıktıysa: tabela açısından "yok"
                    out.append((x["gorsel"], x["sinif"], x["kutu"], "yok", f"{tur}/{no}"))
            # cam / emin_degil / çelişki: ölçüme girmez
    return out


def topla():
    import numpy as np
    from PIL import Image
    from ultralytics.models.sam import SAM3SemanticPredictor
    p = SAM3SemanticPredictor(overrides=dict(model=MODEL_YOL, task="segment", mode="predict",
                                             conf=0.2, half=True, save=False, verbose=False))
    ham = _oku(HAM_YOL)
    gorseller = sorted({s[0] for s in sorular()} - set(ham))
    print(len(gorseller), "görüntü", flush=True)
    os.makedirs(KLASOR, exist_ok=True)
    for n, g in enumerate(gorseller, 1):
        im = Image.open(os.path.join(CANLI, g)).convert("RGB")
        p.set_image(np.asarray(im)[:, :, ::-1].copy())
        r = p(text=ISTEMLER)[0]
        ham[g] = [] if r.boxes is None else [
            [r.names[int(c)], round(float(s), 3), [round(float(v), 1) for v in b]]
            for c, s, b in zip(r.boxes.cls.tolist(), r.boxes.conf.tolist(), r.boxes.xyxy.tolist())]
        if n % 25 == 0 or n == len(gorseller):
            with open(HAM_YOL, "w", encoding="utf-8") as f:
                json.dump(ham, f)
            print(f"  {n}/{len(gorseller)}", flush=True)


def degerlendir(ham, ss, esik, istemler, bastir_esik, bastir_iou):
    """Bir ayarın sınıf başına sonucu: {sinif: Counter(TP, FN, FP, TN)}"""
    sonuc = {"kova": Counter(), "tabela": Counter()}
    for g, sinif, kutu, dogru, _ in ss:
        tesp = ham.get(g, [])
        kar = [b for ad, puan, b in tesp if ad in KARISTIRICI and puan >= bastir_esik]
        bulundu = False
        for ad, puan, b in tesp:
            if ad not in istemler or NESNE.get(ad) != sinif or puan < esik[sinif]:
                continue
            if _iou(b, kutu) < 0.3:
                continue
            if bastir_iou and any(_iou(b, x) > bastir_iou for x in kar):
                continue
            bulundu = True
            break
        sonuc[sinif][("TP" if bulundu else "FN") if dogru == "nesne" else ("FP" if bulundu else "TN")] += 1
    return sonuc


def _puan(c):
    tpr = c["TP"] / max(1, c["TP"] + c["FN"])     # gerçek nesneyi bulma
    tnr = c["TN"] / max(1, c["TN"] + c["FP"])     # yanlış alarm vermeme
    return (tpr + tnr) / 2, tpr, tnr


def olc():
    ham, ss = _oku(HAM_YOL), sorular()
    ss = [s for s in ss if s[0] in ham]
    print(f"{len(ss)} ölçüm sorusu:", dict(Counter((s[1], s[3]) for s in ss)))
    eski = {"trash can", "dumpster", "wheelie bin", "litter bin attached to a pole",
            "metal litter bin mounted on a pole", "wooden slatted litter bin", "park litter bin on a stand",
            "recycling bin", "clothing donation bin", "store sign"}
    tabela_ist = {"store sign", "shop sign", "storefront sign", "shop name board"}
    kova_ist = {k for k, v in NESNE.items() if v == "kova"}
    # eski (canlı hat) ayarı: billboard tabela sayılıyordu -> burada karşılaştırma için eski = store sign
    taban = degerlendir(ham, ss, {"kova": 0.45, "tabela": 0.45}, eski, 0.5, 0.6)
    print("ESKİ AYAR:", {k: "denge %.2f bulma %.2f yanlış-alarm-yok %.2f" % _puan(v) for k, v in taban.items()})
    en_iyi = {}
    for sinif in ("kova", "tabela"):
        aday = []
        for e, be, bi, ist in itertools.product((0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7),
                                                (0.3, 0.4, 0.5), (0, 0.3, 0.5, 0.7),
                                                ("eski", "genis")):
            istem = (eski if ist == "eski" else kova_ist | tabela_ist)
            c = degerlendir(ham, ss, {"kova": e, "tabela": e}, istem, be, bi)[sinif]
            aday.append((_puan(c), e, be, bi, ist, dict(c)))
        aday.sort(key=lambda a: -a[0][0])
        en_iyi[sinif] = aday[0]
        print(f"\n{sinif} en iyi 5 (denge, bulma, yanlış-alarm-yok | eşik, karıştırıcı eşiği, bastırma IoU, istem):")
        for (d, t, n), e, be, bi, ist, c in aday[:5]:
            print(f"   {d:.2f} {t:.2f} {n:.2f} | {e} {be} {bi} {ist} {c}")
    with open(os.path.join(KLASOR, "en_iyi.json"), "w", encoding="utf-8") as f:
        json.dump({k: {"denge": v[0][0], "bulma": v[0][1], "alarm_yok": v[0][2], "esik": v[1],
                       "karistirici_esik": v[2], "bastirma_iou": v[3], "istem": v[4], "sayim": v[5]}
                   for k, v in en_iyi.items()}, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    topla() if sys.argv[1:2] == ["topla"] else olc()
