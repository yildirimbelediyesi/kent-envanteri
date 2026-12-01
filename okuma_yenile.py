# -*- coding: utf-8 -*-
# OKUMA YENİLEME 30B (2026-12-01, "her şey 30B" Adım B) — eski 8B okumaları model_ayar.MODEL_AD_OKUMA (30B) ile
# ORTAK SUNUCUDA yeniden okur. Canlı dosyalara DOKUNMAZ: sonuçlar ara klasöre (<ilçe>/_yenileme_30b/) yazılır,
# her 10 istekte kaydedilir, kaldığı yerden sürer. Canlıya geçiş ayrı ve açık komutla (`takas`): eski dosya
# <ilçe>/_onceki/<zaman>/ altına kopyalanır (silinmez), yalnız 8B kayıtlar değişir; claude_goz, envanter-tabela,
# claude_ek ve diğer kayıtlara dokunulmaz. Claude hattı (claude_*.json) yeniden üretilmez.
# Ortak sunucu kuralı: sıralı TEK istek (≤ 2 eşzamanlı sınırının altında), tek model, `ollama pull` yok, sunucu
# erişilemezse yerele düşülmez; > 30 istek ya da başka model yüklüyse --sunucu-onay (dukkan_oku.tur_sunucu_kontrol).
# DURUR: art arda 5 hata · ilk 10 istekte >= 3 boş içerik · son 20 isteğin medyanı > 45 sn.
#   python okuma_yenile.py oku --kaynak=dukkan|v2|sunucu [--limit=N] [--sunucu-onay]
#   python okuma_yenile.py durum
#   python okuma_yenile.py takas --kaynak=dukkan|v2|sunucu [--kismi]
import json
import os
import shutil
import statistics
import sys
import time

K = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, K)
import requests                        # noqa: E402

import dukkan_oku as d                 # noqa: E402
import model_ayar as ma                # noqa: E402

from dukkan_tur import ESKI_MODEL as ESKI_8B   # noqa: E402  tarihsel 8B etiketi (tek yerde; çağrı değil)
ARA = os.path.join(d.KLASOR, "_yenileme_30b")
KAYNAK = {"dukkan": "dukkan_okuma.json", "v2": "okuma_v2.json", "sunucu": "dukkan_okuma_sunucu.json"}
LIMIT = next((int(a.split("=", 1)[1]) for a in sys.argv if a.startswith("--limit=")), None)
SECIM = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--kaynak=")), "dukkan")
ARDISIK_HATA, BOS_ILK, MEDYAN_ESIK = 5, 3, 45.0

_asil_post, SON = requests.post, {}


def _post(*a, **k):
    """Ham cevabı ölç (içerik uzunluğu, done_reason): 'boş dönme' = içerik "" (düşünen modelde bütçe yetmedi)."""
    SON.clear()
    r = _asil_post(*a, **k)
    try:
        j = r.json()
        SON.update(icerik=len(((j.get("message") or {}).get("content")) or ""), done_reason=j.get("done_reason"),
                   eval_count=j.get("eval_count"))
    except Exception:
        pass
    return r


requests.post = _post


def hedefler(kaynak, canli):
    """Yeniden okunacak anahtarlar: dukkan -> yalnız 8B kayıtlar; v2 / sunucu -> hepsi (model alanı yok/eski)."""
    if kaynak == "dukkan":
        return [k for k, v in canli.items() if v.get("model") == ESKI_8B]
    return [k for k, v in canli.items() if v.get("model") != ma.MODEL_30B]


def sor(kaynak, k, eski):
    if kaynak == "dukkan":
        return {"yer": eski.get("yer"), "dukkanlar": d._sor(k), "model": d.MODEL}
    if kaynak == "v2":
        import okuma_v2
        return okuma_v2.sor(k)
    import tabela_sunucu_oku as ts
    r = ts.tek(k)
    r["yer"] = eski.get("yer")
    return r


