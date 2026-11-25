# -*- coding: utf-8 -*-
"""Uçtan uca test (2026-11-25): küçük dondurulmuş fikstür (tests/veri/mini) geçici klasöre kopyalanır, hat
GERÇEK betiklerle çalışır: dukkan_oku.py tekil -> dukkan_teyit.py -> envanter_kontrol.py -> envanter_cikti.py --kuru.
Çıktı tests/veri/beklenen.json ile karşılaştırılır. Canlı veriye, ağa, PostgreSQL'e, GPU'ya dokunmaz.
  python tests/uctan_uca_test.py            testi çalıştır (0 geçti / 1 fark)
  python tests/uctan_uca_test.py --yenile   beklenen çıktıyı BİLİNÇLİ olarak yeniden üret (farkı gözle gözden geçir)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

TESTLER = os.path.dirname(os.path.abspath(__file__))
KOK = os.path.dirname(TESTLER)
MINI = os.path.join(TESTLER, "veri", "mini")
ONB = os.path.join(TESTLER, "veri", "onbellek")
BEKLENEN = os.path.join(TESTLER, "veri", "beklenen.json")
ADIMLAR = [["dukkan_oku.py", "tekil"], ["dukkan_teyit.py"], ["envanter_kontrol.py"],
           ["envanter_cikti.py", "--kuru"]]


def calistir(klasor, onb, adim):
    env = {**os.environ, "ENVANTER_KLASOR": klasor, "ENVANTER_ONBELLEK": onb, "PYTHONIOENCODING": "utf-8",
           "PGHOST": "127.0.0.1", "PGPORT": "1", "PGCONNECT_TIMEOUT": "1"}   # PostgreSQL yok: bağlanırsa test düşer
    for k in ("ENVANTER_IL", "ENVANTER_ILCE", "ENVANTER_MAHALLE"):
        env.pop(k, None)
    r = subprocess.run([sys.executable, os.path.join(KOK, adim[0]), *adim[1:]], cwd=KOK, env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    return r.returncode, r.stdout + r.stderr


def oku(yol):
    with open(yol, encoding="utf-8") as f:
        return json.load(f)


def ozet(klasor):
    dk = oku(os.path.join(klasor, "dukkanlar_teyit.geojson"))["features"]
    kv = oku(os.path.join(klasor, "kovalar.geojson"))["features"]
    den = oku(os.path.join(klasor, "denetim.json"))
    rapor = oku(os.path.join(klasor, "kapi_rapor.json"))
    kayit = sorted((p["ad"], p.get("teyit"), p.get("guven"), round(f["geometry"]["coordinates"][0], 5),
                    round(f["geometry"]["coordinates"][1], 5), len(p.get("kanit", [])))
                   for f in dk for p in [f["properties"]])
    return {"dukkan_sayisi": len(dk), "kova_sayisi": len(kv), "dukkanlar": kayit,
            "denetim_genel": den.get("genel"), "kapi": rapor.get("sonuc"),
            "tur_sayilari": rapor.get("simdi", {}).get("tur", {})}


def main():
    yenile = "--yenile" in sys.argv
    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix="envanter_uau_") as tmp:
        klasor, onb = os.path.join(tmp, "mini"), os.path.join(tmp, "onbellek")
        shutil.copytree(MINI, klasor)
        shutil.copytree(ONB, onb)
        for adim in ADIMLAR:
            kod, cikti = calistir(klasor, onb, adim)
            ad = " ".join(adim)
            if kod != 0:
                print(f"HATA: '{ad}' çıkış kodu {kod}\n{cikti[-2500:]}")
                return 1
            if "Traceback" in cikti:
                print(f"HATA: '{ad}' içinde Traceback\n{cikti[-2500:]}")
                return 1
        # canlı klasöre yazılmadığının kanıtı: geçici klasörde üretildi
        if not os.path.exists(os.path.join(klasor, "dukkanlar.geojson")):
            print("HATA: tekil çıktı üretmedi (ENVANTER_KLASOR çalışmıyor olabilir)")
            return 1
        sonuc = ozet(klasor)
    if yenile:
        with open(BEKLENEN, "w", encoding="utf-8", newline="\n") as f:
            json.dump(sonuc, f, ensure_ascii=False, indent=1)
            f.write("\n")
        print(f"beklenen yenilendi: {sonuc['dukkan_sayisi']} dükkân, {sonuc['kova_sayisi']} kova, "
              f"denetim {sonuc['denetim_genel']}, kapı {sonuc['kapi']}")
        return 0
    bek = oku(BEKLENEN)
    fark = []
    for k in ("dukkan_sayisi", "kova_sayisi", "denetim_genel", "kapi", "tur_sayilari"):
        if bek.get(k) != sonuc.get(k):
            fark.append(f"{k}: beklenen {bek.get(k)} -> şimdi {sonuc.get(k)}")
    b, s = {tuple(x) for x in map(tuple, bek["dukkanlar"])}, {tuple(x) for x in map(tuple, sonuc["dukkanlar"])}
    for x in sorted(b - s)[:15]:
        fark.append(f"KAYBOLDU: {x}")
    for x in sorted(s - b)[:15]:
        fark.append(f"YENİ: {x}")
    sure = time.time() - t0
    if fark:
        print(f"uçtan uca: {len(fark)} fark ({sure:.1f} sn)")
        for x in fark:
            print("  ", x)
        print("Bilinçli değişiklikse: python tests/uctan_uca_test.py --yenile (farkı gözden geçirip)")
        return 1
    print(f"uçtan uca: GEÇTİ — {sonuc['dukkan_sayisi']} dükkân, {sonuc['kova_sayisi']} kova, "
          f"denetim {sonuc['denetim_genel']}, kapı {sonuc['kapi']} ({sure:.1f} sn)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
