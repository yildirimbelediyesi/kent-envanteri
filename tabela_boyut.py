# -*- coding: utf-8 -*-
#
# Tabela BOYUTU — Mapillary 360° fotoğraflarındaki tespit kutularından
# --------------------------------------------------------------------
# Eşdikdörtgen (360°) fotoğrafta tespit kutusunun genişliği açıya doğrudan
# karşılık gelir: yatay 1.0 = 360°, dikey 1.0 = 180°. Kameradan tabelaya
# uzaklık (Mapillary'nin nesne konumu ile fotoğrafın computed_geometry'si)
# bilinince:   genişlik ≈ 2·d·tan(Δθ/2)
# Tabelayı gören birkaç fotoğraftan ölçülür, ortanca alınır. Kutunun hangi
# tespite ait olduğu yönle eşleştirilir (kova_turu.py ile aynı formül).
#
# Sınırlar (bilinçli):
#   * Mapillary nesne konumu birkaç metre sapabilir -> boyut ±%20-30.
#   * Tabelaya eğik bakılırsa genişlik kısa ölçülür; birden çok açıdan
#     ölçüm ve ortanca bunu kısmen giderir.
#   * Fotoğraf indirilmez; yalnız tespit kutuları kullanılır.
#
# Girdi : mapillary_envanter.sqlite
# Çıktı : _mly_onbellek/tabela_boyut.json   (mapillary_envanter.py bunu okur)
# Önbellek: _mly_onbellek/foto_kutulari.json (fotoğraf başına bilgi + kutular;
#           bir 360° fotoğraf onlarca tabelayı gördüğü için çok istek kurtarır)
#
# Kullanım:  python tabela_boyut.py              (eksiklerin hepsi)
#            python tabela_boyut.py --limit=50
#            python tabela_boyut.py --yeniden    (sonuçları baştan; foto önbelleği kalır)
# Her tabela için en büyük göründüğü kare de saklanır (foto_id, kutu) -> tabela_metin.py

import json
import math
import os
import sqlite3
import statistics
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

from dotenv import load_dotenv

_KOKIN = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(_KOKIN, ".env"))

import sokak                                          # noqa: E402
from kova_turu import _aci_fark, _graph, _kutu        # noqa: E402

DB_YOL = os.path.join(_KOKIN, "mapillary_envanter.sqlite")
SONUC_YOL = os.path.join(_KOKIN, "_mly_onbellek", "tabela_boyut.json")
FOTO_YOL = os.path.join(_KOKIN, "_mly_onbellek", "foto_kutulari.json")

TABELA_DEGERLERI = {"magaza_tabelasi": "object--sign--store",
                    "reklam_tabelasi": "object--sign--advertisement"}
ADAY_FOTO = 8
MIN_M, MAX_M = 3.0, 25.0      # bu aralık dışındaki uzaklıktan ölçüm güvenilmez
MIN_KUTU_PX = 40              # kutu genişliği (piksel) bundan küçükse ölçme
YON_TOLERANS = 8.0
ESZAMANLI = 8

_kilit = threading.Lock()
_foto = {}


def _foto_kutulari(foto_id):
    """Fotoğraf bilgisi + tabela kutuları (önbellekli). 360° değilse None."""
    with _kilit:
        if foto_id in _foto:
            return _foto[foto_id]
    f = _graph(foto_id, fields="is_pano,width,computed_compass_angle,computed_geometry")
    kayit = None
    if f and f.get("is_pano") and f.get("computed_compass_angle") is not None \
            and f.get("computed_geometry"):
        det = _graph(f"{foto_id}/detections", fields="value,geometry") or {}
        kutular = {v: [] for v in TABELA_DEGERLERI.values()}
        for d in det.get("data", []):
            if d.get("value") in kutular:
                kutular[d["value"]].append(_kutu(d["geometry"]))
        kayit = {"g": f["computed_geometry"]["coordinates"], "pusula": f["computed_compass_angle"],
                 "w": f.get("width") or 0, "kutular": kutular}
    with _kilit:
        _foto[foto_id] = kayit
    return kayit


