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
#   python dukkan_oku.py yerler | oku [--limit=N] [--model=qwen3-vl:8b-instruct] | tekil | ozet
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
KLASOR = ilce_ayar.KLASOR
YER_YOL = os.path.join(KLASOR, "dukkan_yerleri.json")
OKUMA_YOL = os.path.join(KLASOR, "dukkan_okuma.json")
GEOJSON_YOL = os.path.join(KLASOR, "dukkanlar.geojson")
YER_M = 8.0
TEKIL_M = 50.0
KUCUK_PX = 80        # 2026-11-24: bu genişliğin altındaki tek kanıt -> 'kucuk_kirpinti' bayrağı (yalnız işaret, eleme yok)
OLLAMA = "http://127.0.0.1:11434"
MODEL = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--model=")), "qwen3-vl:8b-instruct")
# 2026-11-23 --sunucu: ortak sunucudaki önbellekli "envanter-tabela" modeli (tabela_sunucu_model.py). Sistem istemi
# ve ayarlar modelde gömülü -> istekte yalnız kısa cümle + görüntü gönderilir, ayar gönderilmez (önbellek bozulmasın).
SUNUCU = "--sunucu" in sys.argv
if SUNUCU:
    OLLAMA = os.getenv("OLLAMA_SUNUCU", "https://desktop-gsmrabl.taild17752.ts.net:11434")
    if not any(a.startswith("--model=") for a in sys.argv):
        MODEL = "envanter-tabela"
LIMIT = next((int(a.split("=", 1)[1]) for a in sys.argv if a.startswith("--limit=")), None)
MAHALLE = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--mahalle=")), None)   # yalnız bu mahalle
# OKUMA SÜRÜMÜ (2026-11-13): v2 = okuma_v2.py (kırpıntı + geniş görüntü, nesne + rol). Yıldırım'ın Claude'un
# kontrol ettiği listesi v1 okumalarına bağlı olduğu için orada varsayılan v1; yeni ilçe / GoPro'da v2.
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
                 "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 800},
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
    print(f"{MODEL}: {len(isler)} kırpıntı okunacak (tek tek, yerel)", flush=True)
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


def _norm(s):
    s = (s or "").replace("İ", "i").replace("I", "ı").lower().translate(str.maketrans("çğıöşüâî", "cgiosuai"))
    return re.sub(r"[^a-z0-9 ]", " ", re.sub(r"\[telefon\]", " ", s)).split()


# yalnız bu kelimelerden oluşan ad dükkân adı değildir (yer tutucu / slogan / genel ifade; 2026-11-12 gözle kontrol)
GENEL = set("isletme isletmesi adi magaza magazasi satis perakende toptan toptanci fiyatina fiyat acildik indirim "
            "kampanya kampanyasi firsat yeni sube buyuk mega dev super satici noktasi at en uygun ucuz yemek sal sarp esarp yazma bandan bandana fabrika bosaltiyoruz "
            "jant yenileme merkezi merkez mekanik ekspertiz eksper parti giris cikis otopark yetkili servis servisi tel telefon gsm www com tr ve "
            "urunleri urunler cesitleri hizmet hizmetleri kiralik satilik".split())


SEKTOR = set("otomotiv oto market marketi eczane eczanesi kuafor berber optik emlak insaat tekstil giyim mobilya "
             "konut konutlari sitesi sigorta sigortasi kirtasiye firin pastane pastanesi cafe kafe restoran lokanta "
             "lastik elektrik elektronik nalbur kasap sarkuteri bank banka bankasi turkiye kuyumcu ticaret ltd sti as "
             "tel cit orgu cam kapi celik mermer avm salonu dugun surucu kursu anaokulu okulu veteriner petrol "
             "plastik pvc spor sport muhendislik sandalye masa gida bufe kebap pide doner cicek hali perde "
             "teknoloji iletisim telekom blok apt apartmani".split())


# dükkân DEĞİL (2026-11-13 Mollaarap gözle kontrolü + kullanıcı kuralları): satılık/kiralık ilanı, konut adı,
# vitrin/dolap ürün reklamı, yalnız sayı
ILAN = re.compile(r"\b(satilik|kiralik|satili|kirali|devren|devredilik|komple bina)\b")
KONUT = {"ap", "apt", "sitesi", "apartmani", "apartman", "konutlari", "konutu", "rezidans", "residence"}
URUN_REKLAM = {"algida", "frutti", "frutm", "magnum", "coca", "cola", "pepsi", "ulker", "nestle", "carte", "golf",
               "panda", "marlboro", "parliament", "camel", "winston", "tuborg", "efes"}
# 2026-11-24 (Opus): liste yapılandırılabilir -> urun_marka.json. MARKA_LOGO: ad YALNIZ markadan oluşuyorsa
# ("GOODMAN", "BUDERUS") tabeladaki marka logosudur, dükkân adı değil.
MARKA_LOGO = set()
try:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "urun_marka.json"), encoding="utf-8") as _f:
        _um = json.load(_f)
    URUN_REKLAM |= set(_um.get("urun_reklam", []))
    MARKA_LOGO = set(_um.get("marka_logo", []))
