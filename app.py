# -*- coding: utf-8 -*-
#
# Ruhsat <-> Sokak Goruntusu Denetim Backend'i
# -------------------------------------------------
# Gorev:
#   1) Kurumun ruhsat verisini (mock) tutmak.
#   2) /denetle ucundan frontend'den gelen Base64 panorama goruntusunu +
#      dukkan bilgisini alip YILDIRIM AI (vision) modeline gondermek.
#   3) LLM'den donen metni guvenli sekilde JSON'a cevirip frontend'e donmek.
#
# LLM = yildirim-ai-1.5v  (OpenAI-uyumlu /v1/chat/completions bicimi)
# Baska hicbir LLM saglayicisi cagrilmaz.
#
# Calisma:
#   pip install fastapi uvicorn requests python-dotenv
#   uvicorn app:app --host 127.0.0.1 --port 8000 --reload
#
# Ortam degiskenleri (.env okunur):
#   LLM_API_KEY   -> ZORUNLU. yildirim-ai-1.5v icin bearer token.
#   LLM_BASE_URL  -> varsayilan: https://llm.yildirimyapayzeka.org/v1
#   LLM_MODEL     -> varsayilan: yildirim-ai-1.5v

import base64
import json
import os
import re
import time
from urllib.parse import urlencode

import requests
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

try:  # .env varsa yukle (yoksa sessizce gec)
    from dotenv import load_dotenv
    # .env'i her zaman bu dosyanin yanindan bul (cwd ne olursa olsun — or. uvicorn
    # --app-dir ile farkli dizinden calistirildiginda bulunamamamali).
    _env_yol = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    load_dotenv(_env_yol)
    if not os.getenv("YAKIN_API_KEY"):
        load_dotenv()  # yedek: klasik cwd aramasi
except Exception:
    pass


# ─── Yapilandirma ───────────────────────────────────────────────────────────
# LLM_SAGLAYICI=yildirim (varsayilan) ya da ollama. Kullanici (2026-11-06): Yildirim AI anahtari gecersizken
# yedek olarak Ollama sunucusundaki qwen3-vl:30b (desktop-gsmrabl, Tailscale; OpenAI-uyumlu /v1).
LLM_SAGLAYICI = os.getenv("LLM_SAGLAYICI", "yildirim").strip().lower()
if LLM_SAGLAYICI == "ollama":
    # tek model ayar noktası (2026-12-01): model + ortak sunucu model_ayar'dan (modül adı eklemeden; karakterizasyon)
    LLM_BASE_URL = os.getenv("OLLAMA_BASE_URL", __import__("model_ayar").SUNUCU + "/v1").rstrip("/")
    LLM_MODEL = os.getenv("OLLAMA_MODEL", __import__("model_ayar").MODEL_LLM)
    LLM_API_KEY = os.getenv("OLLAMA_API_KEY", "ollama")
else:
    LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://llm.yildirimyapayzeka.org/v1").rstrip("/")
    LLM_MODEL = os.getenv("LLM_MODEL", "yildirim-ai-1.5v")
    LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_CHAT_URL = f"{LLM_BASE_URL}/chat/completions"

# ─── Yakın Kayıt / Adres API'si (kurumun gerçek verisi) ─────────────────────
# Anahtar SUNUCUDA kalir; tarayiciya inmez. Doküman: YAKIN-API-KULLANIM.md
#   - sadece GET, salt okunur
#   - IP kiriti: anahtar yalniz izinli adreslerden calisir (aksi 403)
#   - hiz siniri: 60/dk, 10.000/gun  -> bu yuzden TTL onbellegi var
YAKIN_BASE_URL = os.getenv(
    "YAKIN_BASE_URL", "https://api.yildirim.city/yakin/v1").rstrip("/")
YAKIN_API_KEY = os.getenv("YAKIN_API_KEY", "").strip()
YAKIN_TIMEOUT = float(os.getenv("YAKIN_TIMEOUT", "25"))
YAKIN_CACHE_TTL = float(os.getenv("YAKIN_CACHE_TTL", "300"))       # saniye
YAKIN_KATEGORI_TTL = float(os.getenv("YAKIN_KATEGORI_TTL", "3600"))  # nadir degisir

# /rpc/ruhsat_detay yanitinda FRONTEND'E ileteceğimiz alanlar (KVKK md.7:
# yalniz denetim icin gereken). vergi_no, vergi_daire, harc_tutar, sicil_id,
# adres_id, tasinmaz_id bilincli olarak disarida birakildi.
RUHSAT_DETAY_ALANLARI = (
    "ruhsat_id", "ruhsat_no", "yil", "ruhsat_tarihi", "basvuru_tarihi",
    "kapanis_tarihi", "durum", "aktif", "kapali", "faaliyet_adi",
    "faaliyet_detay", "kategori", "isletme_tur", "ruhsat_tip", "sinif",
    "mahalle", "adres", "unvan", "ad_soyad", "kullanim_alani",
    "kapali_alan", "acik_alan", "oda_sayisi", "yatak_sayisi", "motor_gucu",
)

