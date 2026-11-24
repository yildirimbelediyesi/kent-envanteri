# -*- coding: utf-8 -*-
# RDD2022 "pothole" (sınıf 3) TEMİZLİĞİ (2026-11-19)
# dronefreak/RDD2022 YOLO dışa aktarımında sınıf 3 = çukur + rögar + yaya geçidi + yol oku/yazısı
# (RDD D40 + D43/D44/D50 birleştirilmiş). Bu karışık etiketle eğitim modele "rögar = çukur" öğretir.
# Yöntem: Claude tohum etiketler (numaralı sayfalar) -> DINOv2 + lojistik regresyon -> belirsizleri
# Claude tekrar bakar -> yalnız GERÇEK çukur sınıf 3 kalır, diğerleri etiketten çıkar (arka plan).
#   C:\yv\Scripts\python.exe rdd_cukur_temizle.py kirp                  sınıf-3 kutularını kırp
#   C:\yv\Scripts\python.exe rdd_cukur_temizle.py sayfa --ad=tohum1 --n=480 [--tohum=1] [--liste=belirsiz]
#   (Claude sayfalara bakar, kararları C:\yolveri\cukur\etiket.json'a yazar: {kirp_id: sinif})
#   C:\yv\Scripts\python.exe rdd_cukur_temizle.py ozellik               DINOv2 gömmeleri
#   C:\yv\Scripts\python.exe rdd_cukur_temizle.py egit                  sınıflandırıcı + tüm kutulara puan
#   C:\yv\Scripts\python.exe rdd_cukur_temizle.py yaz                   etiketleri yeniden yaz (yedekli)
# Sınıflar: cukur | rogar | gecit (yaya geçidi / şerit / ok / yazı / boya) | diger (yama, gölge, leke...) | belirsiz
import json
import os
import random
import sys

import cv2
import numpy as np

VERI = r"C:\yolveri"
KL = os.path.join(VERI, "cukur")
KIRP = os.path.join(KL, "kirp")
META = os.path.join(KL, "meta.json")
ETIKET = os.path.join(KL, "etiket.json")
OZ = os.path.join(KL, "ozellik.npz")
PUAN = os.path.join(KL, "puan.json")
SINIF = ["cukur", "rogar", "gecit", "diger"]


def _oku(y, v=None):
    return json.load(open(y, encoding="utf-8")) if os.path.exists(y) else v


def _yaz(y, d):
    json.dump(d, open(y, "w", encoding="utf-8"), ensure_ascii=False, indent=0)


def _etiket_yolu(img):
    return img.replace(os.sep + "images" + os.sep, os.sep + "labels" + os.sep)[:-4] + ".txt"


def kirp():
    os.makedirs(KIRP, exist_ok=True)
    goruntu = []
    for ad in ("rdd_train.txt", "rdd_val.txt"):
        goruntu += open(os.path.join(VERI, ad), encoding="utf-8").read().split("\n")
    goruntu = sorted(set(g for g in goruntu if g))
    meta = {}
    for g in goruntu:
        satir = [s.split() for s in open(_etiket_yolu(g)).read().split("\n") if s.strip()]
        idx = [i for i, s in enumerate(satir) if s[0] == "3"]
        if not idx:
            continue
        im = cv2.imread(g)
        h, w = im.shape[:2]
        for i in idx:
            cx, cy, bw, bh = map(float, satir[i][1:5])
            x0, y0, x1, y1 = (cx - bw / 2) * w, (cy - bh / 2) * h, (cx + bw / 2) * w, (cy + bh / 2) * h
            pay = 0.35 * max(x1 - x0, y1 - y0) + 12                  # çevre: rögar halkası / çizgi görünsün
            a = [int(max(0, x0 - pay)), int(max(0, y0 - pay)), int(min(w, x1 + pay)), int(min(h, y1 + pay))]
            k = im[a[1]:a[3], a[0]:a[2]].copy()
            # asıl kutuyu ince sarı çizgiyle göster
            cv2.rectangle(k, (int(x0 - a[0]), int(y0 - a[1])), (int(x1 - a[0]), int(y1 - a[1])), (0, 220, 255), 1)
            o = 224 / max(k.shape[:2])
            k = cv2.resize(k, (max(1, round(k.shape[1] * o)), max(1, round(k.shape[0] * o))))
            kid = os.path.basename(g)[:-4] + f"__{i}"
            cv2.imwrite(os.path.join(KIRP, kid + ".jpg"), k, [cv2.IMWRITE_JPEG_QUALITY, 88])
            meta[kid] = {"img": g, "satir": i, "bolum": "val" if os.sep + "valid" + os.sep in g else "train",
                         "kutu_px": [round(x1 - x0), round(y1 - y0)]}
    _yaz(META, meta)
    print(len(meta), "sınıf-3 kutusu kırpıldı ->", KIRP)


