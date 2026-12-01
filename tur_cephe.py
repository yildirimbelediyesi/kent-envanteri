# -*- coding: utf-8 -*-
#
# DÜKKÂN TÜRÜ — CEPHE SORUSU (2026-11-24). EK KAYNAK: kural_karar karar veriyorsa o kalır; yalnız kuralın karar
# VEREMEDİĞİ dükkânlar için (dukkan_tur.adaylar) geniş görüntüye (tabela + vitrin/kapı) "kanıt-önce" soru sorulur.
# Çıktı etiketi envanter_cikti.py'de: "görüntü tahmini (düşük güven)". Tahmin yoksa "bilinmiyor".
# Çıktı: <ilçe klasörü>/dukkan_tur_cephe.json {kirp|ad: {tur, kanit, guven, model, surum}}  (kaldığı yerden sürer)
#   python tur_cephe.py [--host=<adres>] [--sunucu-onay] [--model=qwen3-vl:30b] [--en-cok=N]
# 2026-11-27 (Opus): varsayılan qwen3-vl:30b (düşünen; d.tur_secenek: num_ctx 8192, num_predict 1800). Başka modelle
# yazılmış kayıt yalnız --yeniden ile yeniden sorulur. 30B kayıtlarında envanter_cikti iki istemin (bu + dukkan_tur) UYUŞMASINI ister.
# Ortak sunucu (desktop-gsmrabl) için: ≤2 eşzamanlı, tek model; bu betik TEK istek gönderir (sıralı).

import base64
import io
import json
import os
import sys
import time
from collections import Counter

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import dukkan_oku as d  # noqa: E402
import model_ayar as ma  # noqa: E402

SURUM = 1


def _arg(ad, varsayilan):
    return next((a.split("=", 1)[1] for a in sys.argv if a.startswith(f"--{ad}=")), varsayilan)


HOST = _arg("host", os.getenv("TUR_CEPHE_HOST", d.TUR_SUNUCU))
MODEL = _arg("model", os.getenv("TUR_CEPHE_MODEL", ma.MODEL_TUR))
CIKTI = os.path.join(d.KLASOR, "dukkan_tur_cephe.json")

PROMPT = """Bu görüntüde bir sokaktaki dükkân cephesi (tabela + altındaki vitrin/kapı/kaldırım) var. Dükkânın TÜRÜNÜ görüntüdeki
KANITLARA bakarak belirle: vitrindeki ürünler, içerideki masa-sandalye, tezgâh, raf, ocak, pompa, koltuk-ayna, manken,
cephe düzeni, tabeladaki simgeler.
Önce gördüğün somut kanıtları listele (EN FAZLA 3 kısa madde, tekrar etme), sonra kapalı listeden BİR tür seç. Kanıt yoksa ya da türü açıkça belli değilse
"bilinmiyor" de (TAHMİN ETME).
Kodlar:
{liste}
{ad_satiri}Sadece JSON dön: {{"kanit": ["gördüğün somut şeyler"], "tur": "<kod ya da bilinmiyor>", "guven": 0.0-1.0}}"""


def goruntu_yolu(kirp):
    """Geniş görüntü (genis/); yoksa kırpıntının kendisi."""
    g = os.path.join(d.KLASOR, "genis", os.path.basename(kirp))
    return g if os.path.exists(g) else os.path.join(d.KLASOR, kirp)


def sor(kirp, ad, liste, host=None, model=None):
    """Tek istek. -> {tur, kanit, guven}. Ad yalnız ek bilgi (türü adla uydurma)."""
    import requests
    from PIL import Image
    im = Image.open(goruntu_yolu(kirp)).convert("RGB")
    if im.width < 640:
        im = im.resize((640, round(im.height * 640 / im.width)), Image.LANCZOS)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=90)
    ad_satiri = f"Tabeladan okunan ad (yalnız ek bilgi, türü adla UYDURMA): {ad}\n" if ad else ""
    model = model or MODEL
    govde = {"model": model, "stream": False, "format": "json", "think": False,
             "options": d.tur_secenek(model, 400, repeat_penalty=1.15),
             "messages": [{"role": "user", "content": PROMPT.format(liste=liste, ad_satiri=ad_satiri),
                           "images": [base64.b64encode(b.getvalue()).decode()]}]}
    r = requests.post((host or HOST) + "/api/chat", json=govde, timeout=300)
    r.raise_for_status()
    try:
        j = json.loads(r.json()["message"]["content"])
    except ValueError:
        j = {}
    try:
        guven = max(0.0, min(1.0, float(j.get("guven", 0))))
    except (TypeError, ValueError):
        guven = 0.0
    return {"tur": j.get("tur", ""), "kanit": [str(x)[:80] for x in (j.get("kanit") or [])][:3], "guven": guven}


def liste_metni():
    import isletme_hat as h
    return "\n".join(f"- {k}: {v}" for k, v in h.TURLER.items() if k not in ("bilinmiyor", "atik_kumbara"))


def main():
    import isletme_hat as h
    import dukkan_tur
    liste = liste_metni()
    sonuc = d._oku_json(CIKTI)
    en_cok = int(_arg("en-cok", 0)) or None
    isler = [x for x in dukkan_tur.adaylar() if x[0] not in sonuc or sonuc[x[0]].get("surum") != SURUM
             or ("--yeniden" in sys.argv and sonuc[x[0]].get("model") != MODEL)]
    isler = isler[:en_cok]
    d.tur_sunucu_kontrol(HOST, MODEL, len(isler))
    print(f"{len(isler)} dükkânın türü cepheden sorulacak ({MODEL} @ {HOST}, sıralı tek istek)", flush=True)
    t0, hata = time.time(), 0
    for n, (anahtar, kirp, ad, _metin) in enumerate(isler, 1):
        try:
            c = sor(kirp, ad, liste)
            tur = c["tur"] if c["tur"] in h.TURLER and c["tur"] else "bilinmiyor"
            sonuc[anahtar] = {"tur": tur, "kanit": c["kanit"], "guven": c["guven"], "model": MODEL, "surum": SURUM}
            hata = 0
        except Exception as e:
            hata += 1
            print("  hata:", str(e)[:120], flush=True)
            if hata >= 5:
                break
        if n % 25 == 0 or n == len(isler):
            d._yaz_json(CIKTI, sonuc)
            print(f"  {n}/{len(isler)} · {(time.time() - t0) / n:.1f} sn · "
                  f"{dict(Counter(v['tur'] for v in sonuc.values()).most_common(6))}", flush=True)
    d._yaz_json(CIKTI, sonuc)


if __name__ == "__main__":
    main()
