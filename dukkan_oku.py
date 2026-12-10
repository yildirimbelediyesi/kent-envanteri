# -*- coding: utf-8 -*-
#
# DÜKKÂN YERİ OKUMA — SAM 3 (yildirim_v2) tabela tespitleri -> dükkân yerleri -> YEREL Qwen3-VL (Ollama)
# -----------------------------------------------------------------------------------------------------
# Kullanıcı (2026-11-12): tabela tespiti yalnız DÜKKÂNIN YERİNİ bulmak için; aynı yer haritada BİR KEZ;
# her şey SADECE kullanıcının makinesinde (ortak sunucu yok); Claude çıktıyı kontrol eder.
#
#   yerler : bitmiş dizilerin tabela nesneleri, dizi sınırı gözetmeden YER_M (8 m) içinde zincirlenir
#            (aynı dükkânı iki dizi görmüş olsa da tek yer). Her yer için temsilci kırpıntı: en çok
#            gözlemli + en büyük; yer YER_M'den genişse uzak uçtan ikinci kırpıntı.
#   oku    : her kırpıntı Ollama'daki Qwen3-VL'e "görünen TÜM dükkân tabelalarını listele" diye sorulur
#            (tek tek; toplu okuma uyduruyor — 2026-11-12 testi). Kırpıntıda dükkân tabelası kenardan
#            kesik mi ("kesik") de sorulur -> çerçeve kontrolü.
#   tekil  : aynı adlı dükkân 30 m içinde iki yerde çıktıysa tek kayda indirilir (haritada tekrar yok).
#
#   python dukkan_oku.py yerler | oku [--limit=N] [--sunucu-onay] [--model=<ad>] | tekil | ozet
# 2026-12-01: okuma modeli model_ayar.MODEL_AD_OKUMA = qwen3-vl:8b-instruct, YEREL Ollama ("her şey 30B" denendi, ad okumada geri alındı).
# Çıktı: _canli/yildirim_v2/dukkan_yerleri.json, dukkan_okuma.json, dukkanlar.geojson

import base64
import difflib
import glob
import io
import json
import math
import os
import re
import sys
import time
from collections import Counter, defaultdict

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import ilce_ayar  # noqa: E402  (ilçe: --ilce= --il=; varsayılan Yıldırım)
import model_ayar as ma  # noqa: E402  (TEK model ayar noktası)
KLASOR = ilce_ayar.KLASOR
YER_YOL = os.path.join(KLASOR, "dukkan_yerleri.json")
OKUMA_YOL = os.path.join(KLASOR, "dukkan_okuma.json")
GEOJSON_YOL = os.path.join(KLASOR, "dukkanlar.geojson")
YER_M = 8.0
TEKIL_M = 50.0
KUCUK_PX = 80        # 2026-11-24: bu genişliğin altındaki tek kanıt -> 'kucuk_kirpinti' bayrağı (yalnız işaret, eleme yok)
# 2026-12-01: ad okuma + okuma_v2 = 8B, YEREL Ollama (model_ayar.ADRES_AD_OKUMA). Düşünen model (30B) seçilirse
# adres otomatik ortak sunucu olur ve tur_sunucu_kontrol korumaları geçerlidir. Kova bu adrese BAĞLI DEĞİL (ma.ADRES_KOVA).
OLLAMA = ma.ADRES_AD_OKUMA
MODEL = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--model=")), ma.MODEL_AD_OKUMA)
# 2026-11-23 --sunucu: ortak sunucudaki önbellekli "envanter-tabela" modeli (tabela_sunucu_model.py; tabanı eski
# qwen3.8). 2026-12-01: yalnız --model=envanter-tabela ile AÇIKÇA seçilirse kısa istem yolu kullanılır; --sunucu
# bayrağı artık model seçmez (ad okuma varsayılanı yerel 8B).
SUNUCU = MODEL == "envanter-tabela"
if "--sunucu" in sys.argv:
    OLLAMA = os.getenv("OLLAMA_SUNUCU", ma.SUNUCU)
