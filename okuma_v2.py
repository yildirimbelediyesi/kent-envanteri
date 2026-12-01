# -*- coding: utf-8 -*-
#
# OKUMA v2 (2026-11-13) — Claude'un ~1.000 Mapillary kararındaki hata türlerinden tasarlandı:
#   ATM / kiosk şube sanılıyor · billboard, durak reklamı, araç yazısı, dolap dükkân sanılıyor · tabeladaki MARKA
#   logosu ayrı dükkân sanılıyor · slogan, ürün listesi, kişi adı dükkân adı sanılıyor · plaza/AVM binası adı
# Çözüm: Qwen3-VL'ye İKİ görüntü (yakın kırpıntı + geniş görüntü: altında kapı/vitrin var mı) ve iki soru:
#   1) NESNE ne?  2) her yazının ROLÜ ne?  -> v2_karar() yalnız "dükkân cephesi/büfe" + "dükkân adı" olanları alır.
# 2026-12-01: model d.MODEL = model_ayar.MODEL_AD_OKUMA (30B), ortak sunucu (d.OLLAMA); kayıtta "model" alanı.

import base64
import io
import json
import os
import re
import sys

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import dukkan_oku as d  # noqa: E402
import model_ayar as ma  # noqa: E402

NESNE = ["dukkan_cephesi", "bufe_kulubesi", "atm_kiosk", "reklam_panosu", "durak_reklami", "arac", "dolap",
         "kamu_binasi", "konut_apartman", "isyeri_binasi_plaza", "okunamaz", "diger"]
DUKKAN_NESNE = {"dukkan_cephesi", "bufe_kulubesi"}
ROL = ["dukkan_adi", "marka_logo", "slogan_kampanya", "urun_hizmet_listesi", "kisi_adi", "adres_telefon"]

ISTEM = """İki görüntü var: 1) bir tabelanın YAKIN kırpıntısı, 2) aynı tabelanın çevresiyle GENİŞ görüntüsü.

ADIM 1 - "nesne": Bu tabela neyin üzerinde? GENİŞ görüntüye bak (altında kapı, vitrin, kepenk var mı?):
  dukkan_cephesi      : altında/yanında dükkân KAPISI, VİTRİNİ ya da KEPENGİ olan işyeri tabelası
  bufe_kulubesi       : içinde satıcı olan küçük büfe / kulübe dükkân
  atm_kiosk           : ATM, Bankamatik, para çekme, ödeme/fatura kiosku, kargo dolabı, piyango standı (kapısız cihaz)
  reklam_panosu       : billboard, raket pano, binanın üst cephesinde dev reklam, afiş, bayrak, branda kampanya
  durak_reklami       : otobüs/tramvay durağı camındaki reklam
  arac                : kamyon, minibüs, otomobil üzerindeki yazı
  dolap               : dondurma/içecek dolabı, otomat, buzdolabı
  kamu_binasi         : okul, cami, belediye, hastane, karakol, istasyon, dernek, parti binası, park
  konut_apartman      : apartman, site, blok, konut adı
  isyeri_binasi_plaza : iş merkezi / plaza / AVM binasının ADI
  okunamaz | diger

ADIM 2 - "yazilar": YAKIN görüntüde okunan HER ayrı yazı için "rol":
  dukkan_adi          : bu dükkânın kendi adı (ör. "Yıldız Market", "Kardelen Eczanesi", "Ahmet Usta Döner")
  marka_logo          : dükkânın sattığı/temsil ettiği MARKANIN logosu (Castrol, Rowenta, Bosch, Arçelik, Otokar...).
                        Dükkânın ADI zaten o markaysa (ör. tek tabela "VESTEL" mağazası) dukkan_adi seç.
  slogan_kampanya     : "büyük indirim", "her ayın 10'unda", fiyat, kampanya, "açıldık"
  urun_hizmet_listesi : "kokoreç şırdan mumbar", "kapı pencere", "tamir bakım" gibi ürün/hizmet sıralaması
  kisi_adi            : yalnız bir kişinin adı soyadı (ör. bir avukat ya da doktor levhası değilse)
  adres_telefon       : adres, telefon, web adresi

Kurallar: Okunamayanı YAZMA, UYDURMA; emin olmadığın harfi atla. Yazı kırpıntının kenarından kesilmişse
kesik=true. Türkçe harfleri (Ç Ğ İ Ö Ş Ü) doğru yaz.
Sadece JSON dön: {"nesne": "...", "yazilar": [{"metin": "okunan yazı", "rol": "...", "kesik": false}]}"""

ATM = re.compile(r"\b(atm|bankamatik|para cekme|fatura odeme|odeme noktasi|odeme merkezi|kargomat|otomat)\b|7/24")
SONUC_YOL = os.path.join(d.KLASOR, "okuma_v2.json")


def _img(yol):
    from PIL import Image
    im = Image.open(yol).convert("RGB")
    if im.width < 640:
        im = im.resize((640, round(im.height * 640 / im.width)), Image.LANCZOS)
    if max(im.size) > 1024:
        im.thumbnail((1024, 1024))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=90)
    return base64.b64encode(b.getvalue()).decode()


def genis_yol(kirp):
    return os.path.join(d.KLASOR, "genis", os.path.basename(kirp))


def _etiket(x, liste, varsayilan):
    """Model etiketi şapkalı/Türkçe harfle ya da boşlukla yazabiliyor ("dukkân_cephesi") -> listedeki koda eşle."""
    a = "_".join(d._norm(str(x or "")))
    return a if a in liste else next((e for e in liste if e.replace("_", "") == a.replace("_", "")), varsayilan)


def sor(kirp):
    """-> {nesne, yazilar:[{metin, rol, kesik}], genis: bool}"""
    import requests
    g = genis_yol(kirp)
    imgs = [_img(os.path.join(d.KLASOR, kirp))] + ([_img(g)] if os.path.exists(g) else [])
    govde = {"model": d.MODEL, "stream": False, "format": "json", "think": False,
             "options": ma.secenek(d.MODEL, 700, num_ctx=6144, dusunen_predict=ma.AD_OKUMA_NUM_PREDICT),
             "messages": [{"role": "user", "content": ISTEM, "images": imgs}]}
    r = requests.post(d.OLLAMA + "/api/chat", json=govde, timeout=300)
    r.raise_for_status()
    m = r.json()["message"]["content"]
    try:
        c = json.loads(m)
    except ValueError:
        x = re.search(r"\{.*\}", m, re.S)
        c = json.loads(x.group(0)) if x else {}
    nesne = _etiket(c.get("nesne"), NESNE, "diger")
    yaz = [{"metin": str(x.get("metin") or "")[:120],
            "rol": _etiket(x.get("rol"), ROL, "dukkan_adi"), "kesik": bool(x.get("kesik"))}
           for x in (c.get("yazilar") or []) if isinstance(x, dict) and x.get("metin")]
    return {"nesne": nesne, "yazilar": yaz, "genis": len(imgs) == 2, "ham_nesne": str(c.get("nesne"))[:40],
            "model": d.MODEL}


def karar(c):
    """Listeye girecek dükkân adları (kural katmanı dahil)."""
    if c["nesne"] not in DUKKAN_NESNE:
        return []
    out = []
    for x in c["yazilar"]:
        a = " ".join(d._norm(x["metin"]))
        if x["rol"] != "dukkan_adi" or len(a) < 3 or ATM.search(a) or set(a.split()) <= d.GENEL \
                or d._dukkan_degil(a, x["metin"]) or d.FIYAT.search(x["metin"]):
            continue
        out.append(x)
    return out