except FileNotFoundError:
    pass


MENU = set("kokorec sirdan mumbar kofte pide lahmacun doner corba tost simit pogaca borek tahinli kebap durum "
           "tavuk pilic et balik kahvalti tatli pasta baklava kunefe dondurma cay kahve".split())


FIYAT = re.compile(r"\d[\d.,]*\s*(₺|tl\b|TL\b)|₺")


TRAFIK = re.compile(r"\b(park yapilmaz|park etmek yasak\w*|parketmek yasak\w*|girilmez|giris yok|cikis yok|"
                    r"tek yon|yol ver|okul gecidi|yaya gecidi|yasaktir|cekici ile cekilir|otopark yapilmaz)\b")
TRAFIK_TEK = {"dur", "stop", "yavas", "dikkat", "durak", "otopark", "park"}


def _dukkan_degil(anahtar, metin, urun_ok=False):
    # 2026-11-23: trafik / park levhası (ör. "PARK YAPILMAZ" sunucu modeliyle dükkân diye okundu)
    if TRAFIK.search(" ".join(_norm(metin)) + " " + anahtar) or anahtar in TRAFIK_TEK:
        return True
    t = set(anahtar.split())
    if set(_norm(metin)) & KONUT:                         # "AKYILDIZ" + metinde "KONUTLARI" -> konut tabelası
        return True
    if any(difflib.SequenceMatcher(None, w, x).ratio() >= 0.8 for w in t - {"kirik"}   # "KIRIK ÇATAL" ilan değil
           for x in ("kiralik", "satilik")):
        return True                                       # "KORALIK", "SATLIK": okuma hatalı ilan
    if t <= MENU | GENEL:                                 # yalnız menü satırı ("KOKOREÇ ŞİRDAN MUMBAR KÖFTE")
        return True
    return (bool(ILAN.search(" ".join(_norm(metin)))) or bool(t & KONUT) or _marka(anahtar, urun_ok)
            or anahtar.replace(" ", "").isdigit())


def _marka(anahtar, urun_ok=False):
    """Ürün reklamı / marka logosu adı mı (urun_marka.json). Şüpheli kuyruğu için ayrı tutulur."""
    t = set(anahtar.split())
    return bool(t) and ((bool(t & URUN_REKLAM) and not urun_ok) or t <= MARKA_LOGO | {"ve"})


def _ayni_kesin(a, b):
    """İki DOĞRULANMIŞ ad aynı dükkân mı (sıkı): yazım çok benzer (>=0.8) ya da kısa adın her ayırt edici kelimesi
    uzun adda aynen / baş-son parçası olarak geçiyor ("ELVA" ~ "ELVAN GROSS", "OĞDU" ~ "GÜNDOĞDU").
    "METRO SÜT" ~ "METRO SÜRÜCÜ KURSU" ve "SALON İPEK" ~ "SALON SPEL" AYNI DEĞİL."""
    if difflib.SequenceMatcher(None, a, b).ratio() >= 0.8:
        return True
    k, u = sorted((a, b), key=len)
    ok = [t for t in k.split() if t not in SEKTOR and t not in GENEL and len(t) >= 3]
    ou = [t for t in u.split() if t not in SEKTOR and t not in GENEL]
    # baş/son parçası: kısa parça uzun kelimenin en az %60'ı olmalı ("YASİ" ~ "DÜNYASI" aynı değil)
    return bool(ok) and all(any(t == w or (min(len(t), len(w)) >= 4 and min(len(t), len(w)) >= 0.6 * max(len(t), len(w))
                                           and (w.startswith(t) or w.endswith(t) or t.endswith(w)))
                                for w in ou)
                            for t in ok)


def _ayri_etiket(karar):
    """claude_karar '__ayri__' (2026-11-25, Opus): [[[kırpıntı...], [kırpıntı...], ...], ...] — her girişte
    kullanıcı/Claude'un AYRI dükkân olduğuna karar verdiği kırpıntı grupları (aynı sahibin yan yana iki cephesi:
    "ŞEHİTOĞULLARI YAPI MALZEMELERİ" / "ŞEHİTOĞULLARI YAPI"). Döner {kırpıntı: {(giriş, grup)}}."""
    et = {}
    for i, giris in enumerate(karar.get("__ayri__", [])):
        for j, grup in enumerate(giris):
            for k in grup:
                et.setdefault(k, set()).add((i, j))
    return et


def _ayri_mi(ea, eb):
    """İki kayıt/kümenin etiketleri aynı __ayri__ girişinin FARKLI gruplarında mı -> otomatik birleşmez.
    Yalnız açık __birlestir__ kararı bunu aşar (o adım bu denetimi yapmaz)."""
    return any(i == i2 and j != j2 for i, j in ea for i2, j2 in eb)


