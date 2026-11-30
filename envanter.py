# -*- coding: utf-8 -*-
#
# TEK KOMUT — bir ilçenin dükkân + kova envanteri (2026-11-13). Her adım kaldığı yerden sürer; bitmiş iş
# tekrar yapılmaz (kare önbelleği, okunmuş kırpıntılar, sorulmuş kovalar atlanır). Yalnız BU makinede çalışır
# (ortak sunucu kullanılmaz); yalnız ilçe sınırı İÇİ taranır.
#
#   python envanter.py                                  # Yıldırım, bütün adımlar
#   python envanter.py --ilce=Osmangazi --il=Bursa      # başka ilçe
#   python envanter.py --adim=dukkan                    # tek adım: sinir|tarama|dukkan|teyit|kova|denetim
#
# Adımlar:
#   sinir   : OSM ilçe + mahalle sınırı (ilce_ayar)
#   tarama  : SAM 3 (C:\yv, GPU) — Mapillary 360° kareleri, yalnız sınır içi  -> nesneler.geojson, kirp/
#   dukkan  : tabela -> dükkân yerleri -> yerel Qwen3-VL okuma -> kurallar + Claude kararları -> tekil
#   teyit   : Overture + OSM + Mapillary foto sayısı ile teyit + tür (kural, sonra yerel Qwen) -> dukkanlar_teyit.geojson
#   kova    : yerel Qwen kova doğrulaması + tekrar sayım birleştirme          -> kovalar.geojson
#   denetim : öz denetim (envanter_kontrol.py) + Excel ve web haritası          -> denetim.json, *_envanter.xlsx
#             envanter_cikti.py önce ÇIKTI KAPISINI çalıştırır (regresyon testi + kontrol FAIL + sayı koruma);
#             kapı kapalıysa hiçbir çıktı yazılmaz (cikti_kapisi.py, kapi_rapor.json)
# GPU paylaşımı: SAM 3 çalışırken Ollama kapatılır; Qwen adımlarından önce Ollama açılır, sonunda kapatılır.

import os
import subprocess
import sys
import time

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import ilce_ayar  # noqa: E402

YV_PY = r"C:\yv\Scripts\python.exe"
OLLAMA_EXE = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Ollama", "ollama.exe")
ADIMLAR = ["sinir", "tarama", "dukkan", "teyit", "kova", "denetim"]


def _ortam():
    e = dict(os.environ, PYTHONIOENCODING="utf-8", ENVANTER_IL=ilce_ayar.IL, ENVANTER_ILCE=ilce_ayar.ILCE,
             ENVANTER_MAHALLE=ilce_ayar.MAHALLE)
    return e


def _calistir(py, *arg):
    print(f"\n>>> {os.path.basename(py)} {' '.join(arg)}", flush=True)
    r = subprocess.run([py, "-u", *arg], cwd=_KOKIN, env=_ortam())
    if r.returncode == 2 and arg and arg[0] == "envanter_cikti.py":
        sys.exit("ÇIKTI KAPISI KAPALI: regresyon testi / envanter_kontrol FAIL / açıklamasız sayı düşüşü. Önceki "
                 "PostGIS, Excel ve GPKG korundu. Neden: <ilçe klasörü>/kapi_rapor.json (README 'Çıktı kapısı').")
    if r.returncode:
        sys.exit(f"ADIM HATASI ({' '.join(arg)}): çıkış {r.returncode} — düzeltip aynı komutu yeniden çalıştırın "
                 "(kaldığı yerden sürer).")


def _ollama_acik():
    import requests
    try:
        return requests.get("http://127.0.0.1:11434/api/tags", timeout=3).ok
    except Exception:
        return False


