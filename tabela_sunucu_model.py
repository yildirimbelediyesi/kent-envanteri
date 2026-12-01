# -*- coding: utf-8 -*-
# TABELA OKUMA — SUNUCUDA ÖNBELLEKLİ MODEL (2026-11-23)
# Ortak sunucuda (desktop-gsmrabl, Tailscale) qwen3.8 üzerine "envanter-tabela" tanımı: sabit SİSTEM istemi +
# ayarlar modele gömülür. Ollama her istekte aynı önekin (sistem istemi) KV önbelleğini yeniden kullanır ->
# her kırpıntıda yalnız görüntü + kısa kullanıcı cümlesi işlenir.
# ÖNEMLİ: num_ctx / ayarlar istek başına DEĞİŞTİRİLMEMELİ (değişirse model yeniden yüklenir, önbellek gider).
# Ortak sunucu kuralı: eşzamanlı en fazla 2 istek; tek model; yük yoksa bekleme süresi (keep_alive) kısa.
#   python tabela_sunucu_model.py olustur      tanımı oluşturur / günceller (model dosyası kopyalanmaz)
#   python tabela_sunucu_model.py isit         modeli yükler + sistem istemini önbelleğe alır, süreyi ölçer
#   python tabela_sunucu_model.py durum        sunucuda yüklü modeller
import base64
import io
import json
import os
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import model_ayar as ma  # noqa: E402
SUNUCU = os.getenv("OLLAMA_SUNUCU", ma.SUNUCU)
TABAN = ma.MODEL_30B   # sunucudaki tabela modeli 30B tabanlı (ad okuma yerel 8B'ye döndü; bu yol AYRI İŞ)   # 2026-12-01 (eski: qwen3.8:latest). Sunucudaki envanter-tabela "olustur" yeniden koşmadan DEĞİŞMEZ
AD = "envanter-tabela"
BEKLE = "15m"          # boşta kalınca 15 dk sonra VRAM bırakılır (arkadaşın işi için)
AYAR = {"temperature": 0, "num_ctx": 4096, "num_predict": 800, "top_k": 20, "top_p": 0.95, "repeat_penalty": 1}

SISTEM = """Sen Bursa Yıldırım Belediyesi kent envanteri için çalışan bir tabela okuyucususun. Her istekte sana bir sokak fotoğrafından kesilmiş tek bir kırpıntı verilir. Görevin: kırpıntıda görünen DÜKKÂN / İŞLETME tabelalarını okumak.

KURALLAR
1. Yalnız tabelada GERÇEKTEN okunan yazıyı yaz. Tahmin etme, tamamlama, uydurma. Emin olmadığın harfi atla; hiç okunamıyorsa o tabelayı yazma.
2. Türkçe karakterleri tabelada göründüğü gibi yaz (Ç, Ğ, İ, Ö, Ş, Ü). Büyük/küçük harf tabeladaki gibi kalabilir.
3. "ad" = işletmenin adı (ör. "YILMAZ MARKET", "Şifa Eczanesi"). "metin" = tabelada okunan yazının tamamı (ad + faaliyet + slogan). Telefon numarası, web adresi ve kişi adı soyadı tek başına "ad" olamaz; bunlar yalnız "metin" içinde kalabilir.
4. DÜKKÂN DEĞİLDİR, YAZMA:
   - trafik levhası, sokak / cadde adı levhası, kapı numarası, durak levhası
   - reklam panosu, afiş, billboard, otobüs ve araç üzerindeki yazı
   - "KİRALIK", "SATILIK", "DEVREN" ilanları; "İNDİRİM", "KAMPANYA", "AÇILDI", "YAKINDA" gibi kampanya yazıları
   - tek başına marka logosu veya ürün reklamı (ör. içecek, sigara, operatör, piyango logosu) — bu markanın kendi mağazası değilse
   - ATM ve bankamatik: banka ŞUBESİ değildir; yalnız şube tabelası varsa yaz
   - cam üzerindeki ürün / fiyat listesi, menü, yazı tahtası; vitrine yazılmış ürün adları ("PAREO FULAR TÜLBENT")
   - direkte, çatıda, bina cephesini kaplayan dev reklam (bina giydirme) ya da yol kenarındaki pano: başka yerdeki
     bir işletmenin reklamıdır ("Pastanemize gelin…", "… şubesi 500 m") — dükkânın kendi kapısının üstünde değilse YAZMA
   - kamyon, tır dorsesi, minibüs, otobüs, taksi üzerindeki firma yazısı
   - slogan ("TAM ZAMANINDA TAM DESTEK", "EFSANE İŞ BAŞINDA"): slogan ad değildir; işletmenin adı görünüyorsa onu yaz
   - birçok firmanın adını taşıyan yönlendirme totemi / ok levhası; otel, site yön levhası
   - apartman, site, blok adı ve bina numarası levhası
   - belediye kuruluşları: BESAŞ, BUSKİ, BURULAŞ, BUSMEK, ET-BA, belediye kapalı pazarı, belediye oyun durağı
5. Aynı işletmenin birden çok tabelası varsa (ör. cephe + yan tabela) TEK kayıt yaz.
6. Bir dükkân tabelası kırpıntının kenarından kesilmişse (yazının bir kısmı dışarıda kalıyorsa) "kesik": true yaz.
7. Kırpıntıda hiç okunabilir dükkân tabelası yoksa boş liste dön.

ÇIKTI
Yalnız şu JSON'u dön, başka hiçbir şey yazma, açıklama ekleme:
{"dukkanlar": [{"ad": "işletme adı", "metin": "tabelada okunan tam yazı", "kesik": false}]}"""