def _ayni(a, b):
    """Aynı dükkân mı: benzer ad ya da biri ötekinin kesik hali (baştan/sondan, >=5 harf)."""
    oa, ob = (" ".join(t for t in x.split() if t not in SEKTOR and t not in GENEL) for x in (a, b))
    if len(oa) >= 3 and len(ob) >= 3:                     # ayırt edici kısımlar karşılaştırılır (otomotiv vb. köprü olmaz)
        if difflib.SequenceMatcher(None, oa, ob).ratio() >= 0.8:
            return True
    elif difflib.SequenceMatcher(None, a, b).ratio() >= 0.9:
        return True
    k, u = sorted((a, b), key=len)
    ozel = [t for t in k.split() if len(t) >= 3 and t not in SEKTOR and t not in GENEL]
    return len(k) >= 5 and bool(ozel) and (u.endswith(k) or u.startswith(k) or (" " + k + " ") in (" " + u + " "))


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
    print(f"{MODEL} v2: {len(isler)} kırpıntı okunacak (kırpıntı + geniş görüntü)", flush=True)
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
    """Okunan dükkânları tek kayda indir: aynı yerde aynı ad bir kez; 30 m içinde aynı ad -> tek dükkân."""
    yer, okuma = _oku_json(YER_YOL), _oku_json(OKUMA_YOL)
    karar = _oku_json(os.path.join(KLASOR, "claude_karar.json"))   # Claude gözle kontrol: {kirp|ad: sil / ad}
    mahalle_ad = {" ".join(t for t in _norm(a) if t not in ("mahallesi", "mahellesi", "mehallesi"))   # yalnız
                  for a, _ in ilce_ayar.sinir()[1]}                                                     # mahalle adı
    goz = _oku_json(os.path.join(KLASOR, "claude_tur.json"))   # Claude geniş görüntü kararı (ad düzeltmesi burada)
    kayit, elenen = [], []
    AYRI = _ayri_etiket(karar)       # açık "ayrı dükkân" kararları: bu kümeler hiçbir otomatik adımda birleşmez
    for k, o in okuma.items():
        y = yer.get(o.get("yer") or "")
        if not y:
            continue
        for d in o["dukkanlar"]:
            kr = karar.get(k + "|" + (d["ad"] or d["metin"]))
            if not kr and FIYAT.search(d["ad"] or ""):         # karar, fiyatı temizlenmiş adla da yazılmış olabilir
                kr = karar.get(k + "|" + FIYAT.sub("", d["ad"]).strip(" -·"))
            if FIYAT.search(d["ad"] or ""):                # "OTO EKSPERTİZ 3.500₺": fiyat adın parçası değil
                d = {**d, "ad": FIYAT.sub("", d["ad"]).strip(" -·")}
            if kr and kr.get("sil"):
                continue
            # 2026-11-23 onay = ADI Claude yazdı (claude_ek ekleme ya da karar "ad" düzeltmesi). Karar "dogru"
            # dükkânın var olduğunu onaylar, okunan adın tam olduğunu değil ("ZLAR", "KURU") -> onay sayılmaz.
            onay = bool(d.get("claude_ek")) or bool(kr and kr.get("ad"))
            if kr and kr.get("ad"):
                d = {**d, "ad": kr["ad"], "metin": kr["ad"], "kesik": False}
            ad = " ".join(_norm(d["ad"] or d["metin"]))
            # 2026-11-24 (Opus) KÖK NEDEN: kısa/yarım Qwen okumaları ("YILDIRIM", "ERIKLI") yumuşak kurallarla (mahalle
            # adı, <3 harf, yalnız GENEL, marka) eleniyordu ve iz kalmıyordu. Şimdi: (a) adı Claude yazdıysa (onay)
            # yumuşak kurallar uygulanmaz — gözle görülen tabela kurala üstündür ("YILDIRIM" gerçekten tabela olabilir);
            # (b) onaysız okuma yine envantere GİRMEZ ama kırpıntısı hiçbir dükkâna kanıt olmazsa şüpheli kuyruğuna
            # (dukkan_supheli.json) yazılır. Sert kurallar (ilan, konut, trafik, menü) her durumda eler.
            yumusak = ("kisa" if len(ad) < 3 else "genel" if set(ad.split()) <= GENEL else
                       "mahalle_adi" if (ad in mahalle_ad or ad.replace(" ", "") in mahalle_ad) else
                       "urun_marka" if _marka(ad, urun_ok=onay and len(ad.split()) >= 3) else None)
            if len(ad.replace(" ", "")) < 2 or (yumusak == "urun_marka" and onay):   # Claude adı da marka olamaz
                continue
            if _dukkan_degil(ad, d["metin"] or "", urun_ok=onay and len(ad.split()) >= 3) and yumusak != "urun_marka":
                continue
            if yumusak and not onay:
                elenen.append({"kirp": k, "okuma": d["ad"] or d["metin"], "neden": yumusak, "yer": o["yer"],
                               "lat": y["lat"], "lon": y["lon"], "claude": "dogru" if kr else None})
                continue
            kayit.append({"ad": d["ad"] or d["metin"], "anahtar": ad, "metin": d["metin"], "kesik": d["kesik"],
                          "lat": y["lat"], "lon": y["lon"], "yer": o["yer"], "kirp": k, "onay": onay,
                          "ayri": set(AYRI.get(k, ()))})
    # kümeleme (union-find): 50 m içinde aynı/kesik ad -> tek dükkân (zincir halinde de birleşir)
    ana = list(range(len(kayit)))

    def bul(i):
        while ana[i] != i:
            ana[i] = ana[ana[i]]
            i = ana[i]
        return i
    for i, a in enumerate(kayit):
        for j in range(i + 1, len(kayit)):
            b = kayit[j]
            if abs(a["lat"] - b["lat"]) < 0.0006 and _m((a["lat"], a["lon"]), (b["lat"], b["lon"])) <= TEKIL_M                     and _ayni(a["anahtar"], b["anahtar"]) and not _ayri_mi(a["ayri"], b["ayri"]):
                ana[bul(i)] = bul(j)
    gruplar = {}
    for i, r in enumerate(kayit):
        gruplar.setdefault(bul(i), []).append(r)
    # 2026-11-23 KÖK NEDEN DÜZELTMESİ: zincirleme birleşme ("METRO SÜ" kesik okuması METRO SÜT ile METRO SÜRÜCÜ
    # KURSU'nu bağlıyordu) -> grupta adı açıkça farklı DOĞRULANMIŞ dükkânlar varsa grup bölünür; doğrulanmamış
    # okumalar en benzer doğrulanmış alt gruba katılır.
    bolunmus = []
    for g in gruplar.values():
        V = [r for r in g if r["onay"]]
        alt = []
        for v in V:
            hit = [a for a in alt if any(_ayni_kesin(v["anahtar"], w["anahtar"]) for w in a)
                   and not any(_ayri_mi(v["ayri"], w["ayri"]) for w in a)]
            for a in hit[1:]:                              # __ayri__: iki alt grup birbirine ayrı ise köprülenmez
                if any(_ayri_mi(x["ayri"], w["ayri"]) for x in hit[0] for w in a):
                    hit.remove(a)
            for a in hit[1:]:
                hit[0].extend(a)
                alt.remove(a)
            (hit[0].append(v) if hit else alt.append([v]))
        if not alt and not any(_ayri_mi(x["ayri"], z["ayri"]) for x in g for z in g):
            bolunmus.append(g)
            continue
        # doğrulanmamış okuma: doğrulanmış bir ada (sıkı ya da >=0.6 yazım benzerliği) uyuyorsa ona katılır;
        # hiçbirine uymuyorsa ("METRO SÜRÜCÜ KURSU" ~ doğrulanmış "METRO SÜT") ayrı dükkân olarak kalır
        artan = []
        for r in g:
            if r["onay"]:
                continue
            alt_tum = alt
            alt = [a for a in alt_tum if not any(_ayri_mi(r["ayri"], w["ayri"]) for w in a)]   # __ayri__
            puan = [(max(difflib.SequenceMatcher(None, r["anahtar"], w["anahtar"]).ratio() for w in a), a)
                    for a in alt if any(_ayni_kesin(r["anahtar"], w["anahtar"]) for w in a)
                    or max(difflib.SequenceMatcher(None, r["anahtar"], w["anahtar"]).ratio() for w in a) >= 0.6]
            # kısa / genel / doğrudan benzer okuma ("AKY", "YATAK", "KOPERATİF") ayrı dükkân sayılmaz
            ayirt = [t for t in r["anahtar"].split() if t not in SEKTOR and t not in GENEL and len(t) >= 3]
            if not puan and (len(r["anahtar"].replace(" ", "")) < 7 or not ayirt
                             or any(_ayni(r["anahtar"], w["anahtar"]) for a in alt for w in a)):
                puan = [(max(difflib.SequenceMatcher(None, r["anahtar"], w["anahtar"]).ratio() for w in a), a)
                        for a in alt]
            (max(puan, key=lambda t: t[0])[1].append(r) if puan else artan.append(r))
            alt = alt_tum
        bolunmus.extend(alt)
        while artan:                                  # artanlar kendi aralarında (_ayni) kümelenir
            k0 = [artan.pop(0)]
            for r in list(artan):
                if any(_ayni(r["anahtar"], x["anahtar"]) for x in k0) \
                        and not any(_ayri_mi(r["ayri"], x["ayri"]) for x in k0):
                    k0.append(r)
                    artan.remove(r)
            bolunmus.append(k0)
    birlesik = []
    for g in bolunmus:
        # temsilci ad: Claude'un doğruladığı adlar içinden kesik olmayan en uzun (en bilgili) ad; doğrulanmış yoksa
        # eskisi gibi en uzun okuma. (Oy sayısı kullanılmaz: kısa genel okumalar — "ECZANE" — öne geçiyordu.)
        en = max(g, key=lambda r: (r["onay"], not r["kesik"], len(r["anahtar"]), r["kirp"]))
        if en["onay"]:   # doğrulanmış kısa adı kelime kelime içeren daha uzun okuma ("LİNA" -> "LİNA DİZAYN MOBİLYA")
            tam = [r for r in g if not r["onay"] and len(r["anahtar"]) > len(en["anahtar"])
                   and all(any(w == t or w.startswith(t) for w in r["anahtar"].split())
                           for t in en["anahtar"].split())]                     # "PANTER AY" -> "PANTER AYAKKABI"
            if tam:
                en = max(tam, key=lambda r: len(r["anahtar"]))
        en = {**en, "kanit": sorted({r["kirp"] for r in g}), "_okumalar": sorted({r["anahtar"] for r in g}),
              "ayri": set().union(*(r["ayri"] for r in g))}
        en["lat"] = sum(r["lat"] for r in g) / len(g)                                   # konum: kanıtların ortası
        en["lon"] = sum(r["lon"] for r in g) / len(g)
        birlesik.append(en)
    # Claude gözle kontrolü: uzaktan görülen aynı dükkân (>50 m ayrık konum) -> tek kayıt
    for grup in karar.get("__birlestir__", []):
        G = set(grup)
        uyan = [b for b in birlesik if G & set(b["kanit"])]
        if len(uyan) < 2:
            continue
        en = max(uyan, key=lambda r: (not r["kesik"], len(r["kanit"]), len(r["anahtar"])))   # en çok kanıtlı ad
        # 2026-11-23: liste KIRPINTI adı tutar; aynı kırpıntıda başka dükkân tabelası da olabilir ("SALON İPEK" ->
        # "Akyüzler Mobilya" yutuluyordu) -> yalnız adı uyan kayıtlar birleşir
        def _uyar(b):        # aynı dükkânın farklı yazımı: benzer ad ya da ortak uzun kelime ("PERFORMANS", "SÜRÜCÜ")
            ortak = {t for t in b["anahtar"].split() if len(t) >= 5 and t not in GENEL} & set(en["anahtar"].split())
            return (_ayni(b["anahtar"], en["anahtar"]) or bool(ortak)
                    or difflib.SequenceMatcher(None, b["anahtar"], en["anahtar"]).ratio() >= 0.6)
        uyan = [b for b in uyan if b is en or _uyar(b)]
        for b in uyan:
            if b is not en:
                if os.getenv("TEKIL_IZ") and b.get("onay"): print("IZ birlestir:", b["ad"], "->", en["ad"])
                en["kanit"] = sorted(set(en["kanit"]) | set(b["kanit"]))
                en["_okumalar"] = sorted(set(en["_okumalar"]) | set(b["_okumalar"]))
                en["ayri"] = en["ayri"] | b["ayri"]
                birlesik.remove(b)
    # ayırt edici kelimesi olmayan parça ("OTOMOTİV", "UN SALONU"): 50 m içinde onu içeren tam ad varsa o dükkânın
    # kesik okumasıdır -> ayrı kayıt olmaz, kanıtı tam ada eklenir
    def _parca(x):
        # 2026-11-18: "OPTİK AY OPTİK" -> "AY" 2 harfli ama ayırt edici; >=2 harf sayılır (GÖKBERK OPTİK'e katılıyordu)
        return not [t for t in x["anahtar"].split() if len(t) >= 2 and t not in SEKTOR and t not in GENEL]
    for x in sorted([b for b in birlesik if _parca(b) and not b["onay"]], key=lambda b: len(b["anahtar"])):
        tam = [b for b in birlesik if b is not x and not _parca(b) and _m((b["lat"], b["lon"]), (x["lat"], x["lon"])) <= TEKIL_M
               and (b["anahtar"].endswith(x["anahtar"]) or x["anahtar"].split()[-1] in b["anahtar"].split())
               and not _ayri_mi(b["ayri"], x["ayri"])]
        if tam:
            if os.getenv("TEKIL_IZ") and x.get("onay"): print("IZ parca:", x["ad"], "->", tam[0]["ad"])
            tam[0]["kanit"] = sorted(set(tam[0]["kanit"]) | set(x["kanit"]))
            tam[0]["_okumalar"] = sorted(set(tam[0]["_okumalar"]) | set(x["_okumalar"]))
            tam[0]["ayri"] = tam[0]["ayri"] | x["ayri"]
            birlesik.remove(x)
    # kesik parça (2026-11-13 çift kontrolü): 40 m içinde tam adın içinde geçen kısa ad ("Elit" ~ "ELİT ÇAMAŞIR",
    # "PetrolOfis" ~ "Petrol Ofisi") ya da çok benzer yazım ("DEKO" ~ "DEHO") -> en çok kanıtlı kayda katılır
    def _bitisik(x):
        return x["anahtar"].replace(" ", "")
    degisti = True
    while degisti:
        degisti = False
        for x in sorted(birlesik, key=lambda b: (len(b["kanit"]), len(b["anahtar"]))):
            kx = _bitisik(x)
            if len(kx) < 4:
                continue
            es = [b for b in birlesik if b is not x and abs(b["lat"] - x["lat"]) < 0.0005
                  and _m((b["lat"], b["lon"]), (x["lat"], x["lon"])) <= 40
                  and ((kx in _bitisik(b) and len(_bitisik(b)) > len(kx))
                       or difflib.SequenceMatcher(None, kx, _bitisik(b)).ratio() >= 0.85)]
            if x["onay"]:            # doğrulanmış ad yalnız gerçekten aynı / kesik okumasına katılır
                es = [b for b in es if _ayni_kesin(kx, _bitisik(b)) or _ayni_kesin(x["anahtar"], b["anahtar"])]
            es = [b for b in es if not _ayri_mi(x["ayri"], b["ayri"])]          # __ayri__ kararı (2026-11-25)
            if es:
                hedef = max(es, key=lambda b: (b["onay"], len(b["kanit"]), len(b["anahtar"])))
                if x["onay"] and not hedef["onay"]:      # doğrulanmamış kayıt doğrulanmış ada katılır, tersi değil
                    x, hedef = hedef, x
                if os.getenv("TEKIL_IZ") and x.get("onay"): print("IZ kesik:", x["ad"], "->", hedef["ad"])
                hedef["kanit"] = sorted(set(hedef["kanit"]) | set(x["kanit"]))
                hedef["_okumalar"] = sorted(set(hedef["_okumalar"]) | set(x["_okumalar"]))
                hedef["ayri"] = hedef["ayri"] | x["ayri"]
                birlesik.remove(x)
                degisti = True
                break
    _mukerrer_ve_bayrak(birlesik, kayit, elenen, goz)
    for b in birlesik:
        b.pop("ayri", None)
    with open(GEOJSON_YOL, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [b["lon"], b["lat"]]},
             "properties": {k: v for k, v in b.items() if k not in ("lat", "lon", "anahtar", "metin", "onay", "_okumalar")}}
            for b in birlesik]}, f, ensure_ascii=False)
    print(f"{len(kayit)} okunan dükkân -> {len(birlesik)} tekil dükkân "
          f"({len(kayit) - len(birlesik)} tekrar birleştirildi); kesik: {sum(b['kesik'] for b in birlesik)}")