_TR_HARF = {ord(k): v for k, v in {
    "İ": "i", "I": "i", "Ş": "s", "Ğ": "g", "Ü": "u", "Ö": "o", "Ç": "c",
    "ü": "u", "ı": "i", "ş": "s", "ğ": "g", "ö": "o", "ç": "c",
}.items()}


def _tr_kucult(metin) -> str:
    """Türkçe karakterleri sadeleştirerek büyük/küçük harf duyarsız eşleştirme."""
    return str(metin or "").translate(_TR_HARF).lower()


# anahtar -> (bitis_zamani, veri, yanit_basliklari)
_YAKIN_ONBELLEK: dict = {}


def _yakin_get_h(uc: str, parametreler: dict | None = None,
                 ttl: float | None = None):
    """/rpc/<uc> cagrisi yap; (veri_listesi, yanit_basliklari) dondur.
    Hatalarda anlasilir HTTPException firlatir (frontend ayni mesaji gorur)."""
    if not YAKIN_API_KEY:
        raise HTTPException(
            status_code=500,
            detail="YAKIN_API_KEY tanimli degil. .env icine YAKIN_API_KEY ekleyin.",
        )
    parametreler = {k: str(v) for k, v in (parametreler or {}).items()
                    if v not in (None, "")}
    anahtar = uc + "?" + urlencode(sorted(parametreler.items()))
    sure = YAKIN_CACHE_TTL if ttl is None else ttl
    simdi = time.monotonic()

    if sure > 0:
        onbellekte = _YAKIN_ONBELLEK.get(anahtar)
        if onbellekte and onbellekte[0] > simdi:
            return onbellekte[1], onbellekte[2]

    try:
        yanit = requests.get(
            f"{YAKIN_BASE_URL}/rpc/{uc}",
            params=parametreler,
            headers={"X-API-Key": YAKIN_API_KEY, "Accept": "application/json"},
            timeout=YAKIN_TIMEOUT,
        )
    except requests.RequestException as e:
        raise HTTPException(status_code=502,
                            detail=f"Yakin API'ye erisilemedi: {e}")

    if yanit.status_code == 401:
        raise HTTPException(401, "Yakin API: anahtar gecersiz (401).")
    if yanit.status_code == 403:
        raise HTTPException(
            403,
            "Yakin API: bu IP adresine kapali (403). Anahtar dogru olsa da "
            "izinli listede olmayan adres reddedilir. Akilli Sehir ve Kent "
            "Bilgi Sistemleri Mudurlugu'ne bildirin.",
        )
    if yanit.status_code == 429:
        raise HTTPException(429,
                            "Yakin API: hiz siniri asildi (429). 1 dakika bekleyin.")
    if yanit.status_code == 404:
        raise HTTPException(404,
                            "Yakin API: uc/parametre bulunamadi (404). Zorunlu "
                            "parametreleri kontrol edin (lon, lat).")
    if yanit.status_code != 200:
        raise HTTPException(502, f"Yakin API HTTP {yanit.status_code}: "
                                f"{yanit.text[:300]}")

    try:
        veri = yanit.json()
    except ValueError:
        raise HTTPException(502, "Yakin API JSON dondurmedi: "
                                 f"{yanit.text[:200]}")
    if not isinstance(veri, list):
        veri = [veri] if veri else []

    if sure > 0:
        if len(_YAKIN_ONBELLEK) > 400:      # kabaca sinir, bellek sismez
            _YAKIN_ONBELLEK.clear()
        _YAKIN_ONBELLEK[anahtar] = (simdi + sure, veri, dict(yanit.headers))
    return veri, dict(yanit.headers)


def _yakin_get(uc: str, parametreler: dict | None = None,
               ttl: float | None = None) -> list:
    veri, _ = _yakin_get_h(uc, parametreler, ttl)
    return veri


def _yakin_haklar(basliklar: dict) -> dict:
    """Kalan istek haklari (frontend'de gosterilir, hak yemez)."""
    return {
        "kalan_dk": basliklar.get("RateLimit-Remaining"),
        "kalan_gun": basliklar.get("X-RateLimit-Remaining-Day"),
    }


