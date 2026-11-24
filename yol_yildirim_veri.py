# -*- coding: utf-8 -*-
# YILDIRIM YOL HASARI EĞİTİM / ÖLÇÜM VERİSİ (2026-11-19) — etiketleri Claude koyar.
# 1) kare  : yol_durumu örnek noktalarının ileri bakış kareleri (960x500) -> C:\yolveri\yildirim\images
#            Ölçüm (eval) kareleri = _sentetik/yol_kaynak/*.png (104, aynı örnek anahtarları) -> eğitime GİRMEZ.
# 2) oner  : aday kutular = TamAko (conf 0.10) + SAM 3 ("road crack", "pothole") -> oneri.json
# 3) sayfa : her aday kutu bağlamıyla kırpılır, numaralı sayfalar (48/sayfa) -> Claude bakar
#            Kararlar etiket.json: {kutu_id: kod}
#              C çukur · T timsah sırtı · B boyuna çatlak · E enine çatlak  (eğitimde pozitif)
#              küçük harf ek "h" = hafif / kılcal (ör. "Bh") -> eğitimde yine çatlak, raporda sayılmaz
#              R rögar / ızgara · Y yama · P parke-kilit taşı derzi · X hiçbiri (gölge, çizgi, leke) -> arka plan
# 4) yaz   : YOLO veri seti (train = Yıldırım kareleri, val = eval kareleri) + RDD çatlakları (sınıf 3 çıkarılmış)
#   C:\yv\Scripts\python.exe yol_yildirim_veri.py kare | oner | sayfa --ad=y1 [--n=..] | yaz
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

K = os.path.dirname(os.path.abspath(__file__))
KL = r"C:\yolveri\yildirim"
IMG = os.path.join(KL, "images")
EVAL = os.path.join(K, "_sentetik", "yol_kaynak")
ONERI = os.path.join(KL, "oneri.json")
ETIKET = os.path.join(KL, "etiket.json")
TAMAKO = os.path.join(K, "_modeller", "yol_aday", "tamako", "YOLO26s_RDD_Base.pt")
SAM3 = os.path.join(K, "_modeller", "sam3", "sam3.pt")
KOD_SINIF = {"B": 0, "E": 1, "T": 2, "C": 3}           # RDD / TamAko sınıf sırası


def _oku(y, v=None):
    return json.load(open(y, encoding="utf-8")) if os.path.exists(y) else v


def _yaz(y, d):
    json.dump(d, open(y, "w", encoding="utf-8"), ensure_ascii=False, indent=0)


def _kareler():
    """{ad: (yol, bolum)} — eval önce (aynı ad train'de varsa eval kazanır)."""
    out = {}
    for f in sorted(os.listdir(IMG)) if os.path.isdir(IMG) else []:
        out[f[:-4]] = (os.path.join(IMG, f), "train")
    for f in sorted(os.listdir(EVAL)):
        out[f[:-4]] = (os.path.join(EVAL, f), "eval")
    return out


def kare():
    sys.path.insert(0, K)
    import yol_durumu as yd
    from comfy_yol_test import ham_kare
    os.makedirs(IMG, exist_ok=True)
    ev = {f[:-4] for f in os.listdir(EVAL)}
    ornekler, _ = yd.ornekler_uret()
    is_ = [o for o in ornekler if o["anahtar"].replace(":", "_") not in ev
           and not os.path.exists(os.path.join(IMG, o["anahtar"].replace(":", "_") + ".jpg"))]
    print(len(ornekler), "örnek,", len(is_), "kare indirilecek (eval hariç)", flush=True)

    def tek(o):
        try:
            ham_kare(o).save(os.path.join(IMG, o["anahtar"].replace(":", "_") + ".jpg"), quality=92)
            return 1
        except Exception:
            return 0
    with ThreadPoolExecutor(4) as h:
        n = sum(h.map(tek, is_))
    print(n, "kare ->", IMG)


