# -*- coding: utf-8 -*-
#
# KOVA DOĞRULAMA — YEREL (2026-11-13; kullanıcı: yalnız benim makinemde, yalnız ilçe sınırı içi (ilce_ayar))
# _canli/yildirim_v2/nesneler.geojson'daki kova tespitleri Qwen3-VL'e (2026-12-01: model_ayar.MODEL_KOVA = 30B, ortak sunucu) kova_dogrula.PROMPT_V3
# ile sorulur (elektrik panosu / durak / tabela ayrımı + biçim). Claude'un sildiği (kova_karar.json) ve daha önce
# sorulanlar atlanır. Çıktı: _canli/yildirim_v2/kova_qwen_yerel.json {kirp: {sonuc, bicim, category, nesne}}
#   python kova_yerel.py
#   python kova_yerel.py ozet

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

MODEL = ma.MODEL_KOVA          # kova 30B, ortak sunucuda (ma.ADRES_KOVA); ad okuma yerel 8B'ye dönse de kova değişmez

CIKTI = os.path.join(d.KLASOR, "kova_qwen_yerel.json")


def _istem():
    with open(os.path.join(_KOKIN, "kova_dogrula.py"), encoding="utf-8") as f:   # app/.env yüklemeden istemi al
        kaynak = f.read()
    ns = {}
    bas = kaynak.index("BICIM_AD = {")
    son = kaynak.index("\n\n\ndef _oku(")
    exec(kaynak[bas:son], ns)                     # noqa: S102 — yalnız sabit tanımları
    # istem Yıldırım için yazıldı: belediye adı ve "Yıldırım'da" ifadesi ilçeye göre değişir
    return ns["PROMPT_V3"].replace("'Yıldırım Belediyesi'", f"'{d.ilce_ayar.BELEDIYE}'")         .replace("Yıldırım'da", "bu ilçede")


def _sor(yol, istem):
    import base64
    import io
    import requests
    from PIL import Image
    im = Image.open(yol).convert("RGB")
    if im.width < 448:
        im = im.resize((448, round(im.height * 448 / im.width)), Image.LANCZOS)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=90)
    govde = {"model": MODEL, "stream": False, "format": "json", "think": False,
             "options": ma.secenek(MODEL, 300),
             "messages": [{"role": "user", "content": istem, "images": [base64.b64encode(b.getvalue()).decode()]}]}
    r = requests.post(ma.ADRES_KOVA + "/api/chat", json=govde, timeout=300)
    r.raise_for_status()
    m = r.json()["message"]["content"]
    try:
        return json.loads(m)
    except ValueError:
        x = re.search(r"\{.*\}", m, re.S)
        return json.loads(x.group(0)) if x else {}


def adaylar():
    karar = d._oku_json(os.path.join(d.KLASOR, "kova_karar.json"))
    g = d._oku_json(os.path.join(d.KLASOR, "nesneler.geojson"))["features"]
    return [f for f in g if f["properties"]["sinif"] == "kova" and d.ilce_ayar.icinde(*f["geometry"]["coordinates"])
            and not (karar.get(f["properties"]["kirp"]) or {}).get("sil")]


def main():
    istem = _istem()
    sonuc = d._oku_json(CIKTI)
    isler = [f["properties"]["kirp"] for f in adaylar() if f["properties"]["kirp"] not in sonuc]
    d.tur_sunucu_kontrol(ma.ADRES_KOVA, MODEL, len(isler))
    print(f"{len(isler)} kova sorulacak ({MODEL} @ {ma.ADRES_KOVA}, sıralı tek istek)", flush=True)
    t0, hata = time.time(), 0
    for n, k in enumerate(isler, 1):
        try:
            c = _sor(os.path.join(d.KLASOR, k), istem)
            sonuc[k] = {**{a: c.get(a) for a in ("sonuc", "bicim", "category", "nesne")}, "model": MODEL}
            hata = 0
        except Exception as e:
            hata += 1
            print("  hata:", str(e)[:120], flush=True)
            if hata >= 5:
                break
        if n % 25 == 0 or n == len(isler):
            d._yaz_json(CIKTI, sonuc)
            print(f"  {n}/{len(isler)} · {(time.time() - t0) / n:.1f} sn · "
                  f"{dict(Counter(v['sonuc'] for v in sonuc.values()))}", flush=True)
    d._yaz_json(CIKTI, sonuc)


def ozet():
    s = d._oku_json(CIKTI)
    print(len(s), Counter(v["sonuc"] for v in s.values()), Counter(v["bicim"] for v in s.values()))


if __name__ == "__main__":
    ozet() if sys.argv[1:2] == ["ozet"] else main()