def _yakin_liste_norm(kayit: dict) -> dict:
    """/rpc/ruhsat_yakin kayitini frontend'in bekledigi sekle cevirir.
    Listede isim yok; tabela_adi gecici olarak faaliyet adidir, ayrintida guncellenir."""
    def _sayi(d, vars=0.0):
        try:
            return float(str(d).replace(",", ".").strip())
        except (TypeError, ValueError):
            return vars

    faaliyet = str(kayit.get("faaliyet_adi") or "")
    return {
        "ruhsat_id": str(kayit.get("ruhsat_id", "")),
        "ruhsat_no": str(kayit.get("ruhsat_no", "") or ""),
        "tabela_adi": faaliyet or "(kayit adi yok)",
        "isim_gecici": True,
        "faaliyet": faaliyet,
        "kategori": str(kayit.get("kategori") or ""),
        "isletme_tur": str(kayit.get("isletme_tur") or ""),
        "ruhsat_tip": str(kayit.get("ruhsat_tip") or ""),
        "sinif": str(kayit.get("sinif") or ""),
        "durum": str(kayit.get("durum") or ""),
        "aktif": bool(kayit.get("aktif")),
        "ruhsat_tarihi": str(kayit.get("ruhsat_tarihi") or ""),
        "mahalle": str(kayit.get("mahalle") or ""),
        "mesafe_m": kayit.get("mesafe_m"),
        "sahis": "",
        "adres": "",
        "boylam": _sayi(kayit.get("boylam")),
        "enlem": _sayi(kayit.get("enlem")),
        "yaw": 0.0,
        "pitch": 0.0,
    }


# ─── Ruhsat Verisi ───────────────────────────────────────────────────────────
# ONEMLI: Gercek ruhsat verisi artik disaridaki bir JSON dosyasindan okunur.
#   - Dosya yolu: .env icindeki RUHSAT_DOSYA (yoksa app.py yanindaki ruhsatlar.json)
#   - Dosya varsa -> o kullanilir. Yoksa/bozuksa -> asagidaki MOCK listeye duser.
#   - Dosyayi duzenledikten sonra sunucuyu yeniden baslatmana gerek yok:
#     /ruhsatlar her istekte dosyayi yeniden okur (tarayiciyi yenile yeter).
#
# JSON bicimi: ya dogrudan bir liste [ {...}, {...} ],
#              ya da {"ruhsatlar": [ {...}, {...} ]}.
# Her kayit icin zorunlu alanlar (frontend bunlari kullaniyor):
#   ruhsat_id, tabela_adi, faaliyet, boylam, enlem
# Opsiyonel: yaw, pitch, sahis, adres.
#
# Kolaylik: farkli adlarla yazabilirsin, otomatik eslenir:
#   boylam  <- boylam|longitude|lon|x
#   enlem   <- enlem|latitude|lat|y
#   tabela_adi <- tabela_adi|tabela|isim|ad|unvan
#   faaliyet<- faaliyet|faaliyet_turu|tur|is_kolu
#   ruhsat_id  <- ruhsat_id|id|no|sicil
# yaw/pitch verilmezse 0.0 varsayilir.

BOYLAM_ALIASES = ("boylam", "longitude", "lon", "x")
ENLEM_ALIASES = ("enlem", "latitude", "lat", "y")
TABELA_ALIASES = ("tabela_adi", "tabela", "isim", "ad", "unvan")
FAALIYET_ALIASES = ("faaliyet", "faaliyet_turu", "tur", "is_kolu")
ID_ALIASES = ("ruhsat_id", "id", "no", "sicil")


def _ilk_deger(kayit: dict, isimler):
    """Kayitta isimlerden hangisi varsa (bos olmayan) degerini dondurur."""
    for ad in isimler:
        if ad in kayit and kayit[ad] not in (None, ""):
            return kayit[ad]
    return None


def _norm_kayit(kayit: dict, sira_no: int) -> dict:
    """Serbest bicimli kayiti frontend'in bekledigi sabit sekle cevirir."""
    def _f(adlar, varsayilan=None):
        return _ilk_deger(kayit, adlar) or varsayilan

    def _sayi(deger):
        try:
            return float(str(deger).replace(",", ".").strip())
        except (TypeError, ValueError):
            return 0.0

    return {
        "ruhsat_id": str(_f(ID_ALIASES, f"R-{sira_no:04d}")),
        "tabela_adi": str(_f(TABELA_ALIASES, "(tabelasiz)")),
        "faaliyet": str(_f(FAALIYET_ALIASES, "")),
        "sahis": str(kayit.get("sahis", "") or ""),
        "adres": str(kayit.get("adres", "") or ""),
        "boylam": _sayi(_f(BOYLAM_ALIASES, 0.0)),
        "enlem": _sayi(_f(ENLEM_ALIASES, 0.0)),
        "yaw": _sayi(kayit.get("yaw", kayit.get("yon", 0.0))),
        "pitch": _sayi(kayit.get("pitch", 0.0)),
    }