def geri():
    """2026-11-19 tur 2: aynı 360° fotoğrafların ARKAYA bakan karesi (yolun başka bölümü) -> <anahtar>_g.jpg.
    Ölçüm noktalarının arka karesi de alınmaz (aynı sokak; ölçüm temiz kalsın)."""
    sys.path.insert(0, K)
    import io
    import requests
    from PIL import Image
    import yol_durumu as yd
    from pano_bakis import bakis
    ev = {f[:-4] for f in os.listdir(EVAL)}
    ornekler, _ = yd.ornekler_uret()
    is_ = [o for o in ornekler if o["anahtar"].replace(":", "_") not in ev
           and not os.path.exists(os.path.join(IMG, o["anahtar"].replace(":", "_") + "_g.jpg"))]
    print(len(is_), "arka kare indirilecek", flush=True)

    def tek(o):
        try:
            f = yd._graph(o["foto_id"], fields="computed_compass_angle,thumb_original_url")
            pusula, yon = f["computed_compass_angle"], o["yol_yonu"]
            if abs((yon - pusula + 180) % 360 - 180) > 90:
                yon = (yon + 180) % 360
            yon = (yon + 180) % 360                                    # arkaya bak
            pano = Image.open(io.BytesIO(requests.get(f["thumb_original_url"], timeout=120).content))
            kare = bakis(pano, pusula, yon, pitch=-8, fov=80, genislik=yd.KARE_G, yukseklik=yd.KARE_Y)
            kare.crop((0, 0, yd.KARE_G, yd.KESIM_Y)).save(
                os.path.join(IMG, o["anahtar"].replace(":", "_") + "_g.jpg"), quality=92)
            return 1
        except Exception:
            return 0
    with ThreadPoolExecutor(4) as h:
        n = sum(h.map(tek, is_))
    print(n, "arka kare ->", IMG)


def _iou(a, b):
    x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    i = max(0, x1 - x0) * max(0, y1 - y0)
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i + 1e-6)


def oner():
    from ultralytics import YOLO
    from ultralytics.models.sam import SAM3SemanticPredictor
    kr = _kareler()
    # Etiketler kutu SIRASINA bağlı (kare#j) -> var olan karelerin önerileri ASLA yeniden üretilmez.
    out = _oku(ONERI, {})
    yeni = {k: v for k, v in kr.items() if k not in out}
    # tur 2'den itibaren aday üreten dedektör = Yıldırım ince ayarlı model (TamAko'dan iyi)
    mp = os.path.join(K, "_modeller", "yol_yolo", "tamako_yildirim.pt")
    mad = "yildirim" if os.path.exists(mp) else "tamako"
    m = YOLO(mp if mad == "yildirim" else TAMAKO)
    sam = SAM3SemanticPredictor(overrides=dict(model=SAM3, task="segment", mode="predict", conf=0.3,
                                               half=True, save=False, verbose=False))
    print(len(yeni), "yeni kare (var olan", len(out), "korunur), dedektör:", mad, flush=True)
    for i, (ad, (yol, bolum)) in enumerate(yeni.items()):
        kutu = []
        r = m.predict(yol, conf=0.10, device=0, verbose=False)[0]
        for c, s, b in zip(r.boxes.cls, r.boxes.conf, r.boxes.xyxy):
            kutu.append({"k": [round(float(v)) for v in b], "kaynak": mad, "sinif": int(c), "p": round(float(s), 2)})
        sam.set_image(yol)
        for metin in ("road crack", "pothole"):
            s = sam(text=[metin])[0]
            if s.boxes is None:
                continue
            for b, p in zip(s.boxes.xyxy, s.boxes.conf):
                b = [round(float(v)) for v in b]
                if (b[2] - b[0]) * (b[3] - b[1]) > 0.35 * 960 * 500 or (b[1] + b[3]) / 2 < 0.45 * 500:
                    continue                                   # dev kutu / ufuk üstü
                if any(_iou(b, x["k"]) > 0.5 for x in kutu):
                    continue
                kutu.append({"k": b, "kaynak": "sam3_" + metin.split()[-1], "p": round(float(p), 2)})
        out[ad] = {"bolum": bolum, "kutular": kutu}
        if i % 100 == 0:
            print(i, "/", len(yeni), flush=True)
    _yaz(ONERI, out)
    n = sum(len(v["kutular"]) for v in out.values())
    print(len(out), "kare,", n, "aday kutu,", sum(1 for v in out.values() if not v["kutular"]), "boş kare")


