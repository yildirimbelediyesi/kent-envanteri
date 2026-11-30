# -*- coding: utf-8 -*-
#
# TABELA BOYUTU — COLMAP (fotogrametri) ile ölçüm ve mevcut yöntemle kıyas (C:\yv venv, işlemci)
# ------------------------------------------------------------------------------------------
# Kullanıcı isteği (2026-11-06): 10–20 tabelayı önce mevcut sistemle, sonra COLMAP ile ölç; hangisi daha
# başarılı? Mevcut yöntem (canli_hat.tabela_boyutu): kutunun açısal genişliği × üçgenlenmiş uzaklık.
# COLMAP yöntemi: tabelayı gören ardışık karelerden tabelaya çevrilmiş düz görüntüler -> SIFT eşleştirme
# -> 3B nokta bulutu; tabela kutusuna düşen 3B noktalara düzlem oturtulur, kutu köşelerinden çıkan
# ışınlar düzlemle kesiştirilir -> en / boy (açılı bakış kendiliğinden düzelir). Ölçek: kamera
# merkezleri arası uzaklık ↔ Mapillary konumları arası uzaklık (ortanca oran).
#
# Girdi : _canli/<ad>/nesneler.geojson ("gozlemler" alanlı; canli_hat.py 2026-11-06 sonrası)
# Çıktı : _egitim/colmap_tabela/<ad>/{sonuc.json, tablo.txt, kare/<no>.jpg}
# Kullanım: C:\yv\Scripts\python.exe colmap_tabela.py --dizi=<sequence_id> [--ad=eflak_tam] [--adet=15]

import json
import math
import os
import shutil
import sys
import time

import numpy as np
import pycolmap
from PIL import Image, ImageDraw

import canli_hat as ch
import canli_yollari                    # eski çalışmalar (eflak_tam) _arsiv/canli_eski altında
from pano_bakis import bakis

_KOKIN = os.path.dirname(os.path.abspath(__file__))
FOV_B, W_B, H_B = 60, 1280, 853          # tabelaya çevrilmiş düz görüntü (tespit görüşünden daha keskin)
KOMSU = 2                                # gözlem karelerinin her yanından eklenecek kare sayısı
MAX_KARE = 12
MIN_NOKTA = 8                            # düzlem için kutuya düşen en az 3B nokta
MIN_GPS_M = 1.5                          # ölçek için kare çiftleri arası en az uzaklık


def _f(fov, w):
    return (w / 2) / math.tan(math.radians(fov) / 2)


def kutu_aktar(b, yaw_a, yaw_b):
    """Tespit görüşündeki (FOV, GW×GH, yön yaw_a) kutuyu tabelaya çevrilmiş görüşe (yaw_b) taşı."""
    fa, fb = _f(ch.FOV, ch.GW), _f(FOV_B, W_B)
    us, vs = [], []
    for u, v in ((b[0], b[1]), (b[2], b[1]), (b[0], b[3]), (b[2], b[3])):
        x, y = (u - ch.GW / 2) / fa, (v - ch.GH / 2) / fa
        az = yaw_a + math.degrees(math.atan(x))
        e = math.atan(y / math.sqrt(1 + x * x))
        d = math.radians(((az - yaw_b + 180) % 360) - 180)
        if abs(d) >= math.radians(80):
            return None
        us.append(W_B / 2 + fb * math.tan(d))
        vs.append(H_B / 2 + fb * math.tan(e) / math.cos(d))
    k = [max(0, min(us)), max(0, min(vs)), min(W_B, max(us)), min(H_B, max(vs))]
    return k if k[2] - k[0] > 4 and k[3] - k[1] > 4 else None


def _duzlem(P):
    """Sağlam düzlem: SVD, aykırı noktaları (2× ortanca kalıntı) atarak 2 tur. -> (nokta, normal)"""
    for _ in range(2):
        c = P.mean(0)
        n = np.linalg.svd(P - c)[2][2]
        r = np.abs((P - c) @ n)
        P = P[r <= max(2 * np.median(r), 1e-9)] if len(P) > MIN_NOKTA else P
    return P.mean(0), np.linalg.svd(P - P.mean(0))[2][2]


