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


def bakis(pano, pusula, hedef_yon, pitch=-20.0, fov=90.0, genislik=960, yukseklik=640, bolge=None, ara="en_yakin"):
    """pano: PIL eşdikdörtgen görüntü. pusula: görüntü ortasının yönü.
    hedef_yon: bakılacak pusula yönü. pitch: aşağı negatif (derece).
    bolge (2026-11-24): (x0, y0, x1, y1) verilirse genislik x yukseklik karenin YALNIZ bu dikdörtgeni çizilir
    (geometri birebir aynı; tam kareyi çizip kesmekle aynı sonuç, daha az bellek). ara: "en_yakin" (eski, varsayılan)
    | "cift_dogrusal" (yatayda/dikeyde komşu 4 piksel; doğal çözünürlükte keskin kırpıntı için)."""
    W, H = pano.size
    dizi = np.asarray(pano.convert("RGB"))
    f = (genislik / 2) / math.tan(math.radians(fov) / 2)
    x0, y0, x1, y1 = bolge if bolge else (0, 0, genislik, yukseklik)
    xs = np.arange(x0, x1) - genislik / 2 + 0.5
    ys = np.arange(y0, y1) - yukseklik / 2 + 0.5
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
    if ara == "cift_dogrusal":
        uu, vv = u - 0.5, np.clip(v - 0.5, 0, H - 1)        # piksel merkezleri
        c0, r0 = np.floor(uu).astype(int), np.floor(vv).astype(int)
        du, dv = (uu - c0)[..., None], (vv - r0)[..., None]
        c0m, c1m = c0 % W, (c0 + 1) % W                      # yatayda 360° sarmal
        r1 = np.clip(r0 + 1, 0, H - 1)
        def al(r, c):                                       # yalnız gereken pikseller float'a (tüm panorama değil)
            return dizi[r, c].astype(np.float32)
        out = (al(r0, c0m) * (1 - du) * (1 - dv) + al(r0, c1m) * du * (1 - dv)
               + al(r1, c0m) * (1 - du) * dv + al(r1, c1m) * du * dv)
        return Image.fromarray(np.clip(out + 0.5, 0, 255).astype(np.uint8))
    col = np.clip(u.astype(int), 0, W - 1)
    row = np.clip(v.astype(int), 0, H - 1)
    return Image.fromarray(dizi[row, col])


def dogal_olcek(pano_genislik, fov=100.0, genislik=960):
    """Panoramanın açısal çözünürlüğünün (px/°) görüş karesininkine oranı; >=1.
    MAX2 kamera 7680 px / FOV 100° / 960 px görüş -> 2.22 (kırpıntı panoramadaki ayrıntının ~%45'ini taşıyordu)."""
    return max(1.0, (pano_genislik / 360.0) / (genislik / fov))


def net_kirp(pano, pusula, hedef_yon, kutu, fov=100.0, genislik=960, yukseklik=640, olcek=None):
    """(2026-11-24 mimari revize) Tespit kutusu `kutu` (genislik x yukseklik görüşünün pikselinde) için kırpıntıyı
    panoramanın DOĞAL çözünürlüğünde üretir. Kesim penceresi canli_ilce ile birebir aynıdır (pay = 0.3*max(w,h)+10,
    kare sınırına kırpılmış); yalnız piksel yoğunluğu `olcek` katıdır. Tespit/konum/kümeleme değişmez.
    -> (PIL kırpıntı, olcek)"""
    s = olcek or dogal_olcek(pano.size[0], fov, genislik)
    b = kutu
    pay = 0.3 * max(b[2] - b[0], b[3] - b[1]) + 10
    k = (max(0, b[0] - pay), max(0, b[1] - pay), min(genislik, b[2] + pay), min(yukseklik, b[3] + pay))
    bolge = (int(round(k[0] * s)), int(round(k[1] * s)), int(round(k[2] * s)), int(round(k[3] * s)))
    im = bakis(pano, pusula, hedef_yon, pitch=0, fov=fov, genislik=round(genislik * s), yukseklik=round(yukseklik * s),
               bolge=bolge, ara="cift_dogrusal")
    return im, s