def sayfa():
    a = dict(x.split("=", 1) for x in sys.argv[2:] if "=" in x)
    ad, n = a.get("--ad", "tohum1"), int(a.get("--n", 480))
    meta, et = _oku(META), _oku(ETIKET, {})
    if a.get("--liste"):                           # puan.json'daki belirsizler / rastgele denetim
        aday = _oku(PUAN)[a["--liste"]]
    else:
        aday = sorted(meta)
        random.Random(int(a.get("--tohum", 1))).shuffle(aday)
    aday = [k for k in aday if k not in et][:n]
    sl = os.path.join(KL, "sayfa", ad)
    os.makedirs(sl, exist_ok=True)
    T, S, C = 200, 6, 8                            # karo, satır, sütun -> 48/sayfa
    for p in range(0, len(aday), S * C):
        tuval = np.full((S * (T + 22), C * T, 3), 30, np.uint8)
        for j, kid in enumerate(aday[p:p + S * C]):
            k = cv2.imread(os.path.join(KIRP, kid + ".jpg"))
            o = T / max(k.shape[:2])
            k = cv2.resize(k, (round(k.shape[1] * o), round(k.shape[0] * o)))
            r, c = divmod(j, C)
            y, x = r * (T + 22) + 22, c * T
            tuval[y:y + k.shape[0], x:x + k.shape[1]] = k
            cv2.putText(tuval, str(p + j), (x + 4, y - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
        cv2.imwrite(os.path.join(sl, f"s{p // (S * C):02d}.jpg"), tuval, [cv2.IMWRITE_JPEG_QUALITY, 85])
    _yaz(os.path.join(sl, "sira.json"), aday)
    print(len(aday), "kutu,", (len(aday) + S * C - 1) // (S * C), "sayfa ->", sl)


def ozellik():
    import torch
    from PIL import Image
    from transformers import AutoImageProcessor, AutoModel
    meta = _oku(META)
    ids = sorted(meta)
    proc = AutoImageProcessor.from_pretrained("facebook/dinov2-base")
    model = AutoModel.from_pretrained("facebook/dinov2-base").to("cuda").eval().half()
    X = []
    with torch.no_grad():
        for i in range(0, len(ids), 64):
            ims = [Image.open(os.path.join(KIRP, k + ".jpg")).convert("RGB") for k in ids[i:i + 64]]
            o = model(pixel_values=proc(images=ims, return_tensors="pt")["pixel_values"].to("cuda").half())
            X.append(torch.cat([o.last_hidden_state[:, 0], o.last_hidden_state[:, 1:].mean(1)], 1).float().cpu().numpy())
    np.savez(OZ, id=np.array(ids), X=np.concatenate(X))
    print(len(ids), "gömme ->", OZ)


def egit():
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import cross_val_predict
    z = np.load(OZ)
    ids, X = list(z["id"]), z["X"]
    X = X / np.linalg.norm(X, axis=1, keepdims=True)
    et = {k: v for k, v in _oku(ETIKET, {}).items() if v in SINIF}
    ix = {k: i for i, k in enumerate(ids)}
    L = [k for k in et if k in ix]
    y = np.array([SINIF.index(et[k]) for k in L])
    clf = LogisticRegression(max_iter=3000, C=2.0, class_weight="balanced")
    cv = cross_val_predict(clf, X[[ix[k] for k in L]], y, cv=5, method="predict_proba")
    # çukur / değil ikili doğruluk (asıl karar)
    for e in (0.5, 0.7, 0.85):
        tah = cv[:, 0] >= e
        gercek = y == 0
        tp, fp, fn = (tah & gercek).sum(), (tah & ~gercek).sum(), (~tah & gercek).sum()
        print(f"eşik {e}: çukur kesinlik {tp / max(1, tp + fp):.2f} duyarlılık {tp / max(1, tp + fn):.2f} "
              f"(etiket {len(L)}, çukur {gercek.sum()})")
    clf.fit(X[[ix[k] for k in L]], y)
    P = clf.predict_proba(X)
    pc = {k: round(float(P[i, 0]), 3) for i, k in enumerate(ids)}
    belirsiz = sorted([k for k in ids if k not in et and 0.2 <= pc[k] <= 0.8], key=lambda k: abs(pc[k] - 0.5))
    rast = [k for k in ids if k not in et]
    random.Random(5).shuffle(rast)
    _yaz(PUAN, {"cukur_p": pc, "belirsiz": belirsiz, "denetim_cukur": [k for k in rast if pc[k] > 0.8][:96],
                "denetim_degil": [k for k in rast if pc[k] < 0.2][:96]})
    print("tümü:", len(ids), "· çukur>0.8:", sum(v > 0.8 for v in pc.values()), "· <0.2:",
          sum(v < 0.2 for v in pc.values()), "· belirsiz:", len(belirsiz))


def yaz():
    """Gerçek çukur (Claude etiketi ya da model p>=ESIK) sınıf 3 kalır; diğerleri satırdan silinir.
    Orijinaller labels_orijinal/ altına bir kez yedeklenir."""
    import shutil
    esik = float(next((x.split("=")[1] for x in sys.argv if x.startswith("--esik=")), 0.5))
    meta, et, pc = _oku(META), _oku(ETIKET, {}), _oku(PUAN)["cukur_p"]
    sil = {}
    for kid, m in meta.items():
        karar = et.get(kid)
        cukur = karar == "cukur" if karar in SINIF else pc[kid] >= esik
        if not cukur:
            sil.setdefault(_etiket_yolu(m["img"]), set()).add(m["satir"])
    dosya = sorted({_etiket_yolu(m["img"]) for m in meta.values()})
    for f in dosya:
        yedek = f.replace(os.sep + "labels" + os.sep, os.sep + "labels_orijinal" + os.sep)
        if not os.path.exists(yedek):
            os.makedirs(os.path.dirname(yedek), exist_ok=True)
            shutil.copy2(f, yedek)
        satir = [s for s in open(yedek).read().split("\n") if s.strip()]
        yeni = [s for i, s in enumerate(satir) if i not in sil.get(f, set())]
        open(f, "w").write("\n".join(yeni) + ("\n" if yeni else ""))
    for c in __import__("glob").glob(r"C:\rdd2022\data\labels\*.cache"):
        os.remove(c)
    print(f"{sum(len(v) for v in sil.values())} / {len(meta)} sınıf-3 kutusu çıkarıldı (eşik {esik}),",
          len(dosya), "etiket dosyası güncellendi")


if __name__ == "__main__":
    {"kirp": kirp, "sayfa": sayfa, "ozellik": ozellik, "egit": egit, "yaz": yaz}[sys.argv[1]]()
