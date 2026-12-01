# -*- coding: utf-8 -*-
# SUNUCU MODELİYLE TABELA OKUMA (2026-11-23) — envanter-tabela (önbellekli sistem istemi), 4 eşzamanlı istek.
# 2026-12-01: varsayılan model model_ayar.MODEL_AD_OKUMA (30B; sistem istemi istekte gönderilir), en fazla 2
# eşzamanlı; eski önbellekli envanter-tabela yalnız --model=envanter-tabela ile. Kayıtta "model" alanı.
# Çıktı AYRI dosyaya: <ilçe klasörü>/dukkan_okuma_sunucu.json (Claude'un doğruladığı dukkan_okuma.json'a DOKUNMAZ).
# Eski filtreler: dukkan_oku._dukkan_degil (ilan, kampanya, konut, ürün reklamı, menü, trafik levhası) okuma
# anında uygulanır -> "dukkanlar" (kalan) + "elenen"; ATM / marka / akaryakıt riski dukkan_teyit.py aşamasında.
# KORUMA (ortak sunucu): son 20 isteğin medyanı > 20 sn, art arda 5 hata ya da toplam 20 hata -> DURUR, nedenini yazar.
# Kaldığı yerden sürer.
#   python tabela_sunucu_oku.py [--paralel=4] [--limit=N]
import base64
import io
import json
import os
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

K = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, K)
import dukkan_oku as d                 # noqa: E402
import tabela_sunucu_model as tm       # noqa: E402

import model_ayar as ma               # noqa: E402
PARALEL = ma.eszamanli(next((a.split("=")[1] for a in sys.argv if a.startswith("--paralel=")), 2))   # en fazla 2
MODEL = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--model=")), ma.MODEL_30B)   # sunucu okuma yolu 30B (ayrı iş)
LIMIT = next((int(a.split("=")[1]) for a in sys.argv if a.startswith("--limit=")), None)
CIKTI = os.path.join(d.KLASOR, "dukkan_okuma_sunucu.json")
MEDYAN_ESIK, ARDISIK_HATA, TOPLAM_HATA = 20.0, 5, 20


def _goruntu(kirp):
    from PIL import Image
    im = Image.open(os.path.join(d.KLASOR, kirp)).convert("RGB")
    if im.width < 640:
        im = im.resize((640, round(im.height * 640 / im.width)), Image.LANCZOS)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=90)
    return base64.b64encode(b.getvalue()).decode()


def _ayristir(metin):
    import re
    try:
        c = json.loads(metin)
    except ValueError:
        m = re.search(r"\{.*\}", metin, re.S)
        c = json.loads(m.group(0)) if m else {}
    out = []
    for x in c.get("dukkanlar") or []:
        if isinstance(x, dict) and (x.get("ad") or x.get("metin")):
            out.append({"ad": str(x.get("ad") or "")[:80], "metin": str(x.get("metin") or "")[:300],
                        "kesik": bool(x.get("kesik"))})
    return out


def tek(kirp):
    t = time.time()
    cevap, olcu = tm.oku(_goruntu(kirp), MODEL)
    kalan, elenen = [], []
    for x in _ayristir(cevap):
        a = " ".join(d._norm(x["ad"] or x["metin"]))
        (elenen if (not a or d._dukkan_degil(a, x["metin"])) else kalan).append(x)
    return {"dukkanlar": kalan, "elenen": elenen, "sure": round(time.time() - t, 2),
            "istem_token": olcu.get("prompt_eval_count"), "model": MODEL}


def main():
    yer = d._oku_json(os.path.join(d.KLASOR, "dukkan_yerleri.json"))
    sonuc = d._oku_json(CIKTI)
    isler = [(y, k) for y, v in yer.items() for k in v["kirpintilar"] if k not in sonuc][:LIMIT]
    d.tur_sunucu_kontrol(tm.SUNUCU, MODEL, len(isler))
    print(f"{MODEL} @ sunucu · {PARALEL} eşzamanlı · {len(isler)} kırpıntı (önceden {len(sonuc)})", flush=True)
    kilit, sureler, durum = threading.Lock(), [], {"ardisik": 0, "hata": 0, "dur": None}
    t0, bitti = time.time(), 0

    def kaydet():
        with kilit:
            d._yaz_json(CIKTI, sonuc)
    with ThreadPoolExecutor(PARALEL) as hav:
        bekleyen = {}
        it = iter(isler)
        for _ in range(PARALEL):                                   # her an en fazla PARALEL istek sunucuda
            y, k = next(it, (None, None))
            if k:
                bekleyen[hav.submit(tek, k)] = (y, k)
        while bekleyen:
            fut = next(as_completed(bekleyen))
            y, k = bekleyen.pop(fut)
            try:
                r = fut.result()
                r["yer"] = y
                with kilit:
                    sonuc[k] = r
                sureler.append(r["sure"])
                durum["ardisik"] = 0
                bitti += 1
            except Exception as e:
                durum["ardisik"] += 1
                durum["hata"] += 1
                print(f"  HATA {k}: {type(e).__name__} {str(e)[:120]}", flush=True)
            son = sureler[-20:]
            if len(son) >= 10 and statistics.median(son) > MEDYAN_ESIK:
                durum["dur"] = f"sunucu yavaşladı: son 20 isteğin medyanı {statistics.median(son):.1f} sn"
            elif durum["ardisik"] >= ARDISIK_HATA:
                durum["dur"] = f"art arda {durum['ardisik']} hata"
            elif durum["hata"] >= TOPLAM_HATA:
                durum["dur"] = f"toplam {durum['hata']} hata"
            if durum["dur"]:
                print("DURDURULDU:", durum["dur"], flush=True)
                for f in bekleyen:
                    f.cancel()
                break
            y2, k2 = next(it, (None, None))
            if k2:
                bekleyen[hav.submit(tek, k2)] = (y2, k2)
            if bitti and bitti % 100 == 0:
                kaydet()
                gecen = time.time() - t0
                print(f"  {bitti}/{len(isler)} · {bitti / gecen:.2f} kırpıntı/sn · medyan "
                      f"{statistics.median(son):.1f} sn · hata {durum['hata']} · kalan ~"
                      f"{(len(isler) - bitti) / max(bitti / gecen, 1e-6) / 60:.0f} dk", flush=True)
    kaydet()
    n_d = sum(len(v["dukkanlar"]) for v in sonuc.values())
    n_e = sum(len(v["elenen"]) for v in sonuc.values())
    print(f"{'DURDU' if durum['dur'] else 'BITTI'} · okunan kırpıntı {len(sonuc)} · dükkân adı {n_d} · "
          f"filtrenin elediği {n_e} · hata {durum['hata']} · {(time.time() - t0) / 60:.1f} dk", flush=True)


if __name__ == "__main__":
    main()