KULLANICI = "Bu kırpıntıdaki dükkân tabelalarını oku."


def _istek(yol, govde, sure=600):
    r = requests.post(SUNUCU + yol, json=govde, timeout=sure)
    r.raise_for_status()
    return r


def durum():
    print(json.dumps(requests.get(SUNUCU + "/api/ps", timeout=15).json(), ensure_ascii=False, indent=1))


def olustur():
    r = _istek("/api/create", {"model": AD, "from": TABAN, "system": SISTEM, "parameters": AYAR, "stream": False})
    print(r.json())
    d = _istek("/api/show", {"model": AD}).json()
    print("sistem istemi gömülü:", d.get("system", "")[:60].replace("\n", " "), "…")


def oku(goruntu_b64, model=AD):
    """Tek kırpıntı -> (cevap metni, ölçüler). think kapalı; ayarlar modelde gömülü (istekte değiştirilmez)."""
    govde = {"model": model, "stream": False, "format": "json", "think": False, "keep_alive": BEKLE,
             "messages": [{"role": "user", "content": KULLANICI, "images": [goruntu_b64]}]}
    if model != AD:      # 2026-12-01: ham model (30B) -> sistem istemi + ayar istekte (önbellekli tanım yok)
        govde["messages"].insert(0, {"role": "system", "content": SISTEM})
        govde["options"] = ma.secenek(model, AYAR["num_predict"], num_ctx=AYAR["num_ctx"],
                                      dusunen_predict=ma.AD_OKUMA_NUM_PREDICT,
                                      **{k: v for k, v in AYAR.items() if k not in ("num_predict", "num_ctx")})
    j = _istek("/api/chat", govde).json()
    return j["message"]["content"], {k: j.get(k) for k in ("load_duration", "prompt_eval_count",
                                                            "prompt_eval_duration", "eval_count", "total_duration")}


def isit():
    """Modeli yükler, sistem istemini önbelleğe alır; ikinci istekle önbelleğin çalıştığını gösterir."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import glob
    from PIL import Image
    import dukkan_oku as d
    kirp = sorted(glob.glob(os.path.join(d.KLASOR, "kirp", "*tabela*.jpg")))[:2]
    for i, k in enumerate(kirp, 1):
        im = Image.open(k).convert("RGB")
        if im.width < 640:
            im = im.resize((640, round(im.height * 640 / im.width)), Image.LANCZOS)
        b = io.BytesIO()
        im.save(b, "JPEG", quality=90)
        t = time.time()
        cevap, o = oku(base64.b64encode(b.getvalue()).decode())
        ns = lambda x: round((x or 0) / 1e9, 1)
        print(f"{i}. istek {time.time() - t:.1f} sn · yükleme {ns(o['load_duration'])} sn · istem "
              f"{o['prompt_eval_count']} token / {ns(o['prompt_eval_duration'])} sn · cevap {cevap[:120]}")
    durum()


if __name__ == "__main__":
    {"olustur": olustur, "isit": isit, "durum": durum}[sys.argv[1]]()