_GOZ_DIZIN = {}


def goz_bul(goz, kanit, ad):
    """claude_tur.json kaydını bul. Anahtar kanit[0]|ORİJİNAL ad'dır; birleşme sonrası kanit[0] kayabilir ->
    kanıt kırpıntılarının herhangi birinde, okunan ad ya da düzeltilmiş ad bu adla aynı olan kayıt da kabul edilir."""
    r = goz.get(kanit[0] + "|" + ad)
    if r is not None:
        return r
    if id(goz) not in _GOZ_DIZIN:
        dz = {}
        for k, v in goz.items():
            if "|" in k and isinstance(v, dict):
                kp, a0 = k.split("|", 1)
                dz.setdefault(kp, []).append((" ".join(_norm(a0)), " ".join(_norm(v.get("ad") or "")), v))
        _GOZ_DIZIN[id(goz)] = (goz, dz)
    dz = _GOZ_DIZIN[id(goz)][1]
    a = " ".join(_norm(ad))
    for k in kanit:
        for a0, a1, v in dz.get(k, []):
            if a and (a0 == a or a1 == a):
                return v
    return None


def _mukerrer_ve_bayrak(birlesik, kayit, elenen, goz):
    """2026-11-24 (Opus). (1) Mükerrer önleme: Claude'un claude_tur.json ad düzeltmesi tekil'den SONRA (envanter_cikti)
    uygulanıyordu; düzeltilen ad yakındaki başka kaydın adıyla aynı olunca envanterde çift kalıyordu ("iD Bayan" ->
    "İDEAL BAYAN KUAFÖRÜ" + 30 m'deki "IDEAL"). Burada ETKİN ad (düzeltme varsa o) ile 30 m + _ayni (envanter_kontrol
    D2 ile aynı ölçüt) ya da 50 m + _ayni_kesin olan kayıtlar birleşir. Kazanan: dükkân-dışı türü olmayan, Claude
    düzeltmeli/onaylı, çok kanıtlı kayıt; kazananın kanit[0]'ı ve konumu korunur (claude_tur anahtarı bozulmasın).
    İki ayrı Claude adı yalnız sıkı benzerlikte birleşir, yoksa 'mukerrer_aday' bayrağı alır.
    (2) Şüpheli bayrağı ('supheli' listesi; teyit adımı gözle bakılmamış kaydı 'supheli' yapar):
       okuma_farki  — aynı dükkânda ayırt edici kelimesi farklı okumalar ("ÇEYZA" / "ÇEYZU")
       kismi_okuma  — biri ötekinin parçası ("ECZANE" / "ZÜMRÜTEVLER ECZANE")
       ayni_tabela  — aynı kırpıntıda benzer iki ayrı ad ("KARADENİZ OTO LASTİK" / "KANGALAN OTO LASTİK")
    (3) Şüpheli kuyruğu dukkan_supheli.json (ham okuma içerir -> yalnız iç dosya, çıktıya girmez)."""
    import isletme_hat as h

    def etkin(b):
        g = goz_bul(goz, b["kanit"], b["ad"]) or {}
        return " ".join(_norm(g.get("ad") or b["ad"])), g

    def puan(b):
        a, g = etkin(b)
        return (g.get("tur") not in h.DUKKAN_DEGIL, bool(g.get("ad")) or b["onay"], len(b["kanit"]), len(a))
    def kapsar(k, u):            # k'nin kelimeleri u'nun baş/son kelimeleri ("ideal" ~ "ideal bayan kuaforu")
        tk, tu = k.split(), u.split()
        n = len(tk)
        return n < len(tu) and (tu[:n] == tk or tu[-n:] == tk) and \
            any(len(t) >= 4 and t not in SEKTOR and t not in GENEL for t in tk)
    # Ölçüt bilerek SIKI (ilk denemede _ayni/_ayni_kesin ile 64 birleşme oldu; "PRENS KUAFÖR"~"PEKİN KUAFÖR",
    # "KARDELEN BAYAN KUAFÖRÜ"~"İDEAL BAYAN KUAFÖRÜ" gibi ayrı dükkânlar yutuluyordu): etkin ad AYNI (<=50 m) ya da
    # biri ötekinin baş/son kelimeleri (<=50 m) -> birleşir; yalnız benzer (D2 _ayni, <=30 m) -> 'mukerrer_aday'.
    birlestirilen, aday = [], []
    degisti = True
    while degisti:
        degisti = False
        E = [(b, *etkin(b)) for b in birlesik]
        for i, (a, ea, ga) in enumerate(E):
            for b, eb, gb in E[i + 1:]:
                if abs(a["lat"] - b["lat"]) > 0.0006 or len(ea) < 3 or len(eb) < 3:
                    continue
                m = _m((a["lat"], a["lon"]), (b["lat"], b["lon"]))
                if m > TEKIL_M:
                    continue
                ayni = ea.replace(" ", "") == eb.replace(" ", "") or (m <= TEKIL_M and (kapsar(ea, eb) or kapsar(eb, ea)))
                if _ayri_mi(a.get("ayri", ()), b.get("ayri", ())):
                    continue     # __ayri__: ayrı olduğuna karar verilmiş; birleşmez, mükerrer adayı da sayılmaz
                if not ayni:
                    if m <= 30 and _ayni(ea, eb) and (a, b) not in aday:
                        aday.append((a, b))
                    continue
                w, x = (a, b) if puan(a) >= puan(b) else (b, a)
                w["kanit"] = w["kanit"][:1] + sorted((set(w["kanit"]) | set(x["kanit"])) - {w["kanit"][0]})
                w["_okumalar"] = sorted(set(w["_okumalar"]) | set(x["_okumalar"]))
                w["ayri"] = w.get("ayri", set()) | x.get("ayri", set())
                birlestirilen.append(f"{x['ad']} ({etkin(x)[0]}) -> {w['ad']} ({etkin(w)[0]}) {round(m)} m")
                birlesik.remove(x)
                degisti = True
                break
            if degisti:
                break
    # şüpheli bayrakları
    for b in birlesik:
        b["supheli"] = []
    for a, b in aday:
        for x in (a, b):
            if x in birlesik and "mukerrer_aday" not in x["supheli"]:
                x["supheli"].append("mukerrer_aday")

    def ayirt(s):
        return " ".join(t for t in s.split() if t not in SEKTOR and t not in GENEL)
    for b in birlesik:
        if b["onay"] or goz_bul(goz, b["kanit"], b["ad"]) is not None:
            continue                       # adı Claude yazdı/gördü: okuma farkı kararı verilmiş
        ok = [o for o in b["_okumalar"] if o != b["anahtar"]]
        if not ok:
            continue
        ab = ayirt(b["anahtar"])
        if any(ayirt(o) and ayirt(o) != ab and ayirt(o) not in ab and ab not in ayirt(o) for o in ok):
            b["supheli"].append("okuma_farki")
        else:
            b["supheli"].append("kismi_okuma")
    # 2026-11-24: yalnız küçük kırpıntıyla (<KUCUK_PX genişlik) kanıtlanan, gözle bakılmamış kayıt -> bayrak.
    # Ölçüm (claude_karar): <60 px okumaların %71'i, 60-80 px %54'ü sonradan silindi/düzeltildi; >=140 px %41.
    # kirp_net/<ad> (doğal çözünürlük) varsa onun genişliği / ölçek değil, kendisi sayılır (okuma o görüntüden yapılır).
    from PIL import Image
    for b in birlesik:
        if b["onay"] or goz_bul(goz, b["kanit"], b["ad"]) is not None:
            continue
        gen = 0
        for k in b["kanit"]:
            for yol in (os.path.join(KLASOR, "kirp_net", os.path.basename(k)), os.path.join(KLASOR, k)):
                if os.path.exists(yol):
                    try:
                        with Image.open(yol) as im:
                            gen = max(gen, im.width)
                    except OSError:
                        pass
                    break
        if 0 < gen < KUCUK_PX:
            b["supheli"].append("kucuk_kirpinti")
    sahip = {}
    for b in birlesik:
        for k in b["kanit"]:
            sahip.setdefault(k, []).append(b)
    for k, bs in sahip.items():
        for i, a in enumerate(bs):
            for b in bs[i + 1:]:
                if a["onay"] and b["onay"]:
                    continue
                # aynı sektör kuyruğu ("... OTO LASTİK") + ayırt edici kısımlar farklı ama benzer -> aynı tabela 2 okuma
                ta, tb = a["anahtar"].split(), b["anahtar"].split()
                xa, xb = ayirt(a["anahtar"]), ayirt(b["anahtar"])
                if len(ta) >= 2 and len(tb) >= 2 and ta[-1] == tb[-1] and ta[-1] in SEKTOR and xa and xb \
                        and xa != xb and difflib.SequenceMatcher(None, xa, xb).ratio() >= 0.4:
                    for x in (a, b):
                        if "ayni_tabela" not in x["supheli"]:
                            x["supheli"].append("ayni_tabela")
    # elenen ama mekânı olan kırpıntı: kırpıntısı hiçbir dükkâna kanıt değilse kuyruğa (envantere girmez)
    kanitli = set(sahip)
    yetim = [e for e in elenen if e["kirp"] not in kanitli]
    yetim_kirp = {}
    for e in yetim:
        yetim_kirp.setdefault(e["kirp"], []).append(e)
    for b in birlesik:
        if not b["supheli"]:
            del b["supheli"]
    _yaz_json(os.path.join(KLASOR, "dukkan_supheli.json"), {
        "_aciklama": "tekil() şüpheli kuyruğu (2026-11-24). elenen: yumuşak kuralla elenip kırpıntısı hiçbir dükkâna "
                     "kanıt olmayan okumalar (envanterde YOK; Claude gözle bakıp claude_karar.json'a {'ad':TAM AD} "
                     "ya da {'sil':true} yazmalı). bayrakli: envanterde olan ama okuma farkı/mükerrer adayı kayıtlar. "
                     "ipucu (Overture/OSM) yalnız yardımcıdır, karar kaynağı değildir. Ham okuma içerir: dışarı verilmez.",
        "elenen": [{"kirp": k, "okumalar": [{"okuma": e["okuma"], "neden": e["neden"], "claude": e["claude"]} for e in es],
                    "yer": es[0]["yer"], "lat": es[0]["lat"], "lon": es[0]["lon"]} for k, es in sorted(yetim_kirp.items())],
        "bayrakli": [{"ad": b["ad"], "kanit": b["kanit"], "neden": b["supheli"], "okumalar": b["_okumalar"],
                      "lat": b["lat"], "lon": b["lon"]} for b in birlesik if b.get("supheli")],
        "birlestirilen": birlestirilen})
    print(f"şüpheli kuyruğu: elenen-yetim kırpıntı {len(yetim_kirp)} · bayraklı kayıt "
          f"{sum(1 for b in birlesik if b.get('supheli'))} · ad-düzeltme sonrası birleşen {len(birlestirilen)} · "
          f"mükerrer adayı (iki ayrı Claude adı) {len(aday)}")


def ozet():
    yer, okuma = _oku_json(YER_YOL), _oku_json(OKUMA_YOL)
    bos = sum(1 for o in okuma.values() if not o["dukkanlar"])
    print(f"yer {len(yer)} · okunan kırpıntı {len(okuma)} · dükkânsız {bos} · "
          f"dükkân sayısı dağılımı {Counter(min(len(o['dukkanlar']), 4) for o in okuma.values())}")


if __name__ == "__main__":
    {"yerler": yerler, "oku": oku, "tekil": tekil, "ozet": ozet}[sys.argv[1] if len(sys.argv) > 1 else "ozet"]()