# JSON dosyasi yoksa iskeleti dondurur (mock) — sistem hicbir zaman cokmez.
MOCK_RUHSATLAR = [
    {
        "ruhsat_id": "R-1001",
        "tabela_adi": "YILDIRIM FIRIN (MOCK)",
        "faaliyet": "Firin / Unlu Mamuller",
        "sahis": "Mehmet YILDIZ",
        "adres": "Gunes Mah. Fatih Cad. No:12",
        "boylam": 29.0885,
        "enlem": 40.1885,
        "yaw": 90.0,
        "pitch": 0.0,
    },
]


def _ruhsat_dosya_yolu() -> str:
    yol = os.getenv("RUHSAT_DOSYA", "").strip()
    if not yol:
        yol = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ruhsatlar.json")
    return yol


def ruhsatlari_oku() -> list:
    """ruhsatlar.json'i oku, normalize et. Dosya yoksa/bozuksa MOCK'a duser."""
    yol = _ruhsat_dosya_yolu()
    if not os.path.isfile(yol):
        return [_norm_kayit(k, i + 1) for i, k in enumerate(MOCK_RUHSATLAR)]
    try:
        with open(yol, "r", encoding="utf-8") as f:
            veri = json.load(f)
    except (OSError, ValueError) as e:
        print(f"[UYARI] ruhsat dosyasi okunamadi ({yol}): {e} — MOCK kullaniliyor.")
        return [_norm_kayit(k, i + 1) for i, k in enumerate(MOCK_RUHSATLAR)]

    # [{...}] ya da {"ruhsatlar":[{...}]} ya da {"kayitlar":[...]} destekle
    if isinstance(veri, dict):
        for anahtar in ("ruhsatlar", "kayitlar", "data", "items", "features"):
            if isinstance(veri.get(anahtar), list):
                veri = veri[anahtar]
                break
        else:
            veri = list(veri.values()) if veri else []
    if not isinstance(veri, list) or not veri:
        print(f"[UYARI] ruhsat dosyasi bos/gecersiz ({yol}) — MOCK kullaniliyor.")
        return [_norm_kayit(k, i + 1) for i, k in enumerate(MOCK_RUHSATLAR)]

    # WFS/GeoJSON tarzini da destekle: {"features":[{"properties":{...}}]}
    ham_liste = []
    for kayit in veri:
        if isinstance(kayit, dict) and isinstance(kayit.get("properties"), dict):
            ham_liste.append(kayit["properties"])
        elif isinstance(kayit, dict):
            ham_liste.append(kayit)
    return [_norm_kayit(k, i + 1) for i, k in enumerate(ham_liste)]


# ─── FastAPI ─────────────────────────────────────────────────────────────────
app = FastAPI(title="Yildirim Denetim", version="1.0.0")

# Frontend http://localhost:8080 (sun.js) uzerinden calisacak.
# sun.js /denetle isteklerini vekil olarak buraya iletirse CORS gerekmez;
# yine de dogrudan cagriya karsi genis bir izin veriyoruz.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class DenetimIstek(BaseModel):
    # Frontend'den gelen alanlar
    base64_gorsel: str            # "data:image/jpeg;base64,...." veya saf base64
    tabela_adi: str               # ruhsattaki tabela adi
    faaliyet: str                 # ruhsattaki faaliyet turu
    ruhsat_id: str | None = None  # (ops.) hangi ruhsat kaydi oldugu


class EnvanterIstek(BaseModel):
    # 360 taramadan gelen birden cok Base64 kare (ayri ayri LLM'e gonderilir)
    base64_gorseller: list[str]
    prompt: str | None = None     # (ops.) ozel prompt; bos ise standart envanter promptu


def _veri_url_uret(base64_gorsel: str) -> str:
    """Frontend'den saf base64 veya data: URL gelebilir; LLM'e her durumda
    tam bir data: URL gonderiyoruz."""
    g = base64_gorsel.strip()
    if g.startswith("data:"):
        return g
    # Saf base64 ise JPEG oldugunu varsayip one ekliyoruz.
    return f"data:image/jpeg;base64,{g}"


def _prompt_uret(tabela_adi: str, faaliyet: str) -> str:
    """Kullanicinin istediginin TAM olarak aynisi; sabitler yerlestirilir."""
    return (
        f"Tabelada ne yaziyor? Vitrinde ne var? Ruhsattaki [{tabela_adi}] ve "
        f"[{faaliyet}] ile uyumlu mu? Sadece JSON don: "
        f"{{'durum': 'UYUMLU/UYUMSUZ', 'gerekce': '...'}}"
    )


