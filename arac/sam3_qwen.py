# -*- coding: utf-8 -*-
import os as _os, sys as _sys  # arac/ altına taşındı (2026-11-30): proje kökü yola eklenir, yollar kökten
_ARAC_KOK = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _ARAC_KOK)
#
# 2. AŞAMA (SAM 3 + Qwen düzeni, 2026-11-12): canli_ilce.py --ad=yildirim_v2 dizi çıktılarındaki KOVA
# adaylarını Qwen3-VL (kova_dogrula.PROMPT_V3) ile doğrula. Tarama sürerken de çalışır: bitmiş dizileri alır,
# her turda yeni bitenlere bakar; tarama BITTI yazınca ve iş kalmayınca çıkar.
# ORTAK SUNUCU KURALI: tek tek istek; sunucuda başka model yüklüyse 5 dk bekler; art arda 3 hata ya da
# 150 sn üstü yanıtta durur (kaldığı yerden sürer).
# Çıktı: _canli/yildirim_v2/kova_qwen.json {kirp: {durum, bicim, kategori, gozlem, kontrol}}
#   "kontrol": Qwen reddetti ama >=5 karede görüldü -> Claude gözle bakar
#   python sam3_qwen.py

import glob
import json
import os
import sys
import time

os.environ["LLM_SAGLAYICI"] = "ollama"
_KOKIN = _ARAC_KOK
sys.path.insert(0, _KOKIN)
KLASOR = os.path.join(_KOKIN, "_canli", "yildirim_v2")
CIKTI = os.path.join(KLASOR, "kova_qwen.json")
TARAMA_LOG = [os.path.join(_KOKIN, "_egitim", f) for f in ("sam3_v2_tarama2.log", "sam3_v2_tarama3.log")]


def _oku(yol):
    if os.path.exists(yol):
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _yaz(veri):
    with open(CIKTI + ".tmp", "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=0)
    os.replace(CIKTI + ".tmp", CIKTI)


def _tarama_bitti():
    for y in TARAMA_LOG:
        if os.path.exists(y) and "BITTI" in open(y, encoding="utf-8", errors="ignore").read()[-2000:]:
            return True
    return False


def main():
    import requests
    import app
    import kova_dogrula
    import kova_turu
    ps_url = os.getenv("OLLAMA_BASE_URL", "https://desktop-gsmrabl.taild17752.ts.net:11434/v1").rstrip("/")[:-3] + "/api/ps"

    def sunucu_bekle():
        while True:
            try:
                yuklu = [m["name"] for m in requests.get(ps_url, timeout=15).json().get("models", [])]
            except Exception:
                yuklu = ["?"]
            baska = [m for m in yuklu if m != app.LLM_MODEL]
            if not baska:
                return
            print(f"  sunucuda başka model var {baska}: 5 dk bekleniyor", flush=True)
            time.sleep(300)

    sonuc = _oku(CIKTI)
    ardisik, t0, n_top = 0, time.time(), 0
    while True:
        isler = []
        for f in sorted(glob.glob(os.path.join(KLASOR, "diziler", "*.json"))):
            for n in _oku(f).get("nesneler", []):
                if n["sinif"] == "kova" and n.get("kirp") and n["kirp"] not in sonuc \
                        and os.path.exists(os.path.join(KLASOR, n["kirp"])):
                    isler.append(n)
        if not isler:
            if _tarama_bitti():
                break
            time.sleep(600)                       # tarama yeni dizi bitirene kadar bekle
            continue
        print(f"{len(isler)} kova adayı (sorulacak)", flush=True)
        for i, n in enumerate(isler):
            if i % 10 == 0:
                sunucu_bekle()
            t = time.time()
            try:
                c = kova_dogrula._sor(os.path.join(KLASOR, n["kirp"]))
                s = kova_turu._sonuc(c)
                b = str(c.get("bicim", "")).strip().lower()
                sonuc[n["kirp"]] = {"durum": s["durum"], "kategori": s.get("kategori"),
                                    "bicim": b if s["durum"] == "tamam" and b in kova_dogrula.BICIM_AD else None,
                                    "gozlem": n.get("gozlem"), "puan": n.get("en_yuksek_puan"),
                                    "kontrol": s["durum"] != "tamam" and (n.get("gozlem") or 0) >= 5}
                ardisik = 0
            except Exception as e:
                ardisik += 1
                print("  hata:", str(e)[:100], flush=True)
                if ardisik >= 3:
                    _yaz(sonuc)
                    sys.exit("Art arda 3 hata: sunucuyu yormamak için DURDU.")
                continue
            n_top += 1
            if time.time() - t > 150:
                _yaz(sonuc)
                sys.exit("Yanıt 150 sn üstü (sunucu yoğun): DURDU, kaldığı yerden sürer.")
            if n_top % 25 == 0:
                _yaz(sonuc)
                from collections import Counter
                print(f"  {n_top} · {(time.time() - t0) / n_top:.1f} sn/kova · "
                      f"{dict(Counter(v['durum'] for v in sonuc.values()))}", flush=True)
        _yaz(sonuc)
    _yaz(sonuc)
    print("bitti", len(sonuc))


if __name__ == "__main__":
    main()