def ollama_ac():
    if _ollama_acik():
        return
    subprocess.Popen([OLLAMA_EXE, "serve"], cwd=_KOKIN, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        if _ollama_acik():
            return
        time.sleep(2)
    sys.exit("Ollama açılamadı")


def ollama_kapat():
    subprocess.run(["taskkill", "/F", "/IM", "ollama.exe"], capture_output=True)
    subprocess.run(["taskkill", "/F", "/IM", "ollama app.exe"], capture_output=True)


PG_CTL, PG_DATA = r"C:\pgsql\bin\pg_ctl.exe", r"C:\pgsql\data"   # taşınabilir PostGIS (pg.cmd ile aynı)


def pg_ac():
    """PostGIS kapalıysa açar; açtıysa True döner (iş bitince yalnız kendi açtığını kapatır)."""
    if subprocess.run([PG_CTL, "-D", PG_DATA, "status"], capture_output=True).returncode == 0:
        return False
    # DEVNULL şart: postgres çocuk süreci boru tutamaçlarını miras alırsa capture_output sonsuza dek bekler
    subprocess.run([PG_CTL, "-D", PG_DATA, "-l", r"C:\pgsql\pg.log", "-w", "start"], stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    if subprocess.run([PG_CTL, "-D", PG_DATA, "status"], capture_output=True).returncode:
        sys.exit("PostGIS açılamadı: pg baslat ile deneyin (C:\\pgsql\\pg.log)")
    return True


def pg_kapat():
    subprocess.run([PG_CTL, "-D", PG_DATA, "-m", "fast", "-w", "stop"], capture_output=True)


def main():
    adim = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--adim=")), None)
    if adim and adim not in ADIMLAR:
        sys.exit(f"adım: {'|'.join(ADIMLAR)}")
    sira = [adim] if adim else ADIMLAR
    print(f"ENVANTER {ilce_ayar.IL}/{ilce_ayar.ILCE} -> {ilce_ayar.KLASOR}  adımlar: {', '.join(sira)}")
    py = sys.executable
    for a in sira:
        if a == "sinir":
            i, m = ilce_ayar.sinir()
            print(f"\n>>> sınır: {len(m)} mahalle, kutu {tuple(round(x, 4) for x in i.bounds)}")
        elif a == "tarama":
            ollama_kapat()                                # GPU tek iş
            _calistir(YV_PY, "canli_ilce.py")
        elif a == "dukkan":
            _calistir(py, "dukkan_oku.py", "yerler")
            _calistir(py, "yer_ek.py")                       # okunmamış her tabela kümesi (3 m) ayrı yer
            ollama_kapat()
            _calistir(YV_PY, "kirp_kaynak.py", "genis")     # geniş görüntü (Mapillary panoraması, sonra silinir)
            ollama_ac()
            _calistir(py, "dukkan_oku.py", "oku")
            _calistir(py, "dukkan_oku.py", "tekil")
        elif a == "teyit":
            ollama_kapat()
            _calistir(YV_PY, "dukkan_model.py", "puanla")    # ad sınıflandırıcısı: kontrol sırası + şüpheli
            _calistir(py, "dukkan_teyit.py")
            ollama_ac()
            _calistir(py, "dukkan_tur.py")
            _calistir(py, "tur_cephe.py")                    # 30B kuralı iki istemin uyuşmasını ister (yoksa hepsi belirsiz)
        elif a == "kova":
            ollama_kapat()
            _calistir(YV_PY, "siniflandirici.py", "puanla")  # DINOv2 sınıflandırıcı puanı (dükkân + kova)
            ollama_ac()
            _calistir(py, "kova_yerel.py")
            _calistir(py, "kova_son.py")
        elif a == "denetim":
            ollama_kapat()
            subprocess.run([py, "-u", "envanter_kontrol.py"], cwd=_KOKIN, env=_ortam())
            acti = pg_ac()                                  # PostGIS = tek doğru kaynak (kayıt -> PostGIS -> çıktı)
            try:
                _calistir(py, "envanter_cikti.py")
            finally:
                if acti:
                    pg_kapat()
    print("\nBITTI")


if __name__ == "__main__":
    main()
