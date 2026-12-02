# -*- coding: utf-8 -*-
"""Tüm testler tek komutla (2026-11-25): python tests/hepsi.py
1) içe aktarma + sözdizimi  2) ad düzeltme regresyonu (canlı veri)  3) çıktı kapısı birim denetimleri
4) uçtan uca (fikstür, geçici klasör)  5) temiz klon: içe aktarılan yerel modüller git'te izleniyor mu.
6) karakterizasyon: >=700 satırlık modüllerin (app, sokak, mapillary_envanter, web_app) dış adları + örnek çıktıları.
Biri düşerse çıkış 1."""
import os
import subprocess
import sys
import time

TESTLER = os.path.dirname(os.path.abspath(__file__))
KOK = os.path.dirname(TESTLER)
LISTE = [("içe aktarma", os.path.join(TESTLER, "import_test.py")),
         ("ad düzeltme regresyonu", os.path.join(KOK, "ad_duzeltme_test.py")),
         ("kapı birim denetimleri", os.path.join(KOK, "kapi_test.py")),
         ("uçtan uca", os.path.join(TESTLER, "uctan_uca_test.py")),
         ("temiz klon (git izleme)", os.path.join(TESTLER, "temiz_klon_test.py")),
         ("karakterizasyon", os.path.join(TESTLER, "karakter_test.py")),
         ("dizin haritası", os.path.join(TESTLER, "dizin_test.py")),
         ("otomatik süzme", os.path.join(TESTLER, "otomatik_suzme_test.py")),
         ("otomatik mod", os.path.join(TESTLER, "otomatik_mod_test.py")),
         ("web (canlıya yazmaz/güvenlik)", os.path.join(TESTLER, "web_test.py")),
         ("kapı boş girdi", os.path.join(TESTLER, "kapi_bos_test.py")),
         ("karar kesinti/kurtarma", os.path.join(TESTLER, "karar_kurtar_test.py")),
         ("yedek kökü (K4)", os.path.join(TESTLER, "yedek_kok_test.py")),
         ("PostGIS şema göçü (K6)", os.path.join(TESTLER, "postgis_migrate_test.py")),
         ("model ayarı (ad okuma 8B, tür/kova 30B)", os.path.join(TESTLER, "model_ayar_test.py")),
         ("Haiku sinyali (sahte istemci, gerçek istek yok)", os.path.join(TESTLER, "haiku_sinyal_test.py"))]


# kapi_test.py kapıyı sınarken canlı klasördeki bu iki rapor dosyasını (sahte senaryo sayılarıyla) yeniden yazar;
# testten sonra eski haline döndürülür, böylece "test koşmak" canlı durumu değiştirmez.
RAPORLAR = ("kapi_rapor.json", "denetim.json", "dukkan_supheli.json")


def main():
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    env.pop("OTOMATIK_MOD", None)  # otomatik mod yalnız kendi testinde açılır
    env.pop("OTOMATIK_SUZME", None)  # gölge katman testlerde hep kapalı: hat çıktısı Claude tabanlı haliyle sınanır
    env["YEDEK_KOK"] = ""            # K4: testlerin yedeği kullanıcının ikinci diskine gitmesin (boş = varsayılan yerler)
    sys.path.insert(0, KOK)
    import ilce_ayar
    yedek = {}
    for n in RAPORLAR:
        yol = os.path.join(ilce_ayar.KLASOR, n)
        if os.path.exists(yol):
            with open(yol, "rb") as f:
                yedek[yol] = f.read()
    try:
        return _kos(env)
    finally:
        for yol, b in yedek.items():           # atomik geri koyma (2026-12-01, A5-5): yarım dosya kalmaz
            gecici = f"{yol}.{os.getpid()}.hepsi.tmp"
            with open(gecici, "wb") as f:
                f.write(b)
                f.flush()
                os.fsync(f.fileno())
            os.replace(gecici, yol)


def _kos(env):
    sonuc = []
    for ad, yol in LISTE:
        t0 = time.time()
        r = subprocess.run([sys.executable, yol], cwd=KOK, env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        son = (r.stdout.strip().splitlines() or [""])[-1][:110]
        sonuc.append((ad, r.returncode == 0, time.time() - t0, son))
        if r.returncode != 0:
            print(r.stdout[-2000:], r.stderr[-1500:])
    for ad, ok, s, son in sonuc:
        print(f"{'GEÇTİ' if ok else 'KALDI'}  {ad:<24} {s:5.1f} sn  {son}")
    return 0 if all(o for _, o, _, _ in sonuc) else 1


if __name__ == "__main__":
    sys.exit(main())
