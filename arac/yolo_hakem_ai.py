# -*- coding: utf-8 -*-
import os as _os, sys as _sys  # arac/ altına taşındı (2026-11-30): proje kökü yola eklenir, yollar kökten
_ARAC_KOK = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _ARAC_KOK)
#
# YOLO hakem sorularına Qwen3-VL İKİNCİ GÖRÜŞÜ (kullanıcı 2026-11-11: "yalnız benim cevabıma bağlı kalma,
# sen de kontrol et, yanlış düşünüyorsam 'tekrar bak' de"). Sonuç: _egitim/yolo_hakem_turN/ai_gorus.json
# Sayfa (yolo_hakem.py) kullanıcı cevabı AI'dan farklıysa uyarır; son karar kullanıcınındır.
#
# ORTAK SUNUCU KURALI (kullanıcı: "sunucuyu çökertecek hamle yapma"): tek tek istek (eşzamanlılık 1),
# başlamadan yüklü modeller kontrol edilir, art arda 3 hata ya da 90 sn üstü yanıtta iş DURUR.
#   python yolo_hakem_ai.py --tur=4 [--limit=5]

import base64
import json
import os
import re
import sys
import time

import requests

_KOKIN = _ARAC_KOK
_ARG = dict(x.split("=", 1) for x in sys.argv[1:] if x.startswith("--") and "=" in x)
TUR = int(_ARG.get("--tur", 4))
LIMIT = int(_ARG.get("--limit", 0)) or None
KLASOR = os.path.join(_KOKIN, "_egitim", f"yolo_hakem_tur{TUR}")
AI_YOL = os.path.join(KLASOR, "ai_gorus.json")
URL = os.getenv("OLLAMA_BASE_URL", "https://desktop-gsmrabl.taild17752.ts.net:11434/v1").rstrip("/")
import model_ayar as _ma  # noqa: E402
MODEL = _ma.MODEL_YOL       # tek model ayar noktası (2026-12-01)
MAKS_SN = 90

ISTEM = """Görüntüde PEMBE dikdörtgen bir kutu var. Kutunun İÇİNDEKİ nesne nedir? Yalnız şu kodlardan birini seç:
- kova: çöp kovası, çöp konteyneri, atık/geri dönüşüm kumbarası (biçime bak)
- tabela: binaya/dükkâna sabit dükkân tabelası ya da reklam tabelası (cephe tabelası, ışıklı kutu, totem)
- cam: vitrin camına/kapı camına yapıştırılmış yazı, afiş, folyo reklam
- kayik: kutu nesneyi değil yanındaki alakasız yeri (balkon, duvar, gökyüzü) sarıyor ama kova/tabela HEMEN YANINDA
- degil: hiçbiri (direk, balkon, araç, ağaç, insan, trafik/sokak/yön levhası, durak, direğe asılı kâğıt ilan, raket pano)
- emin_degil: görüntü çok bulanık/karanlık, karar verilemez
Kutu nesneyi tam sarmasa da nesnenin çoğu içindeyse nesneye göre cevap ver. Tahmin etme; emin değilsen emin_degil.
Sadece JSON dön: {"kod": "<kod>", "gerekce": "en çok 12 kelime Türkçe", "guven": 0.0-1.0}"""
KODLAR = {"kova", "tabela", "cam", "kayik", "degil", "emin_degil"}


def _oku(yol):
    if os.path.exists(yol):
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _yaz(veri):
    with open(AI_YOL + ".tmp", "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=1)
    os.replace(AI_YOL + ".tmp", AI_YOL)


def _json(metin):
    metin = re.sub(r"<think>.*?</think>", "", metin or "", flags=re.S)
    m = re.search(r"\{.*\}", metin, re.S)
    return json.loads(m.group(0)) if m else {}


def sor(no):
    with open(os.path.join(KLASOR, "kare", no + ".jpg"), "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    govde = {"model": MODEL, "temperature": 0, "max_tokens": 8000,
             "messages": [{"role": "user", "content": [
                 {"type": "text", "text": ISTEM},
                 {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}]}
    r = requests.post(URL + "/chat/completions", json=govde, timeout=MAKS_SN * 2)
    r.raise_for_status()
    c = _json(r.json()["choices"][0]["message"].get("content"))
    kod = c.get("kod") if c.get("kod") in KODLAR else "emin_degil"
    try:
        guven = max(0.0, min(1.0, float(c.get("guven", 0))))
    except (TypeError, ValueError):
        guven = 0.0
    if guven < 0.6:                                  # AI kendisi emin değilse kullanıcıyı uyarmasın
        kod = "emin_degil"
    return {"kod": kod, "gerekce": str(c.get("gerekce") or "")[:100], "guven": guven, "model": MODEL}


def main():
    secim, ai = _oku(os.path.join(KLASOR, "secim.json")), _oku(AI_YOL)
    if not secim:
        sys.exit("secim.json yok: önce yolo_hakem.py hazirla --tur=%d" % TUR)
    ps = requests.get(URL.replace("/v1", "") + "/api/ps", timeout=15).json().get("models", [])
    print("Sunucuda yüklü:", [m["name"] for m in ps], flush=True)
    isler = [n for n in sorted(secim) if n not in ai][:LIMIT]
    print(f"{MODEL}: {len(isler)} soru, TEK TEK", flush=True)
    ardisik_hata, t0 = 0, time.time()
    for k, no in enumerate(isler, 1):
        t = time.time()
        try:
            ai[no] = sor(no)
            ardisik_hata = 0
        except Exception as e:
            ardisik_hata += 1
            print(f"  hata {no}: {str(e)[:120]}", flush=True)
            if ardisik_hata >= 3:
                _yaz(ai)
                sys.exit("Art arda 3 hata: sunucuyu yormamak için DURDU.")
            time.sleep(10)
            continue
        sure = time.time() - t
        if k % 10 == 0 or k == len(isler):
            _yaz(ai)
            print(f"  {k}/{len(isler)} · {(time.time() - t0) / k:.1f} sn/soru", flush=True)
        if sure > MAKS_SN:
            _yaz(ai)
            sys.exit(f"Yanıt {sure:.0f} sn sürdü (sunucu yoğun): DURDU, sonra kaldığı yerden devam eder.")
    _yaz(ai)
    from collections import Counter
    print("AI görüşleri:", dict(Counter(v["kod"] for v in ai.values())))


if __name__ == "__main__":
    main()