# 2026-11-27 (Opus): TÜR katmanı modeli (dukkan_tur.py + tur_cephe.py). Tabela OKUMA modeli (MODEL) değişmez.
# qwen3-vl:30b "düşünen" modeldir: think:false yok sayılır, düşünme jetonları num_predict bütçesinden yenir. 4096/120-400
# ile içerik BOŞ döner (hepsi "bilinmiyor"). Çalışan ayar: num_ctx 8192 + num_predict 1800 (~9.5 sn/istek, 8B'nin ~3 katı).
TUR_MODEL_30B = ma.MODEL_TUR
# 2026-11-27: TÜR katmanı varsayılan olarak ORTAK SUNUCUDA koşar (yerelde 30B yok). Ortak sunucuyu korumak için:
# sıralı TEK istek, tek model; 30'dan çok istek ve sunucuda başka model yüklüyse yalnız kullanıcı onayıyla
# (--sunucu-onay veya TUR_SUNUCU_ONAY=1). Sunucu erişilmezse sessizce yerele düşülmez; açık hata verilir.
TUR_SUNUCU = os.getenv("TUR_SUNUCU", ma.SUNUCU)
TUR_ONAY_ESIK = ma.ONAY_ESIK


def tur_sunucu_kontrol(host, model, is_sayisi):
    """Ortak sunucuya tür isteği atmadan önce: erişim, yüklü başka model ve toplu istek onayı. Sorun varsa çıkar (kod 3)."""
    if not is_sayisi or host.startswith(("http://127.", "http://localhost")):
        return
    import requests
    onay = "--sunucu-onay" in sys.argv or os.getenv("TUR_SUNUCU_ONAY") == "1"
    try:
        yuklu = [m.get("name", "") for m in requests.get(host + "/api/ps", timeout=15).json().get("models", [])]
    except Exception as e:
        sys.exit(f"TÜR SUNUCUSU ERİŞİLEMİYOR ({host}): {str(e)[:100]} — yerele düşülmedi. Sunucu açılınca aynı komutu yeniden çalıştırın "
                 "(kaldığı yerden sürer).")
    baska = [m for m in yuklu if m != model]
    if baska and not onay:
        sys.exit(f"ORTAK SUNUCUDA BAŞKA MODEL YÜKLÜ: {baska}. Tek-model kuralı: başkası kullanıyor olabilir; onaylıyorsanız "
                 "--sunucu-onay (ya da TUR_SUNUCU_ONAY=1) ile yeniden çalıştırın.")
    if is_sayisi > TUR_ONAY_ESIK and not onay:
        sys.exit(f"ORTAK SUNUCUYA {is_sayisi} istek gidecek (> {TUR_ONAY_ESIK}); kullanıcı onayı gerekir: --sunucu-onay "
                 "(ya da TUR_SUNUCU_ONAY=1) ile yeniden çalıştırın. Betikler sıralı tek istek atar.")


dusunen_model = ma.dusunen_model


def tur_secenek(model, num_predict, **ek):
    """Ollama options: düşünen modelde num_ctx 8192 / num_predict >= 1800; diğerlerinde eski değerler aynen."""
    return ma.secenek(model, num_predict, **ek)


LIMIT = next((int(a.split("=", 1)[1]) for a in sys.argv if a.startswith("--limit=")), None)
MAHALLE = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--mahalle=")), None)   # yalnız bu mahalle
# OKUMA SÜRÜMÜ (2026-11-13): v2 = okuma_v2.py (kırpıntı + geniş görüntü, nesne + rol). Yıldırım'ın Claude'un
# kontrol ettiği listesi v1 okumalarına bağlı olduğu için orada varsayılan v1; yeni ilçe / ek kaynakta v2.
SURUM = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--okuma=")),
             "v1" if ilce_ayar.VARSAYILAN else "v2")

