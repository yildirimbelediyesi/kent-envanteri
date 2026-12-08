# -*- coding: utf-8 -*-
# TEK MODEL AYAR NOKTASI (2026-12-01). KARAR REVİZYONU (2026-12-01): "her şey 30B" hedefi veriyle ÇÜRÜTÜLDÜ;
# AD OKUMA 8B'ye döndü (30B boş-hariç analizinde anlamlı fark yok, boş dönme %20-30, ~3x yavaş): _egitimd_okuma_8b_karar_*.md
# --------------------------------------------------------------------
# Görüntü/dil modeli adları YALNIZ burada yazılır; çağıran dosyalar buradan okur:
#   ad okuma   : dukkan_oku.MODEL (+ okuma_v2) = 8B, YEREL Ollama (ADRES_AD_OKUMA); kova ayrı: MODEL_KOVA = 30B, ortak sunucu
#   tür        : dukkan_tur, tur_cephe (dukkan_oku.TUR_MODEL_30B)
#   kova       : kova_yerel
#   yol        : (kaldırıldı 2026-12-08), arac/yolo_hakem_ai
#   web / LLM  : app.LLM_MODEL (LLM_SAGLAYICI=ollama), isletme_hat (görüntü okuma), kova_dogrula
# Ad okumada 8B (qwen3-vl:8b-instruct, yerel); tür / kova / yol / LLM: qwen3-vl:30b, ORTAK SUNUCUDA.
#
# Ortak sunucu (desktop-gsmrabl) kuralı: tek model, en fazla ESZAMANLI_UST eşzamanlı istek, `ollama pull` YOK,
# sunucu erişilemezse yerele DÜŞÜLMEZ (açık hata). Toplu iş (> ONAY_ESIK istek) ya da sunucuda başka model
# yüklüyse yalnız kullanıcı onayıyla (--sunucu-onay / TUR_SUNUCU_ONAY=1): dukkan_oku.tur_sunucu_kontrol.
#
# Ortam değişkeniyle geçersiz kılma (yalnız bilinçli deneme için): MODEL_AD_OKUMA, MODEL_TUR (eski: TUR_MODEL,
# TUR_CEPHE_MODEL), MODEL_KOVA, MODEL_YOL, MODEL_SUNUCU.
import os

MODEL_30B = "qwen3-vl:30b"
MODEL_8B = "qwen3-vl:8b-instruct"      # ad okuma (yerel Ollama); 8B "instruct": düşünmez, boş dönme yok

MODEL_AD_OKUMA = os.getenv("MODEL_AD_OKUMA", MODEL_8B)
MODEL_TUR = os.getenv("MODEL_TUR", MODEL_30B)
MODEL_KOVA = os.getenv("MODEL_KOVA", MODEL_30B)
MODEL_YOL = os.getenv("MODEL_YOL", MODEL_30B)
MODEL_LLM = MODEL_30B            # app.LLM_MODEL varsayılanı (LLM_SAGLAYICI=ollama); .env OLLAMA_MODEL geçersiz kılabilir

# BİLİNÇLİ İSTİSNA (docs/DIZIN.md): isletme_hat "ai" adımı YALNIZ METİNDEN tür sorar (görüntü yok) ve önbelleği
# (_mly_onbellek/isletme_tur.json) model adına bağlıdır: değiştirmek tüm cevapları yeniden sordurur. Envanter
# hattının (dükkân/kova) parçası değil. 30B'ye geçirmek kullanıcı kararıdır.
MODEL_ISLETME_METIN = "gemma3:27b"

SUNUCU = os.getenv("MODEL_SUNUCU", "https://desktop-gsmrabl.taild17752.ts.net:11434")
OLLAMA_YEREL = "http://127.0.0.1:11434"
ESZAMANLI_UST = 2
ONAY_ESIK = 30


def dusunen_model(model):
    """qwen3-vl ailesinde 'instruct' olmayan etiketler düşünen sürümdür (geniş jeton bütçesi ister)."""
    m = (model or "").lower()
    return m.startswith("qwen3-vl") and "instruct" not in m


DUSUNEN_NUM_PREDICT = 1800
# AD OKUMA jeton bütçesi: 8B (instruct) için gönderilen eski değerler aynen (dukkan_oku 800, okuma_v2 700); bu sabit
# YALNIZ ad okuma 30B'ye ayarlanırsa (MODEL_AD_OKUMA=qwen3-vl:30b, deneme) düşünen model tabanıdır. 2800 denemesi
# (2026-12-01) boş dönmeyi çözmedi: 2800'de 2/10, 3200'de 3/10 boş -> 8B'ye dönüldü; varsayılan eski 1800.
AD_OKUMA_NUM_PREDICT = int(os.getenv("AD_OKUMA_NUM_PREDICT", str(DUSUNEN_NUM_PREDICT)))

# Ad okuma adresi: 8B (düşünmeyen) YEREL Ollama; düşünen (30B) yalnız ortak sunucuda. OKUMA_SUNUCU ile geçersiz kılınır.
ADRES_AD_OKUMA = os.getenv("OKUMA_SUNUCU", SUNUCU if dusunen_model(MODEL_AD_OKUMA) else OLLAMA_YEREL)
ADRES_KOVA = SUNUCU          # kova 30B: ortak sunucu (ad okuma yerele döndü; kova ona bağlı DEĞİL)