def _guvenli_json_ayristir(metin: str) -> dict:
    """LLM JSON disinda baska bir sey dondururse sistem cokmesin:
    ilk try -> dogrudan json.loads
    ikinci try -> regex ile ilk { ... } arasini al (icu icei dahil, DOTALL)
    olmazsa -> makul bir varsayilan dondur.
    NOT: Bazi modeller bos icerik (content: null) donebiliyor; metin burada
    asla None kalmamali, aksi halde asagidaki .upper() AttributeError atar."""
    if metin is None:
        return {"durum": "UYUMLU", "gerekce": "LLM bos icerik dondurdu."}
    if not isinstance(metin, str):
        metin = str(metin)
    # 1) direkt
    try:
        return json.loads(metin)
    except Exception:
        pass
    # 2) regex ile suslu parantez arasi
    try:
        eslesme = re.search(r"\{.*\}", metin, re.DOTALL)
        if eslesme:
            parca = eslesme.group(0)
            # Tek tirnak -> cift tirnak (bazi modeller tek tirnakli JSON doner)
            try:
                return json.loads(parca)
            except Exception:
                duzeltilmis = re.sub(r"'", '"', parca)
                return json.loads(duzeltilmis)
    except Exception:
        pass
    # 3) son care: metin icinde UYUMSUZ geciyorsa onu, degilse UYUMLU varsay
    durum = "UYUMSUZ" if "UYUMSUZ" in metin.upper() else "UYUMLU"
    return {
        "durum": durum,
        "gerekce": (metin.strip()[:500] or "LLM gecerli JSON dondurmedi."),
    }


def _yildirim_ai_goruntu(prompt: str, veri_url: str) -> str:
    """Yildirim AI vision modeline tek bir gorsel+metin mesaji gonderir,
    donen metni (assistant content) iade eder. Baska LLM yoktur."""
    if not LLM_API_KEY:
        raise HTTPException(
            status_code=500,
            detail="LLM_API_KEY tanimli degil. .env icine LLM_API_KEY ekleyin.",
        )

    govde = {
        "model": LLM_MODEL,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": veri_url}},
                ],
            }
        ],
        "temperature": 0,
        # yildirim-ai-1.5v bir reasoning modelidir: once reasoning_content,
        # sonra content uretir. Dusuk max_tokens'ta content bos donebilir,
        # bu yuzden emniyet payi birakilir.
        # qwen3-vl:30b (Ollama) de dusunur ve think:false'u yok sayar; 1500'de dusunme
        # bitmeden kesilip content bos donuyordu (2026-11-09 testi: 11-16 bin karakter dusunme).
        "max_tokens": 8000 if LLM_SAGLAYICI == "ollama" else 1500,
    }
    basliklar = {
        "Authorization": f"Bearer {LLM_API_KEY}",
        "Content-Type": "application/json",
    }
    try:
        yanit = requests.post(LLM_CHAT_URL, json=govde, headers=basliklar, timeout=120)
    except requests.RequestException as e:
        raise HTTPException(status_code=502, detail=f"LLM erisilemedi: {e}")

    if yanit.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"LLM HTTP {yanit.status_code}: {yanit.text[:500]}",
        )

    try:
        veri = yanit.json()
        icerik = veri["choices"][0]["message"]["content"]
    except (KeyError, IndexError, ValueError) as e:
        raise HTTPException(
            status_code=502,
            detail=f"LLM yaniti beklenen bicimde degil: {e} :: {yanit.text[:300]}",
        )
    return icerik


# Sokak/cevre envanteri icin standart prompt (kaldirim, cop, yol, tabela, diger).
ENVANTER_PROMPT = (
    "Bu bir sokağın 360 derece sokak-görüntüsü kareleridir (farklı yönlerden "
    "çekilmiş, ardışık kareler). Bir şehir/envanter analizi yap. Şunları ayrı "
    "ayrı ve olabildiğince sayısal olarak listele:\n"
    "1) Kaldırım: kaç yanda var, durumu (sağlam/bozuk), yaklaşık genişlik.\n"
    "2) Çöp / konteyner / çöp birikintisi: adet ve nerede.\n"
    "3) Yol yüzeyi: asfalt durumu, çukur, tamir/yama, şerit çizgisi.\n"
    "4) İşyeri/tabela: görünen her tabela adını yaz.\n"
    "5) Diğer: park eden araç adedi, ağaç, aydınlatma direği, durak, yaya "
    "geçidi, bank, çit vb.\n"
    "Görüntü net değilse 'net_degil' alanina true yaz ve sadece görebildiklerini "
    "raporla. Sadece JSON dön: "
    "{\"kaldirim\":\"...\",\"cop\":\"...\",\"yol\":\"...\","
    "\"tabelalar\":[\"...\"],\"diger\":\"...\",\"net_degil\":false,\"ozet\":\"...\"}"
)


