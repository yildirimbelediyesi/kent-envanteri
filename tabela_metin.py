# -*- coding: utf-8 -*-
#
# Tabela METNİ (OCR) — Mapillary 360° fotoğrafından kırpıp okuma
# ---------------------------------------------------------------
# tabela_boyut.py her tabelanın en büyük göründüğü kareyi (foto_id, kutu)
# saklar. Bu betik o kareyi bir kez indirir, içindeki tabelaları kırpar ve
# yazısını okur:
#   varsayılan : Yıldırım AI — tabela başına 2-5 sn; işletme adını ayrıca verir
#   --easyocr  : EasyOCR (Türkçe+İngilizce, GPU) — 0.5 sn ama 12 tabelalık
#                denemede süslü yazının çoğunu bozdu ("RESUL 2oZ KUAFÖRO")
# Telefon numaraları kaydedilmeden önce [telefon] ile maskelenir.
# Metin, tabelayı ruhsat / ilan-reklam kaydıyla ADINA göre eşleştirmenin
# temelidir (konum eşleşmesi beyan konumları toplu olduğu için tutmuyor).
#
# Çalıştırma C:\yv ortamında (easyocr + CUDA torch orada):
#   C:\yv\Scripts\python tabela_metin.py              (eksiklerin hepsi)
#   C:\yv\Scripts\python tabela_metin.py --limit=20   (deneme)
#   C:\yv\Scripts\python tabela_metin.py --easyocr    (hızlı, kalitesiz)
# Çıktı: _mly_onbellek/tabela_metin.json, _tabela_kareler/<id>.jpg

import base64
import io
import json
import os
import re
import sys
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import requests
from dotenv import load_dotenv
from PIL import Image

_KOKIN = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(_KOKIN, ".env"))

from kova_turu import _graph                                 # noqa: E402

BOYUT_YOL = os.path.join(_KOKIN, "_mly_onbellek", "tabela_boyut.json")
SONUC_YOL = os.path.join(_KOKIN, "_mly_onbellek", "tabela_metin.json")
KARE_KLASOR = os.path.join(_KOKIN, "_tabela_kareler")
MIN_KUTU_PX = 40          # bundan dar tabelada yazı okunmaz
OCR_GUVEN = 0.3
ESZAMANLI_INDIRME = 4     # her iş parçacığı Yıldırım AI'ya da istek atar

# Geniş kırpıntı sorusu: ortadaki tabela + AYNI dükkânın bitişik panelleri (marka paneli yanında dükkân adı)
LLM_PROMPT_GENIS = ("Bu kırpıntının ORTASINDA bir dükkân tabelası var. Ortadaki tabelayı ve AYNI dükkâna ait, ona "
                    "bitişik devam eden tabela parçalarını (yan panel, devamı) tam oku; kesik kelimeleri görünen "
                    "kadarıyla yaz, uydurma. Kenarlardaki BAŞKA dükkânların tabelalarını katma. Türkçe karakterleri "
                    "koru. Sadece JSON dön: {\"metin\": \"...\", \"isletme_adi\": \"dükkânın adı ya da boş\"}")
LLM_PROMPT = ("Bu bir dükkân / reklam tabelası kırpıntısı. Tabelada yazan metni aynen yaz "
              "(Türkçe karakterleri koru). Sadece JSON dön: {\"metin\": \"...\", "
              "\"isletme_adi\": \"tabeladaki işletme adı ya da boş\"}")

_kilit = threading.Lock()
_ocr = None
# 0532 123 45 67, (224) 123-4567, +90 532…, 444 1 234 gibi numaralar
_TELEFON = re.compile(r"(?:\+?90[\s.-]?)?\(?0?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{2}[\s.-]?\d{2}|444[\s.-]?\d[\s.-]?\d{3}")


def _maskele(metin):
    return _TELEFON.sub("[telefon]", metin or "")


def _okuyucu():
    global _ocr
    if _ocr is None:
        import easyocr
        _ocr = easyocr.Reader(["tr", "en"], gpu=True, verbose=False)
    return _ocr


def _foto_indir(foto_id):
    f = _graph(foto_id, fields="thumb_original_url")
    if not f or not f.get("thumb_original_url"):
        return None
    r = requests.get(f["thumb_original_url"], timeout=120)
    r.raise_for_status()
    return Image.open(io.BytesIO(r.content)).convert("RGB")