ISTEM = ("Bu bir sokak fotoğrafı kırpıntısı. Görünen TÜM dükkân / işletme tabelalarını oku. Okunamayanı yazma, "
         "UYDURMA; emin olmadığın harfi atla. Trafik levhası, sokak adı, reklam panosu, afiş ve araç yazısı DÜKKÂN "
         "DEĞİLDİR, yazma. Direkte / çatıda / bina cephesini kaplayan reklam (başka yerdeki işletmenin reklamı), "
         "kamyon-tır-otobüs üstündeki yazı, slogan, vitrine yazılmış ürün adları, çok firmalı yön totemi, apartman "
         "adı ve belediye kuruluşu (BESAŞ, BUSKİ, BURULAŞ, BUSMEK, ET-BA) da DÜKKÂN DEĞİLDİR. Bir dükkân tabelası kırpıntının kenarından KESİLMİŞSE kesik=true.\n"
         "Sadece JSON dön: {\"dukkanlar\": [{\"ad\": \"işletme adı\", \"metin\": \"tabelada okunan tam yazı\", "
         "\"kesik\": false}]}")


def _oku_json(yol):
    if os.path.exists(yol):
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _yaz_json(yol, veri):
    with open(yol + ".tmp", "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=0)
    for deneme in range(10):                       # Windows: antivirüs / dizinleyici dosyayı kısa süre kilitler
        try:
            os.replace(yol + ".tmp", yol)
            return
        except PermissionError:
            time.sleep(1 + deneme)
    os.replace(yol + ".tmp", yol)


def _m(a, b):
    k = math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot((a[0] - b[0]) * 111320, (a[1] - b[1]) * 111320 * k)


def yerler():
    # 2026-11-12 kontrol: yerlerin %38'i Yıldırım DIŞINDAYDI (Osmangazi; 3 dizi tamamen dışarıda) ->
    # yalnız OSM ilçe sınırı (_mly_onbellek/osm_mahalleler.json) içindeki tabelalar alınır.
    from shapely.geometry import Point, shape
    ilce = ilce_ayar.sinir()[0]
    tabelalar, disarida = [], 0
    for f in sorted(glob.glob(os.path.join(KLASOR, "diziler", "*.json"))):
        for n in _oku_json(f).get("nesneler", []):
            if n["sinif"] == "tabela" and n.get("kirp") and os.path.exists(os.path.join(KLASOR, n["kirp"])):
                if not ilce.contains(Point(n["lon"], n["lat"])):
                    disarida += 1
                    continue
                tabelalar.append(n)
    print(f"ilçe dışında kalan tabela: {disarida} (alınmadı)")
    ust = list(range(len(tabelalar)))

    def bul(i):
        while ust[i] != i:
            ust[i] = ust[ust[i]]
            i = ust[i]
        return i
    hucre = defaultdict(list)
    for i, n in enumerate(tabelalar):
        hucre[(round(n["lat"] / 1e-4), round(n["lon"] / 1e-4))].append(i)
    for i, a in enumerate(tabelalar):
        hy, hx = round(a["lat"] / 1e-4), round(a["lon"] / 1e-4)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for j in hucre.get((hy + dy, hx + dx), []):
                    if j > i and _m((a["lat"], a["lon"]), (tabelalar[j]["lat"], tabelalar[j]["lon"])) <= YER_M:
                        ust[bul(i)] = bul(j)
    gruplar = defaultdict(list)
    for i, n in enumerate(tabelalar):
        gruplar[bul(i)].append(n)
    from PIL import Image
    out = {}
    for no, g in enumerate(gruplar.values()):
        def deger(n):
            with Image.open(os.path.join(KLASOR, n["kirp"])) as im:
                return (n.get("gozlem", 1), im.width * im.height)
        g.sort(key=deger, reverse=True)
        temsil = [g[0]["kirp"]]
        uzak = max(g, key=lambda n: _m((n["lat"], n["lon"]), (g[0]["lat"], g[0]["lon"])))
        if _m((uzak["lat"], uzak["lon"]), (g[0]["lat"], g[0]["lon"])) > YER_M:
            temsil.append(uzak["kirp"])
        out[f"Y{no:05d}"] = {"lat": round(sum(n["lat"] for n in g) / len(g), 7),
                             "lon": round(sum(n["lon"] for n in g) / len(g), 7),
                             "tabela_sayisi": len(g), "kirpintilar": temsil,
                             "dizi": sorted({n["kirp"].split("/")[1].split("_")[0] for n in g})}
    _yaz_json(YER_YOL, out)
    # yer numaraları her çalıştırmada yeniden verilir: önceki okumaları kırpıntı adıyla yeni yere bağla
    okuma, k2y = _oku_json(OKUMA_YOL), {k: y for y, v in out.items() for k in v["kirpintilar"]}
    for k, o in okuma.items():
        o["yer"] = k2y.get(k)                    # None = artık listede yok (ilçe dışı)
    _yaz_json(OKUMA_YOL, okuma)
    print(f"{len(tabelalar)} tabela -> {len(out)} dükkân yeri; ikinci kırpıntı: "
          f"{sum(len(v['kirpintilar']) > 1 for v in out.values())}")


def _sor(kirp):
    import requests
    from PIL import Image
    net = os.path.join(KLASOR, "kirp_net", os.path.basename(kirp))   # 2026-11-24: doğal çözünürlüklü kopya varsa onu oku
    im = Image.open(net if os.path.exists(net) else os.path.join(KLASOR, kirp)).convert("RGB")
    if im.width < 640:
        im = im.resize((640, round(im.height * 640 / im.width)), Image.LANCZOS)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=90)
    if SUNUCU:
        govde = {"model": MODEL, "stream": False, "format": "json", "think": False, "keep_alive": "15m",
                 "messages": [{"role": "user", "content": "Bu kırpıntıdaki dükkân tabelalarını oku.",
                               "images": [base64.b64encode(b.getvalue()).decode()]}]}
    else:
        govde = {"model": MODEL, "stream": False, "format": "json", "think": False,
                 "options": ma.secenek(MODEL, 800, dusunen_predict=ma.AD_OKUMA_NUM_PREDICT),
                 "messages": [{"role": "user", "content": ISTEM, "images": [base64.b64encode(b.getvalue()).decode()]}]}
    r = requests.post(OLLAMA + "/api/chat", json=govde, timeout=300)
    r.raise_for_status()
    metin = r.json()["message"]["content"]
    try:
        c = json.loads(metin)
    except ValueError:
        m = re.search(r"\{.*\}", metin, re.S)
        c = json.loads(m.group(0)) if m else {}
    d = [x for x in (c.get("dukkanlar") or []) if isinstance(x, dict) and (x.get("ad") or x.get("metin"))]
    return [{"ad": str(x.get("ad") or "")[:80], "metin": str(x.get("metin") or "")[:300],
             "kesik": bool(x.get("kesik"))} for x in d]