def secenek(model, num_predict, num_ctx=4096, *, dusunen_predict=DUSUNEN_NUM_PREDICT, **ek):
    """Ollama options. Düşünen modelde (30B) num_ctx >= 8192 ve num_predict >= dusunen_predict (varsayılan 1800):
    think:false yok sayılır, düşünme jetonları bütçeden yenir; küçük bütçeyle içerik BOŞ döner (2026-11-27
    ölçümü). Diğerlerinde aynen."""
    o = {"temperature": 0, "num_ctx": num_ctx, "num_predict": num_predict, **ek}
    if dusunen_model(model):
        o["num_ctx"], o["num_predict"] = max(num_ctx, 8192), max(num_predict, dusunen_predict)
    return o


def eszamanli(istenen):
    """Ortak sunucuya giden eşzamanlı istek sayısı: en fazla ESZAMANLI_UST."""
    return max(1, min(int(istenen), ESZAMANLI_UST))


# --------------------------------------------------------------------
# HAIKU (harici API, Anthropic Claude Haiku) — 2026-12-02, tasarım: _egitim/haiku_entegrasyon_tasarim_20261202.md
# ÜÇÜNCÜ SİNYAL: yalnız 30B'nin "belirsiz" bıraktığı dükkân türü / kova kararları için. Sinyal OKUMA varsayılan AÇIK (2026-12-08, aşağıya bak); API çağrısı kapılı.
# "Sıfır Claude" iddiası Haiku canlı zincire girerse GEÇERSİZdir; raporda "harici API (Anthropic Claude Haiku)".
# Fiyat (DOĞRULA): 100K altı istekte girdi $0.10/MTok, çıktı $0.50/MTok.
MODEL_HAIKU = "claude-haiku-5-5"
ADRES_HAIKU = None               # Anthropic SDK varsayılan adresi; base_url verilmez, ortam değişkeniyle DEĞİŞMEZ
# 2026-12-08 (KULLANICI KARARI): Haiku sinyallerinin OKUNMASI KALICI AÇIK (varsayılan True; ortam değişkeni gerekmez).
# Kapatmak için HAIKU_ACIK=0. Bu bayrak YALNIZ çıktı hattının hazır sinyal dosyalarını okumasını belirler; API ÇAĞRISI
# yapmaz: çağrı yine açık bayrak (--haiku --gercek), anahtar, onay ve bütçe tavanları ister (haiku_sinyal.calistir).
HAIKU_ACIK = True


def haiku_acik(env=None):
    env = os.environ if env is None else env
    v = str(env.get("HAIKU_ACIK", "")).strip()
    return False if v == "0" else True if v == "1" else HAIKU_ACIK


HAIKU_NUM_PREDICT = 512          # max_tokens
HAIKU_ESZAMANLI = 2
HAIKU_ONAY_ESIK = 30             # bu sayıdan fazla istek için --haiku-onay
HAIKU_ISTEK_TAVAN = 200          # tek çalıştırmada en fazla istek
HAIKU_TOPLAM_TAVAN = 1500        # birikimli (tüm çalıştırmalar) en fazla istek
HAIKU_ORAN_UST = 0.25            # hedef küme / toplam kayıt oranı bunu aşarsa iş başlamaz (tahmin)
HAIKU_TOKEN_TAVAN = 3_000_000      # K8: toplam Haiku jetonu (girdi+çıktı), kümülatif; aşılamaz; tavan istek tavanlarından ÖNCE gelir
HAIKU_TOKEN_UYARI = 2_700_000      # %90'da uyarı
HAIKU_GUVEN_ESIK = 0.6
HAIKU_FIYAT_GIRDI, HAIKU_FIYAT_CIKTI = 0.10, 0.50    # $/MTok (DOĞRULA, ölçülmedi)


def eszamanli_haiku(istenen):
    """Haiku'ya giden eşzamanlı istek sayısı: en fazla HAIKU_ESZAMANLI."""
    return max(1, min(int(istenen), HAIKU_ESZAMANLI))


def haiku_adres():
    """HAIKU_BASE_URL (ortam ya da .env; kullanıcının AÇIKÇA verdiği adres). Yoksa None -> SDK varsayılan adresi.
    ANTHROPIC_BASE_URL'e ASLA düşülmez. Yalnız https:// (yerel deneme için http://localhost / 127.0.0.1) kabul edilir, değilse ValueError."""
    haiku_anahtar()            # .env'i yükler
    u = (os.environ.get("HAIKU_BASE_URL") or "").strip().rstrip("/")
    if not u:
        return None
    if not (u.startswith("https://") or u.startswith("http://localhost") or u.startswith("http://127.0.0.1")):
        raise ValueError("HAIKU_BASE_URL https:// ile başlamalı")
    return u


def haiku_model():
    """HAIKU_MODEL (ortam ya da .env); boşsa MODEL_HAIKU. Yalnız güvenli karakterler kabul edilir (ValueError)."""
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"), override=False)
    except Exception:
        pass
    m = (os.environ.get("HAIKU_MODEL") or "").strip()
    if not m:
        return MODEL_HAIKU
    if not all(c.isalnum() or c in "-_.:/@" for c in m):
        raise ValueError("HAIKU_MODEL geçersiz karakter içeriyor")
    return m


def haiku_anahtar():
    """HAIKU_API_KEY (ortam ya da .env, çağrı anında; mevcut ortam ezilmez). Yoksa None -> Haiku devre dışı.
    ANTHROPIC_API_KEY'e ASLA düşülmez. Değer yazdırılmaz."""
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"), override=False)
    except Exception:
        pass
    a = (os.environ.get("HAIKU_API_KEY") or "").strip()
    return a or None