def _kirp(img, kutu, genis=False):
    """genis=True (2026-11-11, kullanıcı: "tabelayı tam almıyor, eksik okuyor"): tespit kutusu uzun cephe
    tabelasının yalnız bir parçasını sarabiliyor ("İMAM HATİP OR…", Faber-Castell paneli / yanında dükkân adı).
    Yatayda kutu genişliğinin %60'ı, dikeyde yüksekliğin %30'u pay; 360° karenin sağ/sol kenarı birleştirilir."""
    W, H = img.size
    x0, y0, x1, y1 = kutu[0] * W, kutu[1] * H, kutu[2] * W, kutu[3] * H
    if not genis:
        pay = 0.12 * max(x1 - x0, y1 - y0)
        k = img.crop((max(0, x0 - pay), max(0, y0 - pay), min(W, x1 + pay), min(H, y1 + pay)))
    else:
        w, h = x1 - x0, y1 - y0
        px = min(max(0.6 * w, 0.12 * max(w, h), 40), 0.15 * W)
        py = max(0.3 * h, 0.12 * max(w, h), 20)
        a, b = x0 - px, x1 + px
        ust, alt = max(0, y0 - py), min(H, y1 + py)
        if a < 0 or b > W:                            # 360° eşdikdörtgen: kenardan taşan kısım öbür uçta
            genis_img = Image.new("RGB", (W * 3, H))
            for i in range(3):
                genis_img.paste(img, (i * W, 0))
            k = genis_img.crop((a + W, ust, b + W, alt))
        else:
            k = img.crop((a, ust, b, alt))
    if k.width < 640:                                     # OCR küçük yazıda büyütmeyi sever
        o = 640 / k.width
        k = k.resize((640, round(k.height * o)), Image.LANCZOS)
    return k


def _oku_easyocr(kirp):
    with _kilit:                                          # GPU modeli tek iş parçacığında
        satirlar = _okuyucu().readtext(np.asarray(kirp), detail=1, paragraph=False)
    iyi = [(b, t, g) for b, t, g in satirlar if g >= OCR_GUVEN and len(t.strip()) > 1]
    # soldan sağa, yukarıdan aşağı
    iyi.sort(key=lambda s: (round(s[0][0][1] / 40), s[0][0][0]))
    metin = " ".join(t.strip() for _, t, _ in iyi)
    guven = round(float(np.mean([g for *_, g in iyi])), 2) if iyi else 0.0
    return {"metin": metin, "ocr_guven": guven, "yontem": "easyocr"}


def _oku_llm(kirp, istem=None):
    import app
    b = io.BytesIO()
    kirp.save(b, "JPEG", quality=90)
    c = app._guvenli_json_ayristir(app._yildirim_ai_goruntu(
        istem or LLM_PROMPT, app._veri_url_uret(base64.b64encode(b.getvalue()).decode())))
    return {"metin": c.get("metin", ""), "isletme_adi": c.get("isletme_adi", ""), "yontem": "llm"}


def _oku(kirp, easy, istem=None):
    for deneme in range(3):
        try:
            r = _oku_easyocr(kirp) if easy else _oku_llm(kirp, istem)
            break
        except Exception:
            if deneme == 2:
                raise
    r["metin"] = _maskele(r["metin"])
    if "isletme_adi" in r:
        r["isletme_adi"] = _maskele(r["isletme_adi"])
    return r


def main():
    limit = next((int(a.split("=", 1)[1]) for a in sys.argv if a.startswith("--limit=")), None)
    easy = "--easyocr" in sys.argv
    os.makedirs(KARE_KLASOR, exist_ok=True)
    with open(BOYUT_YOL, encoding="utf-8") as f:
        boyut = json.load(f)
    sonuc = {}
    if os.path.isfile(SONUC_YOL):
        with open(SONUC_YOL, encoding="utf-8") as f:
            sonuc = json.load(f)

    hedef = [(k, v) for k, v in boyut.items() if v.get("foto_id") and k not in sonuc]
    hedef = hedef[:limit]
    foto_tabela = defaultdict(list)
    for k, v in hedef:
        foto_tabela[v["foto_id"]].append((k, v["kutu"]))
    print(f"{len(hedef)} tabela, {len(foto_tabela)} fotoğraf indirilecek "
          f"({'EasyOCR' if easy else 'Yıldırım AI'})", flush=True)
    if easy:
        _okuyucu()

    def isle(foto_id, tabelalar):
        img = _foto_indir(foto_id)
        if img is None:
            return {k: {"durum": "foto_alinamadi"} for k, _ in tabelalar}
        cikti = {}
        for k, kutu in tabelalar:
            if (kutu[2] - kutu[0]) * img.width < MIN_KUTU_PX:
                cikti[k] = {"durum": "cok_kucuk"}
                continue
            kirp = _kirp(img, kutu)
            yol = os.path.join(KARE_KLASOR, f"{k}.jpg")
            kirp.save(yol, quality=85)
            cikti[k] = {"durum": "tamam", **_oku(kirp, easy), "kare": os.path.relpath(yol, _KOKIN)}
        return cikti

    bitti = 0
    with ThreadPoolExecutor(ESZAMANLI_INDIRME) as hav:
        isler = [hav.submit(isle, fid, t) for fid, t in foto_tabela.items()]
        for fut in as_completed(isler):
            try:
                r = fut.result()
            except Exception as e:
                print(f"  hata {e}", flush=True)
                continue
            sonuc.update(r)
            bitti += 1
            if bitti % 100 == 0:
                with open(SONUC_YOL, "w", encoding="utf-8") as f:
                    json.dump(sonuc, f, ensure_ascii=False)
                print(f"  {bitti}/{len(foto_tabela)} fotoğraf", flush=True)
    with open(SONUC_YOL, "w", encoding="utf-8") as f:
        json.dump(sonuc, f, ensure_ascii=False)
    okunan = [v for v in sonuc.values() if v.get("metin")]
    print(f"\n{len(sonuc)} tabela işlendi, {len(okunan)} tanesinde metin okundu")


if __name__ == "__main__":
    main()
