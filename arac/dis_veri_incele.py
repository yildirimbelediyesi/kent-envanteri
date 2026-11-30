# -*- coding: utf-8 -*-
import os as _os, sys as _sys  # arac/ altına taşındı (2026-11-30): proje kökü yola eklenir, yollar kökten
_ARAC_KOK = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _ARAC_KOK)
#
# Dış veri setlerini GÖZLE inceleme — her setten rastgele görüntüler, YOLO kutuları çizili
# --------------------------------------------------------------------------------------
# Roboflow / Open Images'tan indirilen setler (C:\yolveri\dis\<ad>\) projeye uygun mu?
# Her set için: görüntü / kutu sayısı, sınıf dağılımı, boş görüntü oranı, kutu boyutu
# dağılımı ve rastgele ADET görüntünün mozaiği (_egitim/dis_veri/<ad>.jpg).
#
# Kullanım: C:\yv\Scripts\python.exe dis_veri_incele.py [ad ...]

import glob
import os
import random
import sys
from collections import Counter

from PIL import Image, ImageDraw

KOK = r"C:\yolveri\dis"
CIKTI = os.path.join(_ARAC_KOK, "_egitim", "dis_veri")
ADET, S = 12, 260
RENK = [(255, 40, 40), (40, 160, 255), (40, 200, 80), (255, 160, 0), (200, 0, 200), (0, 200, 200), (120, 120, 0)]


def incele(ad):
    kok = os.path.join(KOK, ad)
    goruntuler = [g for g in glob.glob(os.path.join(kok, "**", "images", "*.*"), recursive=True)
                  if g.lower().endswith((".jpg", ".jpeg", ".png"))]
    sinif, bos, alanlar = Counter(), 0, []
    etiket = {}
    for g in goruntuler:
        e = os.path.splitext(g.replace(os.sep + "images" + os.sep, os.sep + "labels" + os.sep))[0] + ".txt"
        satir = [s.split() for s in open(e).read().split("\n") if s.strip()] if os.path.exists(e) else []
        etiket[g] = satir
        bos += not satir
        for s in satir:
            sinif[s[0]] += 1
            if len(s) == 5:
                alanlar.append(float(s[3]) * float(s[4]))
    alanlar.sort()
    q = lambda p: round(alanlar[int(p * (len(alanlar) - 1))], 4) if alanlar else None     # noqa: E731
    print(f"{ad}: {len(goruntuler)} görüntü · {sum(sinif.values())} kutu · boş {bos} · sınıflar {dict(sinif)}"
          f" · kutu alanı (görüntü oranı) çeyrekler {q(.25)} / {q(.5)} / {q(.75)}")
    rnd = random.Random(1)
    sec = rnd.sample(goruntuler, min(ADET, len(goruntuler)))
    sh = Image.new("RGB", (4 * S, ((len(sec) + 3) // 4) * S), "white")
    for i, g in enumerate(sec):
        im = Image.open(g).convert("RGB")
        W, H = im.size
        d = ImageDraw.Draw(im)
        for s in etiket[g]:
            if len(s) < 5:
                continue
            c, x, y, w, h = int(s[0]), *map(float, s[1:5])
            d.rectangle(((x - w / 2) * W, (y - h / 2) * H, (x + w / 2) * W, (y + h / 2) * H),
                        outline=RENK[c % len(RENK)], width=max(2, W // 200))
        im.thumbnail((S - 4, S - 4))
        sh.paste(im, ((i % 4) * S, (i // 4) * S))
    os.makedirs(CIKTI, exist_ok=True)
    sh.save(os.path.join(CIKTI, f"{ad}.jpg"), quality=85)


if __name__ == "__main__":
    for ad in sys.argv[1:] or sorted(os.listdir(KOK)):
        if os.path.isdir(os.path.join(KOK, ad)):
            incele(ad)
