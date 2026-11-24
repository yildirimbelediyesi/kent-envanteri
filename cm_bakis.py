# -*- coding: utf-8 -*-
#
# CycloMedia panoramasından HEDEFE BAKAN perspektif kare
# -------------------------------------------------------
# Atlas küp karolarından (seviye 3: yüz 4096 px, 4×4 karo × 1024 px) istenen
# pusula yönüne bakan düz bir kare üretir. Yalnız bakışa düşen karolar indirilir
# (çoğu bakış 2–6 karo), karolar diske önbelleklenir.
#
# Küp yönü: yüzler ARACA göre hizalı (F = recorderDirection). Ölçüldü:
# F yüzünün altında aracın kaputu görünür; Mapillary kova konumundan hesaplanan
# yön ile karedeki yön ~15° içinde tutar.
#
# Kullanım:
#   from cm_bakis import bakis
#   img = bakis(image_id, recorder_yon, hedef_yon, pitch=-12, fov=60)

import io
import math
import os

import numpy as np
import requests
from PIL import Image

from sokak import ATLAS_HOST, ATLAS_PASS, ATLAS_TIMEOUT, ATLAS_USER

SEVIYE = 3
KARO_PX = 1024
KARO_SAYI = 4                     # seviye 3: yüz başına 4×4 karo
YUZ_PX = KARO_PX * KARO_SAYI
_KOKIN = os.path.dirname(os.path.abspath(__file__))
KARO_ONBELLEK = os.path.join(_KOKIN, "_cm_karolar")


def _karo(image_id, yuz, x, y, oturum):
    yol = os.path.join(KARO_ONBELLEK, image_id, f"{SEVIYE}_{yuz}_{x}_{y}.jpg")
    if os.path.isfile(yol):
        return Image.open(yol).convert("RGB")
    r = oturum.get(f"https://{ATLAS_HOST}/panoramatiles//Tile/{image_id}/{SEVIYE}/{yuz}/{x}/{y}",
                   auth=(ATLAS_USER, ATLAS_PASS), timeout=ATLAS_TIMEOUT)
    r.raise_for_status()
    os.makedirs(os.path.dirname(yol), exist_ok=True)
    with open(yol, "wb") as f:
        f.write(r.content)
    return Image.open(io.BytesIO(r.content)).convert("RGB")


def _yuz_uv(sag, ileri, yukari):
    """Araç eksenindeki ışın -> (yüz, u, v); u,v ∈ [-1, 1], v aşağı pozitif."""
    ax, ay, az = np.abs(sag), np.abs(ileri), np.abs(yukari)
    yuz = np.full(sag.shape, "D", dtype="<U1")
    u = np.zeros_like(sag)
    v = np.zeros_like(sag)

    m = (ay >= ax) & (ay >= az) & (ileri > 0)            # F
    yuz[m], u[m], v[m] = "F", sag[m] / ileri[m], -yukari[m] / ileri[m]
    m = (ax >= ay) & (ax >= az) & (sag > 0)              # R
    yuz[m], u[m], v[m] = "R", -ileri[m] / sag[m], -yukari[m] / sag[m]
    m = (ay >= ax) & (ay >= az) & (ileri < 0)            # B
    yuz[m], u[m], v[m] = "B", sag[m] / ileri[m], yukari[m] / ileri[m]
    m = (ax >= ay) & (ax >= az) & (sag < 0)              # L
    yuz[m], u[m], v[m] = "L", ileri[m] / -sag[m], yukari[m] / sag[m]
    m = (az > ax) & (az > ay) & (yukari > 0)             # U (gökyüzü)
    yuz[m] = "U"
    return yuz, u, v


def bakis(image_id, recorder_yon, hedef_yon, pitch=-12.0, fov=60.0,
          genislik=960, yukseklik=720, oturum=None):
    """recorder_yon / hedef_yon: pusula derecesi (kuzey=0, saat yönü).
    pitch: aşağı negatif. fov: yatay görüş açısı. U/D yüzleri siyah kalır."""
    oturum = oturum or requests.Session()
    f = (genislik / 2) / math.tan(math.radians(fov) / 2)
    xs = np.arange(genislik) - genislik / 2 + 0.5
    ys = np.arange(yukseklik) - yukseklik / 2 + 0.5
    px, py = np.meshgrid(xs, ys)

    # kamera ekseni: x sağ, y ileri, z yukarı; önce pitch, sonra araca göre yaw
    p = math.radians(pitch)
    ileri0 = f * math.cos(p) - (-py) * math.sin(p)
    yukari = f * math.sin(p) + (-py) * math.cos(p)
    a = math.radians((hedef_yon - recorder_yon) % 360)
    sag = px * math.cos(a) + ileri0 * math.sin(a)
    ileri = -px * math.sin(a) + ileri0 * math.cos(a)

    yuz, u, v = _yuz_uv(sag, ileri, yukari)
    col = np.clip(((u + 1) / 2 * YUZ_PX).astype(int), 0, YUZ_PX - 1)
    row = np.clip(((v + 1) / 2 * YUZ_PX).astype(int), 0, YUZ_PX - 1)
    cikti = np.zeros((yukseklik, genislik, 3), dtype=np.uint8)

    for y_ad in "FRBL":
        m = yuz == y_ad
        if not m.any():
            continue
        kx, ky = col[m] // KARO_PX, row[m] // KARO_PX
        hedef = np.zeros((m.sum(), 3), dtype=np.uint8)
        for tx, ty in set(zip(kx.tolist(), ky.tolist())):
            k = (kx == tx) & (ky == ty)
            karo = np.asarray(_karo(image_id, y_ad, tx, ty, oturum))
            hedef[k] = karo[row[m][k] - ty * KARO_PX, col[m][k] - tx * KARO_PX]
        cikti[m] = hedef
    return Image.fromarray(cikti)
