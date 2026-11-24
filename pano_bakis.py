# -*- coding: utf-8 -*-
#
# 360° (eşdikdörtgen) fotoğraftan perspektif kare
# ------------------------------------------------
# Mapillary 360° fotoğrafları eşdikdörtgen: yatay 0..1 = 360°, dikey 0..1 =
# +90°..-90°. Görüntünün ortası (x=0.5) computed_compass_angle yönüne bakar
# (kova_turu.py'de tespitlerle doğrulandı). Bu modül istenen pusula yönüne
# ve eğime bakan düz bir kare üretir (yol hasarı modeli araç kamerası
# görüntüsüyle eğitildiği için ona benzer kare gerekir).

import math

import numpy as np
from PIL import Image


def bakis(pano, pusula, hedef_yon, pitch=-20.0, fov=90.0, genislik=960, yukseklik=640):
    """pano: PIL eşdikdörtgen görüntü. pusula: görüntü ortasının yönü.
    hedef_yon: bakılacak pusula yönü. pitch: aşağı negatif (derece)."""
    W, H = pano.size
    dizi = np.asarray(pano.convert("RGB"))
    f = (genislik / 2) / math.tan(math.radians(fov) / 2)
    xs = np.arange(genislik) - genislik / 2 + 0.5
    ys = np.arange(yukseklik) - yukseklik / 2 + 0.5
    px, py = np.meshgrid(xs, ys)

    # kamera ekseni: x sağ, y ileri, z yukarı; önce pitch
    p = math.radians(pitch)
    ileri = f * math.cos(p) - (-py) * math.sin(p)
    yukari = f * math.sin(p) + (-py) * math.cos(p)
    yatay = np.degrees(np.arctan2(px, ileri))                 # bakış yönüne göre sapma
    dikey = np.degrees(np.arctan2(yukari, np.hypot(px, ileri)))

    yon = (hedef_yon + yatay - pusula) % 360
    u = ((yon / 360 + 0.5) % 1.0) * W
    v = (0.5 - dikey / 180) * H
    col = np.clip(u.astype(int), 0, W - 1)
    row = np.clip(v.astype(int), 0, H - 1)
    return Image.fromarray(dizi[row, col])
