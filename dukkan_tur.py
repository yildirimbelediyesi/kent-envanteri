# -*- coding: utf-8 -*-
#
# DÜKKÂN TÜRÜ — YEREL (2026-11-13). Kurallar (isletme_hat.kural_karar) türü bulamayan dükkânlar için yerel
# Qwen3-VL'ye tabela METNİ + kırpıntı GÖRÜNTÜSÜ (vitrin, ürünler) ile isletme_hat.AI_PROMPT sorulur.
# Kural: tahmin yok — görüntü ve metin türü göstermiyorsa "bilinmiyor".
# Çıktı: <ilçe klasörü>/dukkan_tur.json {kirp|ad: {tur, guven}}  -> envanter_cikti.py kullanır.
#   python dukkan_tur.py [--host=<adres>] [--sunucu-onay] [--model=qwen3-vl:30b]
# 2026-11-27 (Opus): varsayılan model qwen3-vl:30b (düşünen; d.tur_secenek jeton bütçesini ayarlar). Kayıtlar "model"
# alanı taşır; başka modelle yazılmış kayıt yalnız --yeniden ile yeniden sorulur. envanter_cikti 30B kayıtlarında YALNIZ bu istem ile
# tur_cephe istemi AYNI türü verirse kabul eder (aksi belirsiz). Ortak sunucu: ≤2 eşzamanlı; bu betik sıralı tek istek.

import base64
import io
import json
import os
import re
import sys
import time
from collections import Counter

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import dukkan_oku as d  # noqa: E402
import model_ayar as ma  # noqa: E402

CIKTI = os.path.join(d.KLASOR, "dukkan_tur.json")
ESKI_MODEL = "qwen3-vl:8b-instruct"        # model alanı olmayan eski kayıtlar bu modelle yazıldı


def _arg(ad, varsayilan):
    return next((a.split("=", 1)[1] for a in sys.argv if a.startswith(f"--{ad}=")), varsayilan)


MODEL = _arg("model", os.getenv("TUR_MODEL", ma.MODEL_TUR))
HOST = _arg("host", os.getenv("TUR_HOST", d.TUR_SUNUCU))
EK = ("\nAyrıca tabelanın kırpıntı görüntüsü ekte: vitrindeki ürünlere ve tabeladaki simgelere de bakabilirsin. "
      "Görüntü ve metin türü AÇIKÇA göstermiyorsa bilinmiyor de.\n"
      "Sadece JSON dön: {\"tur\": \"kod\", \"guven\": 0.0-1.0}")


def adaylar():
    import isletme_hat as h
    dk = d._oku_json(os.path.join(d.KLASOR, "dukkanlar_teyit.geojson"))["features"]
    okuma = d._oku_json(d.OKUMA_YOL)
    out = []
    for f in dk:
        p = f["properties"]
        a = " ".join(d._norm(p["ad"]))
        metin = " ".join(x["metin"] for k in p["kanit"] for x in okuma.get(k, {}).get("dukkanlar", [])
                         if d._ayni(a, " ".join(d._norm(x["ad"] or x["metin"]))))
        tur, _ = h.kural_karar(metin or p["ad"], p["ad"])
        if not tur:
            out.append((p["kanit"][0] + "|" + p["ad"], p["kanit"][0], p["ad"], metin or p["ad"]))
    return out


def _sor(kirp, ad, metin, istem, host=None, model=None):
    import requests
    from PIL import Image
    im = Image.open(os.path.join(d.KLASOR, kirp)).convert("RGB")
    if im.width < 640:
        im = im.resize((640, round(im.height * 640 / im.width)), Image.LANCZOS)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=90)
    model = model or MODEL
    govde = {"model": model, "stream": False, "format": "json", "think": False,
             "options": d.tur_secenek(model, 120),
             "messages": [{"role": "user", "content": istem.replace("{ad}", ad).replace("{metin}", metin[:300]),
                           "images": [base64.b64encode(b.getvalue()).decode()]}]}
    r = requests.post((host or HOST) + "/api/chat", json=govde, timeout=300)
    r.raise_for_status()
    m = r.json()["message"]["content"]
    try:
        return json.loads(m)
    except ValueError:
        x = re.search(r"\{.*\}", m, re.S)
        return json.loads(x.group(0)) if x else {}


def main():
    import isletme_hat as h
    liste = "\n".join(f"- {k}: {v}" for k, v in h.TURLER.items())
    istem = h.AI_PROMPT.replace("{liste}", liste) + EK
    sonuc = d._oku_json(CIKTI)
    # --yeniden: başka modelle yazılmış kayıtlar da yeniden sorulur (ör. 8B -> 30B geçişi). Varsayılan: yalnız eksikler.
    yeniden = "--yeniden" in sys.argv
    isler = [x for x in adaylar() if x[0] not in sonuc
             or (yeniden and sonuc[x[0]].get("model", ESKI_MODEL) != MODEL)]
    d.tur_sunucu_kontrol(HOST, MODEL, len(isler))
    print(f"{len(isler)} dükkânın türü sorulacak ({MODEL} @ {HOST}, görüntü + metin)", flush=True)
    t0, hata = time.time(), 0
    for n, (anahtar, kirp, ad, metin) in enumerate(isler, 1):
        try:
            c = _sor(kirp, ad, metin, istem)
            tur = c.get("tur") if c.get("tur") in h.TURLER else "bilinmiyor"
            try:
                guven = max(0.0, min(1.0, float(c.get("guven", 0))))
            except (TypeError, ValueError):
                guven = 0.0
            sonuc[anahtar] = {"tur": tur, "guven": guven, "model": MODEL}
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