def _yildirim_ai_coklu_goruntu(prompt: str, veri_url_listesi: list,
                               temperature: float = 0.0,
                               max_tokens: int = 1500) -> str:
    """Birden cok gorseli TEK mesajda (ayri ayri image_url olarak) Yildirim AI'a
    gonderir. Testte coklu-ayri-kare, birlestirilmis tek kareden daha iyi sonuc
    verdi. Baska LLM yoktur.
    temperature: konsensus (ensemble) icin turlar arasi degiskenlik lazimsa
    >0 verilir; 0 = deterministik."""
    if not LLM_API_KEY:
        raise HTTPException(
            status_code=500,
            detail="LLM_API_KEY tanimli degil. .env icine LLM_API_KEY ekleyin.",
        )
    icerik = [{"type": "text", "text": prompt}]
    for url in veri_url_listesi:
        icerik.append({"type": "image_url", "image_url": {"url": url}})

    govde = {
        "model": LLM_MODEL,
        "messages": [{"role": "user", "content": icerik}],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    basliklar = {
        "Authorization": f"Bearer {LLM_API_KEY}",
        "Content-Type": "application/json",
    }
    son_hata = "LLM hic yanit vermedi"
    # Bazi duraklarda model icerigi null/bos donebiliyor (ozellikle 8 buyuk gorselde).
    # Bu yuzden en fazla 3 kez dene; bos gelirse bir sonraki denemede max_tokens'i artir.
    for deneme in range(3):
        try:
            yanit = requests.post(LLM_CHAT_URL, json=govde, headers=basliklar, timeout=180)
        except requests.RequestException as e:
            son_hata = f"LLM erisilemedi: {e}"
            continue

        if yanit.status_code != 200:
            son_hata = f"LLM HTTP {yanit.status_code}: {yanit.text[:300]}"
            continue
        try:
            veri = yanit.json()
            secim = veri["choices"][0]
            icerik_metni = secim["message"]["content"]
            # Bazi modeller icerigi 'reasoning' alanina ya da parca parca koyar.
            if not icerik_metni:
                icerik_metni = secim["message"].get("reasoning_content") or ""
        except (KeyError, IndexError, ValueError, TypeError) as e:
            son_hata = f"LLM yaniti beklenen bicimde degil: {e} :: {yanit.text[:300]}"
            continue

        if isinstance(icerik_metni, str) and icerik_metni.strip():
            return icerik_metni

        son_hata = "LLM bos icerik dondurdu (content=null)"
        govde["max_tokens"] = int(govde.get("max_tokens", 1500) * 1.6)

    raise HTTPException(status_code=502, detail=f"{son_hata} ({len(veri_url_listesi)} gorsel, 3 deneme)")


# ─── Endpointler ─────────────────────────────────────────────────────────────
@app.get("/ruhsatlar")
def ruhsatlari_ver():
    """Frontend'in denetlenecek dukkanlari listelemesi icin.
    Her istekte ruhsatlar.json'i yeniden okur (dosyayi degistirdiginde
    sunucuyu yeniden baslatmadan tarayiciyi yenilemen yeter)."""
    liste = ruhsatlari_oku()
    return {"ruhsatlar": liste, "adet": len(liste), "kaynak": _ruhsat_dosya_yolu()}


@app.post("/denetle")
def denetle(istek: DenetimIstek):
    if not istek.base64_gorsel:
        raise HTTPException(status_code=400, detail="base64_gorsel bos.")

    # Base64'un gercekten cozulebildigini dogrula (bozuk veriyle LLM'e gitme).
    ham = istek.base64_gorsel.split(",", 1)[-1]
    try:
        base64.b64decode(ham, validate=False)
    except Exception:
        raise HTTPException(status_code=400, detail="base64_gorsel cozulemedi.")

    prompt = _prompt_uret(istek.tabela_adi, istek.faaliyet)
    veri_url = _veri_url_uret(istek.base64_gorsel)

    ham_metin = _yildirim_ai_goruntu(prompt, veri_url)
    sonuc = _guvenli_json_ayristir(ham_metin)

    return {
        "durum": sonuc.get("durum", "UYUMLU"),
        "gerekce": sonuc.get("gerekce", ""),
        "ham_llm_yanit": ham_metin,   # hata ayiklama icin
        "ruhsat_id": istek.ruhsat_id,
        "tabela_adi": istek.tabela_adi,
        "faaliyet": istek.faaliyet,
    }


@app.post("/envanter")
def envanter(istek: EnvanterIstek):
    """360 tarama karelerini ayri ayri LLM'e gonderip sokak/cevre envanteri
    cikarir (kaldirim, cop, yol, tabela, diger)."""
    if not istek.base64_gorseller:
        raise HTTPException(status_code=400, detail="base64_gorseller bos.")
    urls = [_veri_url_uret(g) for g in istek.base64_gorseller if g]
    if not urls:
        raise HTTPException(status_code=400, detail="gecerli kare yok.")
    prompt = istek.prompt or ENVANTER_PROMPT
    ham_metin = _yildirim_ai_coklu_goruntu(prompt, urls)
    sonuc = _guvenli_json_ayristir(ham_metin)
    return {
        "envanter": sonuc,
        "ham_llm_yanit": ham_metin,
        "kare_adedi": len(urls),
    }


class KareIstek(BaseModel):
    kareler: list[str]          # ["data:image/jpeg;base64,...", ...]
    etiket: str = "test"        # alt klasor adi


@app.post("/kaydet")
def kareleri_kaydet(istek: KareIstek):
    """Test araci: frontend'den gelen birden cok Base64 kareyi diske yazar.
    'tek birlestirilmis kare vs coklu kare' deneyi icin kullanilir."""
    import base64 as _b64
    klasor = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "test_kareler", re.sub(r"[^A-Za-z0-9_-]", "_", istek.etiket))
    os.makedirs(klasor, exist_ok=True)
    yazilan = []
    for i, kare in enumerate(istek.kareler):
        ham = kare.split(",", 1)[-1]
        try:
            ham_bytes = _b64.b64decode(ham, validate=False)
        except Exception:
            continue
        yol = os.path.join(klasor, f"kare_{i:02d}.jpg")
        with open(yol, "wb") as f:
            f.write(ham_bytes)
        yazilan.append({"yol": yol, "byte": len(ham_bytes)})
    return {"yazilan": yazilan, "klasor": klasor, "adet": len(yazilan)}