def oku():
    if SURUM == "v2":
        return oku_v2()
    yer, okuma = _oku_json(YER_YOL), _oku_json(OKUMA_YOL)
    isler = [(y, k) for y, v in yer.items() for k in v["kirpintilar"] if k not in okuma]
    if MAHALLE:
        from shapely.geometry import Point
        g = next(gg for a, gg in ilce_ayar.sinir()[1] if a.startswith(MAHALLE))
        isler = [(y, k) for y, k in isler if g.contains(Point(yer[y]["lon"], yer[y]["lat"]))]
    isler = isler[:LIMIT]
    tur_sunucu_kontrol(OLLAMA, MODEL, len(isler))
    print(f"{MODEL} @ {OLLAMA}: {len(isler)} kırpıntı okunacak (sıralı tek istek)", flush=True)
    t0, hata = time.time(), 0
    for n, (y, k) in enumerate(isler, 1):
        try:
            okuma[k] = {"yer": y, "dukkanlar": _sor(k), "model": MODEL}
            hata = 0
        except Exception as e:
            hata += 1
            print("  hata:", str(e)[:120], flush=True)
            if hata >= 5:
                break
        if n % 25 == 0 or n == len(isler):
            _yaz_json(OKUMA_YOL, okuma)
            print(f"  {n}/{len(isler)} · {(time.time() - t0) / n:.1f} sn/kırpıntı", flush=True)
    _yaz_json(OKUMA_YOL, okuma)