def colmap_olc(tabela, kareler, yerel, klasor):
    """Tek tabela -> {"en_m", "boy_m", "alan_m2", ...} ya da {"durum": neden}"""
    sx, sy = yerel.xy(*tabela["koordinat"])
    sira = {k["id"]: i for i, k in enumerate(kareler)}
    gozlem = {}                                       # foto -> tespit görüşündeki tam kutu (en büyüğü)
    for fid, of, b, tam in tabela["gozlemler"]:
        if tam and fid in sira and (fid not in gozlem or ch._alan(b) > ch._alan(gozlem[fid][1])):
            gozlem[fid] = (of, b)
    if len(gozlem) < 1:
        return {"durum": "tam_kutulu_gozlem_yok"}
    idx = sorted({j for fid in gozlem for j in range(sira[fid] - KOMSU, sira[fid] + KOMSU + 1)
                  if 0 <= j < len(kareler)}, key=lambda j: min(abs(j - sira[f]) for f in gozlem))[:MAX_KARE]
    img = os.path.join(klasor, "img")
    shutil.rmtree(klasor, ignore_errors=True)
    os.makedirs(img)
    kutular, konum = {}, {}
    for j in sorted(idx):
        k = kareler[j]
        ox, oy = yerel.xy(k["lon"], k["lat"])
        if not 2 <= math.hypot(sx - ox, sy - oy) <= 30:
            continue
        yaw = ch._yon(sx - ox, sy - oy)
        ad = f"{j:03d}.jpg"
        bakis(Image.open(k["yol"]), k["pusula"], yaw, pitch=0, fov=FOV_B, genislik=W_B, yukseklik=H_B) \
            .save(os.path.join(img, ad), quality=95)
        konum[ad] = (ox, oy)
        if k["id"] in gozlem:
            of, b = gozlem[k["id"]]
            kb = kutu_aktar(b, (k["pusula"] + of) % 360, yaw)
            if kb:
                kutular[ad] = kb
    if len(konum) < 3 or not kutular:
        return {"durum": "yeterli_kare_yok", "kare": len(konum)}

    db = os.path.join(klasor, "db.db")
    f = _f(FOV_B, W_B)
    pycolmap.extract_features(db, img, camera_mode=pycolmap.CameraMode.SINGLE,
                              reader_options=pycolmap.ImageReaderOptions(
                                  camera_model="PINHOLE", camera_params=f"{f},{f},{W_B / 2},{H_B / 2}"))
    pycolmap.match_exhaustive(db)
    o = pycolmap.IncrementalPipelineOptions()
    o.ba_refine_focal_length = o.ba_refine_principal_point = o.ba_refine_extra_params = False
    o.min_num_matches = 10
    modeller = pycolmap.incremental_mapping(db, img, os.path.join(klasor, "out"), options=o)
    if not modeller:
        return {"durum": "3b_model_kurulamadi", "kare": len(konum)}
    r = max(modeller.values(), key=lambda m: m.num_reg_images())
    kayitli = {im.name: im for im in r.images.values() if im.has_pose}

    # ölçek: kamera merkezleri arası / Mapillary konumları arası
    adlar = sorted(kayitli)
    oran = [math.hypot(konum[a][0] - konum[b][0], konum[a][1] - konum[b][1])
            / np.linalg.norm(kayitli[a].projection_center() - kayitli[b].projection_center())
            for i, a in enumerate(adlar) for b in adlar[i + 1:]
            if math.hypot(konum[a][0] - konum[b][0], konum[a][1] - konum[b][1]) >= MIN_GPS_M]
    if len(kayitli) < 3 or not oran:
        return {"durum": "olcek_yok", "kare": len(konum), "yerlesen": len(kayitli)}
    olcek = float(np.median(oran))

    olcumler = []
    for ad, kb in kutular.items():
        im = kayitli.get(ad)
        if im is None:
            continue
        P = np.array([r.points3D[p.point3D_id].xyz for p in im.points2D
                      if p.has_point3D() and kb[0] <= p.xy[0] <= kb[2] and kb[1] <= p.xy[1] <= kb[3]])
        if len(P) < MIN_NOKTA:
            continue
        p0, n = _duzlem(P)
        T = im.cam_from_world()
        R, c = T.rotation.matrix(), im.projection_center()
        kose = []
        for u, v in ((kb[0], kb[1]), (kb[2], kb[1]), (kb[2], kb[3]), (kb[0], kb[3])):
            d = R.T @ np.array([(u - W_B / 2) / f, (v - H_B / 2) / f, 1.0])
            den = n @ d
            if abs(den) < 1e-6:
                break
            kose.append(c + ((n @ (p0 - c)) / den) * d)
        if len(kose) < 4:
            continue
        en = (np.linalg.norm(kose[0] - kose[1]) + np.linalg.norm(kose[3] - kose[2])) / 2 * olcek
        boy = (np.linalg.norm(kose[0] - kose[3]) + np.linalg.norm(kose[1] - kose[2])) / 2 * olcek
        olcumler.append((en, boy, len(P)))
    if not olcumler:
        return {"durum": "tabelada_3b_nokta_yok", "kare": len(konum), "yerlesen": len(kayitli)}
    en, boy = float(np.median([x[0] for x in olcumler])), float(np.median([x[1] for x in olcumler]))
    yay = (max(x[0] for x in olcumler) - min(x[0] for x in olcumler)) / en if en else 9
    return {"en_m": round(en, 2), "boy_m": round(boy, 2), "alan_m2": round(en * boy, 2), "olcum": len(olcumler),
            "yayilim": round(yay, 2), "kare": len(konum), "yerlesen": len(kayitli),
            "nokta": int(np.median([x[2] for x in olcumler])), "durum": "tamam"}


