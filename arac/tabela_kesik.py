# -*- coding: utf-8 -*-
import os as _os, sys as _sys  # arac/ altına taşındı (2026-11-30): proje kökü yola eklenir, yollar kökten
_ARAC_KOK = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _ARAC_KOK)
#
# KESİK okunan tabelaları bul (kullanıcı 2026-11-11: "bazı tabelaları tam almıyor, eksik okuyor").
# ------------------------------------------------------------------------------------------------
# Neden: tespit kutusu uzun cephe tabelasının bir kısmını sarıyor; okuma kırpıntısı kutuya yalnız %12
# pay ekliyordu ("İMAM HATİP OR…", "…ALBUR VE DEKORASYON"). 360° karenin sağ/sol kenarına düşen tabela da
# ikiye bölünüyordu.
# Yöntem (YEREL GPU, sunucu yok): mevcut kırpıntıda (_tabela_kareler/<id>.jpg) EasyOCR yazı satırlarını
# bulur; tabelanın yazı satırı kırpıntının SOL ya da SAĞ kenarına değiyorsa tabela dışarıda devam ediyordur.
# Şüpheliler sonra geniş kırpıntıyla yeniden okunur (isletme_hat.py oku --kesik, sunucu gerekir).
#   C:\yv\Scripts\python.exe tabela_kesik.py [--limit=50]
# Çıktı: _mly_onbellek/tabela_kesik.json {id: {"kesik": bool, "kenar": "sol|sag|ikisi|", "satir": n}}

import json
import os
import sys

import numpy as np
from PIL import Image

_KOKIN = _ARAC_KOK
TM_YOL = os.path.join(_KOKIN, "_mly_onbellek", "tabela_metin.json")
CIKTI = os.path.join(_KOKIN, "_mly_onbellek", "tabela_kesik.json")
KENAR = 0.025          # kırpıntı genişliğinin %2.5'i: yazı kutusu bu kadar kenara yakınsa "değiyor"
MIN_GUVEN = 0.2
LIMIT = next((int(a.split("=", 1)[1]) for a in sys.argv if a.startswith("--limit=")), None)


def kontrol(ocr, yol):
    im = np.asarray(Image.open(yol).convert("RGB"))
    H, W = im.shape[:2]
    sol = sag = 0
    satir = 0
    for b, t, g in ocr.readtext(im, detail=1, paragraph=False):
        if g < MIN_GUVEN or len(t.strip()) < 2:
            continue
        xs = [p[0] for p in b]
        ys = [p[1] for p in b]
        if (max(ys) - min(ys)) < 0.04 * H:            # çok küçük yazı (telefon satırı vb.) karar vermesin
            continue
        satir += 1
        if min(xs) <= KENAR * W:
            sol += 1
        if max(xs) >= (1 - KENAR) * W:
            sag += 1
    kenar = "ikisi" if sol and sag else "sol" if sol else "sag" if sag else ""
    return {"kesik": bool(kenar), "kenar": kenar, "satir": satir}


def main():
    import easyocr
    ocr = easyocr.Reader(["tr", "en"], gpu=True, verbose=False)
    tm = json.load(open(TM_YOL, encoding="utf-8"))
    sonuc = json.load(open(CIKTI, encoding="utf-8")) if os.path.exists(CIKTI) else {}
    isler = [(k, v["kare"]) for k, v in tm.items() if (v.get("metin") or "").strip() and v.get("kare")
             and os.path.exists(os.path.join(_KOKIN, v["kare"])) and k not in sonuc][:LIMIT]
    print(f"{len(isler)} tabela kırpıntısı kontrol edilecek", flush=True)
    for n, (k, kare) in enumerate(isler, 1):
        try:
            sonuc[k] = kontrol(ocr, os.path.join(_KOKIN, kare))
        except Exception as e:
            sonuc[k] = {"kesik": None, "hata": str(e)[:80]}
        if n % 200 == 0 or n == len(isler):
            with open(CIKTI + ".tmp", "w", encoding="utf-8") as f:
                json.dump(sonuc, f, ensure_ascii=False)
            os.replace(CIKTI + ".tmp", CIKTI)
            print(f"  {n}/{len(isler)} · kesik {sum(1 for v in sonuc.values() if v.get('kesik'))}", flush=True)


if __name__ == "__main__":
    main()