def oku():
    if d.SUNUCU or d.MODEL != ma.MODEL_30B:
        sys.exit(f"model {d.MODEL}: yenileme (Adım B, ERTELENDİ) yalnız 30B ile; ad okuma 8B'ye döndü. Bilinçli deneme: "
                 f"MODEL_AD_OKUMA={ma.MODEL_30B} ortam değişkeni ve kullanıcı onayı")
    canli = d._oku_json(os.path.join(d.KLASOR, KAYNAK[SECIM]))
    os.makedirs(ARA, exist_ok=True)
    yol, gunluk = os.path.join(ARA, KAYNAK[SECIM]), os.path.join(ARA, f"gunluk_{SECIM}.jsonl")
    yeni = d._oku_json(yol)
    isler = [k for k in hedefler(SECIM, canli) if k not in yeni][:LIMIT]
    d.tur_sunucu_kontrol(d.OLLAMA, d.MODEL, len(isler))
    print(f"{SECIM}: {d.MODEL} @ {d.OLLAMA} · {len(isler)} istek (sıralı tek) · önceden {len(yeni)}", flush=True)
    t0, ardisik, sureler, bos, dur = time.time(), 0, [], 0, None
    with open(gunluk, "a", encoding="utf-8") as g:
        for n, k in enumerate(isler, 1):
            t = time.time()
            satir = {"k": k, "zaman": time.strftime("%Y-%m-%dT%H:%M:%S")}
            try:
                r = sor(SECIM, k, canli[k])
                if SON.get("icerik", 1) != 0:          # BOŞ içerik (bütçe bitti) kayda geçmez: eski okumayı ezmesin,
                    yeni[k] = r                        # sürdürmede yeniden sorulur
                satir.update(sn=round(time.time() - t, 2), **SON,
                             okunan=len(r.get("dukkanlar") or r.get("yazilar") or []))
                sureler.append(satir["sn"])
                ardisik = 0
                bos += SON.get("icerik", 1) == 0
            except Exception as e:
                ardisik += 1
                satir.update(hata=f"{type(e).__name__} {str(e)[:150]}", sn=round(time.time() - t, 2))
                print("  hata:", satir["hata"], flush=True)
            g.write(json.dumps(satir, ensure_ascii=False) + "\n")
            g.flush()
            if n % 10 == 0 or n == len(isler):
                d._yaz_json(yol, yeni)
                print(f"  {n}/{len(isler)} · {(time.time() - t0) / n:.1f} sn/istek · boş {bos}", flush=True)
            if ardisik >= ARDISIK_HATA:
                dur = f"art arda {ardisik} hata"
            elif n <= 10 and bos >= BOS_ILK:
                dur = f"ilk {n} istekte {bos} BOŞ içerik"
            elif len(sureler) >= 20 and statistics.median(sureler[-20:]) > MEDYAN_ESIK:
                dur = f"sunucu yavaş: son 20 medyan {statistics.median(sureler[-20:]):.1f} sn"
            if dur:
                break
    d._yaz_json(yol, yeni)
    print(f"{'DURDU: ' + dur if dur else 'BITTI'} · {SECIM} ara dosya {len(yeni)} kayıt · {(time.time() - t0) / 60:.1f} dk",
          flush=True)
    if dur:
        sys.exit(4)


def durum():
    for s, ad in KAYNAK.items():
        canli = d._oku_json(os.path.join(d.KLASOR, ad))
        h = hedefler(s, canli)
        yeni = d._oku_json(os.path.join(ARA, ad))
        print(f"{s:7s} canlı {len(canli):5d} · yenilenecek {len(h):5d} · ara dosyada {sum(k in yeni for k in h):5d}")


def takas():
    """Ara dosyayı canlıya geçir: eski canlı <ilçe>/_onceki/<zaman>/ altına kopyalanır; yalnız hedef kayıtlar değişir."""
    ad = KAYNAK[SECIM]
    canli_yol = os.path.join(d.KLASOR, ad)
    canli, yeni = d._oku_json(canli_yol), d._oku_json(os.path.join(ARA, ad))
    h = hedefler(SECIM, canli)
    eksik = [k for k in h if k not in yeni]
    if eksik and "--kismi" not in sys.argv:
        sys.exit(f"{len(eksik)}/{len(h)} kayıt henüz okunmadı; önce `oku` bitsin (ya da bilerek --kismi)")
    hedef = os.path.join(d.KLASOR, "_onceki", time.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(hedef, exist_ok=True)
    shutil.copy2(canli_yol, os.path.join(hedef, ad))
    cikti = dict(canli)
    for k in h:
        if k in yeni:
            cikti[k] = yeni[k]
    d._yaz_json(canli_yol, cikti)
    print(f"{ad}: {sum(k in yeni for k in h)} kayıt 30B ile değişti; dokunulmayan {len(canli) - len(h)}; "
          f"eski dosya {hedef}")


if __name__ == "__main__":
    komut = next((a for a in sys.argv[1:] if not a.startswith("--")), "durum")
    {"oku": oku, "durum": durum, "takas": takas}[komut]()