def main():
    a = dict(x.split("=", 1) for x in sys.argv[1:] if x.startswith("--") and "=" in x)
    ad = a.get("--ad", "eflak_tam")
    cikti = os.path.join(_KOKIN, "_egitim", "colmap_tabela", ad)
    os.makedirs(os.path.join(cikti, "kare"), exist_ok=True)
    g = json.load(open(os.path.join(canli_yollari.calisma(ad), "nesneler.geojson"), encoding="utf-8"))
    tabelalar = [dict(f["properties"], koordinat=f["geometry"]["coordinates"]) for f in g["features"]
                 if f["properties"]["sinif"] == "tabela" and f["properties"].get("alan_m2")
                 and sum(1 for x in f["properties"]["gozlemler"] if x[3]) >= 2]
    tabelalar.sort(key=lambda t: (-t["olcum_sayisi"], t["no"]))
    tabelalar = tabelalar[:int(a.get("--adet", 15))]
    kareler = ch.mapillary_dizi(a["--dizi"])
    yerel = ch.Yerel(kareler[0]["lon"], kareler[0]["lat"])
    sonuc = {}
    for t in tabelalar:
        t0 = time.time()
        try:
            c = colmap_olc(t, kareler, yerel, os.path.join(cikti, "_is"))
        except Exception as e:                       # tek tabelanın hatası testi durdurmasın
            c = {"durum": "hata", "hata": str(e)[:200]}
        c["sure_sn"] = round(time.time() - t0, 1)
        sonuc[t["no"]] = {"mevcut": {k: t.get(k) for k in ("en_m", "boy_m", "alan_m2", "olcum_sayisi", "olcum_guven")},
                          "colmap": c, "kirp": t["kirp"]}
        shutil.copy2(os.path.join(canli_yollari.calisma(ad), t["kirp"]), os.path.join(cikti, "kare", f"{t['no']}.jpg"))
        print(t["no"], sonuc[t["no"]]["mevcut"]["alan_m2"], "|", c, flush=True)
    shutil.rmtree(os.path.join(cikti, "_is"), ignore_errors=True)
    with open(os.path.join(cikti, "sonuc.json"), "w", encoding="utf-8") as f:
        json.dump(sonuc, f, ensure_ascii=False, indent=1)
    satir = [f"{'no':>4} | {'mevcut en×boy':>14} {'m²':>6} | {'colmap en×boy':>14} {'m²':>6} | durum"]
    for no, s in sonuc.items():
        m, c = s["mevcut"], s["colmap"]
        satir.append(f"{no:>4} | {m['en_m']:>6}×{m['boy_m']:<7} {m['alan_m2']:>6} | "
                     + (f"{c['en_m']:>6}×{c['boy_m']:<7} {c['alan_m2']:>6} | yayılım {c['yayilim']}, "
                        f"{c['yerlesen']}/{c['kare']} kare, {c['nokta']} nokta"
                        if c["durum"] == "tamam" else f"{'-':>14} {'-':>6} | {c['durum']}"))
    open(os.path.join(cikti, "tablo.txt"), "w", encoding="utf-8").write("\n".join(satir))
    print("\n".join(satir))


if __name__ == "__main__":
    main()