@app.get("/saglik")
def saglik():
    yol = _ruhsat_dosya_yolu()
    dosya_var = os.path.isfile(yol)
    liste = ruhsatlari_oku()
    return {
        "ok": True,
        "llm_model": LLM_MODEL,
        "llm_url": LLM_CHAT_URL,
        "anahtar_tanimli": bool(LLM_API_KEY),
        "ruhsat_kaynagi": "JSON dosya" if dosya_var else "MOCK (dosya yok)",
        "ruhsat_dosya": yol,
        "ruhsat_adet": len(liste),
        "yakin_api": {
            "kok": YAKIN_BASE_URL,
            "anahtar_tanimli": bool(YAKIN_API_KEY),
            "onbellek_ttl_sn": YAKIN_CACHE_TTL,
            "onbellek_kayit": len(_YAKIN_ONBELLEK),
        },
    }


# ─── Yakın API vekil uçları ──────────────────────────────────────────────────
# Tarayici bu uclari çağirir; anahtar burada, sunucuda eklenir.
# Not: bu uçlar LLM'e DOKUNMAZ, sadece kurum verisini getirir.

@app.get("/yakin/saglik")
def yakin_saglik():
    """Ucuz bir gerçek çağriyla erisimi dogrular (1 istek harcar).
    403 -> IP kiriti; 401 -> anahtar hatasi. Onbellek KULLANMAZ."""
    try:
        veri, basliklar = _yakin_get_h(
            "adres_yakin",
            {"lon": 29.1277, "lat": 40.2001, "yaricap_m": 1, "adet": 1},
            ttl=0,
        )
        return {"ok": True, "erisim": "ACIK", "ornek_kayit": len(veri),
                **_yakin_haklar(basliklar)}
    except HTTPException as e:
        return {"ok": False, "erisim": "KAPALI", "kod": e.status_code,
                "mesaj": e.detail}


@app.get("/yakin/ruhsatlar")
def yakin_ruhsatlar(lon: float, lat: float, kategori: str = "",
                    adet: int = 20):
    """Bir noktaya en yakin isyeri ruhsatlari (mesafe_m ile, yakindan uzağa)."""
    adet = max(1, min(int(adet), 100))          # API siniri: en fazla 100
    kayitlar, basliklar = _yakin_get_h(
        "ruhsat_yakin",
        {"lon": lon, "lat": lat, "kategori": kategori.strip(), "adet": adet},
    )
    liste = [_yakin_liste_norm(k) for k in kayitlar if isinstance(k, dict)]
    return {
        "ruhsatlar": liste,
        "adet": len(liste),
        "kaynak": "yakin-api /rpc/ruhsat_yakin",
        "lon": lon, "lat": lat, "kategori": kategori,
        "uyari": "Liste iptal/kapanmis ruhsatlari da icerir; 'aktif' alanina bakin.",
        **_yakin_haklar(basliklar),
    }


