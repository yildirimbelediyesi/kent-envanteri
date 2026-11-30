# -*- coding: utf-8 -*-
import os as _os, sys as _sys  # arac/ altına taşındı (2026-11-30): proje kökü yola eklenir, yollar kökten
_ARAC_KOK = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _ARAC_KOK)
#
# YOLO kova etiketlerini Yıldırım AI ile temizle (ilçe taraması verisi, C:\yolveri\canli)
# -------------------------------------------------------------------------------------
# canli_ilce.yolo_kaydet() kutuları SAM 3 + takipten geldi; nesne kimliği etikette yok. Bu betik
# her KOVA kutusunu (sınıf 0) görüntüden kırpar ve Yıldırım AI v3'e (kova_dogrula.PROMPT_V3,
# kullanıcının biçim rehberiyle güncel) sorar. Kullanıcı hakemliğinde (2026-11-04, 146 soru)
# AI'nın kova/değil kararı %96 doğru, "kova değil" kararı 47/47 doğru çıktı -> güvenle süzgeç.
#
# Çıktı: C:\yolveri\canli\kova_ai.json  {"<görüntü>#<satır>": {durum, bicim, nesne}}
#        C:\yolveri\canli\kova_kirp\<görüntü>_<satır>.jpg  (biçim sınıflandırıcısı için de)
# Kullanım: python yolo_kova_temizle.py

import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from PIL import Image

import kova_dogrula
import kova_turu

KOK = r"C:\yolveri\canli"
SONUC_YOL = os.path.join(KOK, "kova_ai.json")
KIRP = os.path.join(KOK, "kova_kirp")
MIN_PX = 512


def _isler():
    for ad in sorted(os.listdir(os.path.join(KOK, "labels"))):
        satirlar = open(os.path.join(KOK, "labels", ad)).read().split("\n")
        for i, s in enumerate(satirlar):
            p = s.split()
            if len(p) == 5 and p[0] == "0":
                yield ad[:-4], i, [float(v) for v in p[1:]]


def kirp(gorsel, kutu, yol):
    im = Image.open(os.path.join(KOK, "images", gorsel + ".jpg")).convert("RGB")
    W, H = im.size
    x, y, w, h = kutu[0] * W, kutu[1] * H, kutu[2] * W, kutu[3] * H
    pay = 0.3 * max(w, h) + 10
    k = im.crop((max(0, x - w / 2 - pay), max(0, y - h / 2 - pay), min(W, x + w / 2 + pay), min(H, y + h / 2 + pay)))
    if max(k.size) < MIN_PX:
        o = MIN_PX / max(k.size)
        k = k.resize((round(k.width * o), round(k.height * o)), Image.LANCZOS)
    k.save(yol, quality=90)


def main():
    os.makedirs(KIRP, exist_ok=True)
    sonuc = json.load(open(SONUC_YOL, encoding="utf-8")) if os.path.exists(SONUC_YOL) else {}
    isler = [(g, i, k) for g, i, k in _isler() if sonuc.get(f"{g}#{i}", {}).get("durum") in (None, "hata")]
    print(f"{len(isler)} kova kutusu sorulacak ({len(sonuc)} önbellekte)", flush=True)
    kilit = threading.Lock()

    def tek(g, i, k):
        yol = os.path.join(KIRP, f"{g}_{i}.jpg")
        try:
            if not os.path.exists(yol):
                kirp(g, k, yol)
            c = kova_dogrula._sor(yol)
            s = kova_turu._sonuc(c)
            b = str(c.get("bicim", "")).strip().lower()
            s = {"durum": s["durum"], "nesne": s.get("nesne"),
                 "bicim": b if s["durum"] == "tamam" and b in kova_dogrula.BICIM_AD else None}
        except Exception as e:
            s = {"durum": "hata", "hata": str(e)[:200]}
        return f"{g}#{i}", s

    with ThreadPoolExecutor(4) as ex:
        for n, f in enumerate(as_completed([ex.submit(tek, *x) for x in isler]), 1):
            k, s = f.result()
            with kilit:
                sonuc[k] = s
                if n % 50 == 0 or n == len(isler):
                    with open(SONUC_YOL, "w", encoding="utf-8") as o:
                        json.dump(sonuc, o, ensure_ascii=False, indent=0)
                    print(f"  {n}/{len(isler)}", flush=True)
    from collections import Counter
    print("durum:", dict(Counter(v["durum"] for v in sonuc.values())))
    print("biçim:", dict(Counter(v.get("bicim") for v in sonuc.values() if v["durum"] == "tamam").most_common()))


if __name__ == "__main__":
    main()