def tabela_olc(nid, lon, lat, deger):
    ozellik = _graph(nid, fields="images")
    fotolar = (ozellik or {}).get("images", {}).get("data", [])
    fotolar.sort(key=lambda p: sokak.mesafe_m(*p["geometry"]["coordinates"], lon, lat))
    olcumler, goruldu = [], set()
    en_iyi = None                   # tabelanın en büyük göründüğü kare (OCR için)
    for p in fotolar[:ADAY_FOTO]:
        if p["id"] in goruldu:
            continue
        goruldu.add(p["id"])
        f = _foto_kutulari(p["id"])
        if not f:
            continue
        d = sokak.mesafe_m(f["g"][0], f["g"][1], lon, lat)
        if not MIN_M <= d <= MAX_M:
            continue
        yon = sokak.yon_derece(f["g"][0], f["g"][1], lon, lat)
        uygun = [k for k in f["kutular"].get(deger, [])
                 if _aci_fark(((k[0] + k[2]) / 2 - 0.5) * 360 + f["pusula"], yon) <= YON_TOLERANS]
        if not uygun:
            continue
        k = max(uygun, key=lambda k: k[2] - k[0])
        if en_iyi is None or k[2] - k[0] > en_iyi[1][2] - en_iyi[1][0]:
            en_iyi = (p["id"], [round(v, 5) for v in k])
        if (k[2] - k[0]) * f["w"] < MIN_KUTU_PX:
            continue
        gen = 2 * d * math.tan(math.radians((k[2] - k[0]) * 360 / 2))
        yuk = 2 * d * math.tan(math.radians((k[3] - k[1]) * 180 / 2))
        olcumler.append((gen, yuk))
    foto = {"foto_id": en_iyi[0], "kutu": en_iyi[1]} if en_iyi else {}
    if not olcumler:
        return {"durum": "olculemedi", **foto}
    gen = statistics.median(o[0] for o in olcumler)
    yuk = statistics.median(o[1] for o in olcumler)
    # ölçümler birbirini tutuyor mu: genişliklerin ortancaya göre yayılımı
    yayilim = (max(o[0] for o in olcumler) - min(o[0] for o in olcumler)) / gen if gen else 9
    guven = "iyi" if len(olcumler) >= 3 and yayilim < 0.4 else (
        "orta" if len(olcumler) >= 2 and yayilim < 0.8 else "dusuk")
    return {"durum": "tamam", "genislik_m": round(gen, 2), "yukseklik_m": round(yuk, 2),
            "alan_m2": round(gen * yuk, 2), "olcum_sayisi": len(olcumler), "guven": guven,
            **foto}


def main():
    limit = next((int(a.split("=", 1)[1]) for a in sys.argv if a.startswith("--limit=")), None)
    sonuc = {}
    for yol, hedef in ((SONUC_YOL, sonuc), (FOTO_YOL, _foto)):
        if os.path.isfile(yol):
            with open(yol, encoding="utf-8") as f:
                hedef.update(json.load(f))

    db = sqlite3.connect(DB_YOL)
    yer = ",".join("?" * len(TABELA_DEGERLERI))
    tabelalar = db.execute(f"SELECT id, lon, lat, tur FROM nesneler WHERE tur IN ({yer})",
                           list(TABELA_DEGERLERI)).fetchall()
    db.close()                                # açık kalırsa envanter dosyayı yeniden yazamaz
    # --yeniden: sonuçları baştan hesapla (fotoğraf önbelleği korunur, istek az)
    if "--yeniden" in sys.argv:
        sonuc = {}
    eksik = [t for t in tabelalar if t[0] not in sonuc][:limit]
    print(f"{len(tabelalar)} tabela, {len(eksik)} tanesi ölçülecek", flush=True)

    def kaydet():
        with _kilit:
            for yol, veri in ((SONUC_YOL, sonuc), (FOTO_YOL, _foto)):
                with open(yol, "w", encoding="utf-8") as f:
                    json.dump(veri, f, ensure_ascii=False)

    bitti = 0
    with ThreadPoolExecutor(ESZAMANLI) as hav:
        isler = {hav.submit(tabela_olc, nid, lon, lat, TABELA_DEGERLERI[tur]): nid
                 for nid, lon, lat, tur in eksik}
        for fut in as_completed(isler):
            try:
                r = fut.result()
            except Exception as e:
                print(f"  {isler[fut]}: hata {e}", flush=True)
                continue
            with _kilit:
                sonuc[isler[fut]] = r
            bitti += 1
            if bitti % 200 == 0:
                kaydet()
                print(f"  {bitti}/{len(eksik)} · {len(_foto)} fotoğraf önbellekte", flush=True)
    kaydet()

    tamam = [v for v in sonuc.values() if v["durum"] == "tamam"]
    print("\ndurum:", dict(Counter(v["durum"] for v in sonuc.values())))
    print("güven:", dict(Counter(v["guven"] for v in tamam)))
    if tamam:
        print("ortanca alan: %.1f m²" % statistics.median(v["alan_m2"] for v in tamam))


if __name__ == "__main__":
    main()