@app.get("/yakin/detay")
def yakin_ruhsat_detay(ruhsat_id: str):
    """Secilen ruhsatin ayrintisi. Kisisel alanlar KVKK süzgecinden gecer."""
    kayitlar = _yakin_get("ruhsat_detay", {"ruhsat_id": ruhsat_id})
    if not kayitlar:
        raise HTTPException(404, f"Ruhsat bulunamadi: {ruhsat_id}")
    ham = kayitlar[0] if isinstance(kayitlar[0], dict) else {}
    detay = {a: ham.get(a) for a in RUHSAT_DETAY_ALANLARI if a in ham}
    # Tabelada okunmasi beklenen ad: once unvan/isim, yoksa faaliyet.
    tabela = (str(detay.get("unvan") or "").strip()
              or str(detay.get("ad_soyad") or "").strip()
              or str(detay.get("faaliyet_adi") or ""))
    uyari = []
    if not detay.get("aktif"):
        uyari.append(f"Ruhsat aktif degil (durum: {detay.get('durum') or '?'}"
                     + (f", kapanis: {detay['kapanis_tarihi']}"
                        if detay.get("kapanis_tarihi") else "") + ")")
    if detay.get("kapali"):
        uyari.append("Isletme kapali kayitli.")
    return {
        "detay": detay,
        "tabela_adi": tabela,
        "isim_gecici": False,
        "uyari": uyari,
        "kaynak": "yakin-api /rpc/ruhsat_detay",
    }


@app.get("/yakin/adres")
def yakin_adres(lon: float, lat: float, yaricap_m: int = 50, adet: int = 5):
    """Noktaya en yakin kapi kayitlari — adres dogrulama icin.
    Bos donerse: 'bu noktada kayitli kapi yok' (yaricap icinde kapı yok)."""
    yaricap_m = max(1, min(int(yaricap_m), 250))
    adet = max(1, min(int(adet), 20))
    kayitlar, basliklar = _yakin_get_h(
        "adres_yakin", {"lon": lon, "lat": lat,
                        "yaricap_m": yaricap_m, "adet": adet})
    return {
        "adresler": kayitlar,
        "adet": len(kayitlar),
        "yaricap_m": yaricap_m,
        "yorum": ("Yaricap icinde kayitli kapi yok." if not kayitlar
                  else "mesafe_m < 30 ise eslesme guclu sayilir."),
        "kaynak": "yakin-api /rpc/adres_yakin",
        **_yakin_haklar(basliklar),
    }


@app.get("/yakin/parsel")
def yakin_parsel(lon: float, lat: float):
    """Noktanin uzerine dustugu parsel. Yol uzerindeyse bos doner."""
    kayitlar, basliklar = _yakin_get_h("parsel_nokta", {"lon": lon, "lat": lat})
    return {
        "parseller": kayitlar,
        "adet": len(kayitlar),
        "parsel": kayitlar[0] if kayitlar else None,
        "yorum": ("Nokta parsel uzerinde degil (yol/meydan olabilir)."
                  if not kayitlar else
                  "Birden çok satir varsa ilki (en kucuk yuzolcumlu) en ozguludur."),
        "kaynak": "yakin-api /rpc/parsel_nokta",
        **_yakin_haklar(basliklar),
    }


# ─── Sokak analizi (çöp kovası sayımı vb.) ─────────────────────────────────
# Ayrı modülde: sokak.py (Atlas WFS çekim noktaları + LLM sayım + konum tahmini)
try:
    import sokak as _sokak_mod
    app.include_router(_sokak_mod.router)
except Exception as _sokak_hata:             # noqa: BLE001
    print(f"[UYARI] sokak modulu yuklenemedi: {_sokak_hata}")


@app.get("/yakin/kategoriler")
def yakin_kategoriler(alan: str = "ruhsat", kolon: str = "",
                     q: str = "", limit: int = 300):
    """Gecerli kategori/deger listesi (or. faaliyet_adi dropdown'i).
    Sonuc buyuk (~2000 kayit) -> 1 saat onbellege alinir, sunucuda suzulur."""
    tum = _yakin_get("kategoriler", {"alan": alan}, ttl=YAKIN_KATEGORI_TTL)
    suzgec = _tr_kucult(q.strip())
    out = []
    for k in tum:
        if not isinstance(k, dict):
            continue
        if kolon and str(k.get("kolon", "")) != kolon:
            continue
        if suzgec and suzgec not in _tr_kucult(k.get("deger")):
            continue
        out.append(k)
    out.sort(key=lambda k: -(k.get("adet") or 0))
    return {
        "kategoriler": out[: max(1, min(int(limit), 2000))],
        "toplam_eslesen": len(out),
        "kolonlar": sorted({str(k.get("kolon")) for k in tum if isinstance(k, dict)}),
        "kaynak": "yakin-api /rpc/kategoriler (onbellekte 1 saat)",
    }