from dukkan_ad import *  # noqa: F401,F403,E402  (ad kuralları: dukkan_ad.py)


def oku_v2():
    """v2 okuma: önce geniş görüntüler (kirp_kaynak.genis, Mapillary), sonra okuma_v2.sor. Sonuç hem
    okuma_v2.json'a (ham) hem dukkan_okuma.json'a (karar sonrası adlar, tekil için) yazılır."""
    import okuma_v2 as v2
    yer, okuma, ham = _oku_json(YER_YOL), _oku_json(OKUMA_YOL), _oku_json(v2.SONUC_YOL)
    isler = [(y, k) for y, v in yer.items() for k in v["kirpintilar"] if k not in okuma]
    if MAHALLE:
        from shapely.geometry import Point
        g = next(gg for a, gg in ilce_ayar.sinir()[1] if a.startswith(MAHALLE))
        isler = [(y, k) for y, k in isler if g.contains(Point(yer[y]["lon"], yer[y]["lat"]))]
    isler = isler[:LIMIT]
    tur_sunucu_kontrol(OLLAMA, MODEL, sum(1 for _, k in isler if k not in ham))
    print(f"{MODEL} v2 @ {OLLAMA}: {len(isler)} kırpıntı okunacak (kırpıntı + geniş görüntü)", flush=True)
    t0, hata = time.time(), 0
    for n, (y, k) in enumerate(isler, 1):
        try:
            c = ham.get(k) or v2.sor(k)
            ham[k] = c
            okuma[k] = {"yer": y, "model": MODEL + " v2", "nesne": c["nesne"],
                        "dukkanlar": [{"ad": x["metin"], "metin": x["metin"], "kesik": x["kesik"]}
                                      for x in v2.karar(c)]}
            hata = 0
        except Exception as e:
            hata += 1
            print("  hata:", str(e)[:120], flush=True)
            if hata >= 5:
                break
        if n % 25 == 0 or n == len(isler):
            _yaz_json(OKUMA_YOL, okuma)
            _yaz_json(v2.SONUC_YOL, ham)
            print(f"  {n}/{len(isler)} · {(time.time() - t0) / n:.1f} sn/kırpıntı", flush=True)
    _yaz_json(OKUMA_YOL, okuma)
    _yaz_json(v2.SONUC_YOL, ham)


def tekil():
    """Okunan dükkânları tek kayda indir (kod dukkan_tekil.py'de; yollar çağrı anında bu modülden okunur)."""
    import dukkan_tekil
    return dukkan_tekil.tekil()


def ozet():
    yer, okuma = _oku_json(YER_YOL), _oku_json(OKUMA_YOL)
    bos = sum(1 for o in okuma.values() if not o["dukkanlar"])
    print(f"yer {len(yer)} · okunan kırpıntı {len(okuma)} · dükkânsız {bos} · "
          f"dükkân sayısı dağılımı {Counter(min(len(o['dukkanlar']), 4) for o in okuma.values())}")


if __name__ == "__main__":
    {"yerler": yerler, "oku": oku, "tekil": tekil, "ozet": ozet}[sys.argv[1] if len(sys.argv) > 1 else "ozet"]()
