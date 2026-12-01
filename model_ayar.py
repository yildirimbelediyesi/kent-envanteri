# -*- coding: utf-8 -*-
# TEK MODEL AYAR NOKTASI (2026-12-01, kullanıcı kararı "her şey 30B")
# --------------------------------------------------------------------
# Görüntü/dil modeli adları YALNIZ burada yazılır; çağıran dosyalar buradan okur:
#   ad okuma   : dukkan_oku.MODEL (+ okuma_v2, kova_yerel aynı sunucu adresini kullanır), tabela_sunucu_oku
#   tür        : dukkan_tur, tur_cephe (dukkan_oku.TUR_MODEL_30B)
#   kova       : kova_yerel
#   yol        : yol_durumu (yerel çağrı yolu DEĞİŞMEDİ: canlı değil), arac/yolo_hakem_ai
#   web / LLM  : app.LLM_MODEL (LLM_SAGLAYICI=ollama), isletme_hat (görüntü okuma), kova_dogrula
# 8B (qwen3-vl:8b-instruct, qwen3-vl-8b) artık kullanılmaz. Tek model: qwen3-vl:30b, ORTAK SUNUCUDA.
#
# Ortak sunucu (desktop-gsmrabl) kuralı: tek model, en fazla ESZAMANLI_UST eşzamanlı istek, `ollama pull` YOK,
# sunucu erişilemezse yerele DÜŞÜLMEZ (açık hata). Toplu iş (> ONAY_ESIK istek) ya da sunucuda başka model
# yüklüyse yalnız kullanıcı onayıyla (--sunucu-onay / TUR_SUNUCU_ONAY=1): dukkan_oku.tur_sunucu_kontrol.
#
# Ortam değişkeniyle geçersiz kılma (yalnız bilinçli deneme için): MODEL_AD_OKUMA, MODEL_TUR (eski: TUR_MODEL,
# TUR_CEPHE_MODEL), MODEL_KOVA, MODEL_YOL, MODEL_SUNUCU.
import os

MODEL_30B = "qwen3-vl:30b"

MODEL_AD_OKUMA = os.getenv("MODEL_AD_OKUMA", MODEL_30B)
MODEL_TUR = os.getenv("MODEL_TUR", MODEL_30B)
MODEL_KOVA = os.getenv("MODEL_KOVA", MODEL_30B)
MODEL_YOL = os.getenv("MODEL_YOL", MODEL_30B)
MODEL_LLM = MODEL_30B            # app.LLM_MODEL varsayılanı (LLM_SAGLAYICI=ollama); .env OLLAMA_MODEL geçersiz kılabilir

# BİLİNÇLİ İSTİSNA (docs/DIZIN.md): isletme_hat "ai" adımı YALNIZ METİNDEN tür sorar (görüntü yok) ve önbelleği
# (_mly_onbellek/isletme_tur.json) model adına bağlıdır: değiştirmek tüm cevapları yeniden sordurur. Envanter
# hattının (dükkân/kova) parçası değil. 30B'ye geçirmek kullanıcı kararıdır.
MODEL_ISLETME_METIN = "gemma3:27b"

SUNUCU = os.getenv("MODEL_SUNUCU", "https://desktop-gsmrabl.taild17752.ts.net:11434")
ESZAMANLI_UST = 2
ONAY_ESIK = 30


def dusunen_model(model):
    """qwen3-vl ailesinde 'instruct' olmayan etiketler düşünen sürümdür (geniş jeton bütçesi ister)."""
    m = (model or "").lower()
    return m.startswith("qwen3-vl") and "instruct" not in m


# AD OKUMA jeton bütçesi (2026-12-01, kullanıcı kararı 1): 1800 ad okumada 10 istekte 3 kez yetmedi
# (done_reason=length, içerik boş) -> 2800. Ad okuma çağrı yerleri (dukkan_oku._sor, okuma_v2.sor,
# tabela_sunucu_model.oku) bunu düşünen model tabanı olarak geçer; tür/kova 1800 tabanında kaldı.
AD_OKUMA_NUM_PREDICT = int(os.getenv("AD_OKUMA_NUM_PREDICT", "2800"))
DUSUNEN_NUM_PREDICT = 1800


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