def sayfa():
    a = dict(x.split("=", 1) for x in sys.argv[2:] if "=" in x)
    ad, n, bolum = a.get("--ad", "y1"), int(a.get("--n", 100000)), a.get("--bolum")
    on, et, kr = _oku(ONERI), _oku(ETIKET, {}), _kareler()
    kaynak = a.get("--kaynak")                            # ör. tamako,sam3_crack  |  sam3_pothole
    liste = [(k, j) for k, v in sorted(on.items()) if not bolum or v["bolum"] == bolum
             for j in range(len(v["kutular"])) if f"{k}#{j}" not in et
             and (not kaynak or v["kutular"][j]["kaynak"] in kaynak.split(","))][:n]
    sl = os.path.join(KL, "sayfa", ad)
    os.makedirs(sl, exist_ok=True)
    # varsayılan 24/sayfa (kılcal / belirgin ayrımı için büyük karo); --sik -> 48/sayfa (rögar ayıklama)
    T, S, C = (200, 6, 8) if "--sik" in sys.argv else (240, 4, 6)
    sira = []
    for p in range(0, len(liste), S * C):
        tuval = np.full((S * (T + 22), C * T, 3), 30, np.uint8)
        for j, (k, b) in enumerate(liste[p:p + S * C]):
            im = cv2.imread(kr[k][0])
            x0, y0, x1, y1 = on[k]["kutular"][b]["k"]
            pay = 0.5 * max(x1 - x0, y1 - y0) + 30
            q = [int(max(0, x0 - pay)), int(max(0, y0 - pay)), int(min(im.shape[1], x1 + pay)),
                 int(min(im.shape[0], y1 + pay))]
            kk = im[q[1]:q[3], q[0]:q[2]].copy()
            cv2.rectangle(kk, (x0 - q[0], y0 - q[1]), (x1 - q[0], y1 - q[1]), (0, 220, 255), 2)
            o = T / max(kk.shape[:2])
            kk = cv2.resize(kk, (round(kk.shape[1] * o), round(kk.shape[0] * o)))
            r, c = divmod(j, C)
            y, x = r * (T + 22) + 22, c * T
            tuval[y:y + kk.shape[0], x:x + kk.shape[1]] = kk
            cv2.putText(tuval, str(p + j), (x + 4, y - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
            sira.append(f"{k}#{b}")
        cv2.imwrite(os.path.join(sl, f"s{p // (S * C):03d}.jpg"), tuval, [cv2.IMWRITE_JPEG_QUALITY, 88])
    _yaz(os.path.join(sl, "sira.json"), sira)
    print(len(sira), "kutu,", (len(sira) + S * C - 1) // (S * C), "sayfa ->", sl)


def yaz():
    """YOLO düzeni: C:\\yolveri\\yildirim\\ds\\{train,eval}\\{images,labels}; RDD çatlakları train'e eklenir."""
    import shutil
    on, et, kr = _oku(ONERI), _oku(ETIKET, {}), _kareler()
    ds = os.path.join(KL, "ds")
    shutil.rmtree(ds, ignore_errors=True)
    say = {"train": [0, 0], "eval": [0, 0]}
    for k, v in on.items():
        b = "train" if v["bolum"] == "train" else "eval"
        satir = []
        h, w = cv2.imread(kr[k][0]).shape[:2]
        for j, x in enumerate(v["kutular"]):
            kod = et.get(f"{k}#{j}")
            if not kod or kod[0] not in KOD_SINIF:
                continue
            x0, y0, x1, y1 = x["k"]
            satir.append(f"{KOD_SINIF[kod[0]]} {(x0 + x1) / 2 / w:.5f} {(y0 + y1) / 2 / h:.5f} "
                         f"{(x1 - x0) / w:.5f} {(y1 - y0) / h:.5f}")
        for alt in ("images", "labels"):
            os.makedirs(os.path.join(ds, b, alt), exist_ok=True)
        uz = os.path.splitext(kr[k][0])[1]
        shutil.copy2(kr[k][0], os.path.join(ds, b, "images", k + uz))
        open(os.path.join(ds, b, "labels", k + ".txt"), "w").write("\n".join(satir) + ("\n" if satir else ""))
        say[b][0] += 1
        say[b][1] += len(satir)
    print("kare / pozitif kutu:", say)


if __name__ == "__main__":
    {"kare": kare, "geri": geri, "oner": oner, "sayfa": sayfa, "yaz": yaz}[sys.argv[1]]()
