# -*- coding: utf-8 -*-
#
# Kova doğrulama 2. adım — SAM 3 kırpıntısı + Yıldırım AI (sistem python)
# ----------------------------------------------------------------------
# Her kova için kova_sam3.py'nin sıkı kırpıntısını (yoksa özgün Mapillary
# kırpıntısını) Yıldırım AI'ya v3 soruyla sorar: kova mı, BİÇİMİ, atık TÜRÜ,
# renk, yazı. v3 soru kullanıcının 2026-11-02 kurallarını içerir:
#   - Kural A: "bu noktada kova var mı" (ortaya bitişik kova da sayılır).
#   - Metal konteyner ile elektrik panosunu ayıran işaretler (tekerlek, üstten
#     açılan kapak, belediye yazısı  <->  beton kaide, önden kapı, ızgara).
#   - Biçim listesi (BICIM_AD) ayrı alan; kova_turu.json'daki "tip" alanına yazılır.
#   - Renk tek başına atık türü değildir (Yıldırım'da mavi kova da genel atık).
#
# Modlar:
#   --test    : yalnız elle etiketlenmiş val kareleri; elle etikete göre doğruluk,
#               bugünkü sonuçla (kova_turu.json) yan yana. Hatta dokunmaz.
#   --uygula  : bütün kovalar; kova_turu.json'ı yedekleyip (kova_turu_v1.json)
#               yeni sonuçları yazar. Sonra: python mapillary_envanter.py
#
# Girdi : _mly_onbellek/kova_turu.json, _mly_onbellek/kova_sam3.json,
#         _egitim/elle_etiket.json (--test)
# Çıktı : _mly_onbellek/kova_dogrula.json (önbellek), --test raporu ekrana,
#         --uygula: _mly_onbellek/kova_turu.json (+ kova_turu_v1.json yedeği)

import base64
import json
import os
import shutil
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

import kova_turu                               # .env, app, sokak burada yüklenir
from kova_turu import app

_KOKIN = os.path.dirname(os.path.abspath(__file__))
ONBELLEK = os.path.join(_KOKIN, "_mly_onbellek")
KOVA_TURU_YOL = os.path.join(ONBELLEK, "kova_turu.json")
YEDEK_YOL = os.path.join(ONBELLEK, "kova_turu_v1.json")
SAM3_YOL = os.path.join(ONBELLEK, "kova_sam3.json")
SONUC_YOL = os.path.join(ONBELLEK, "kova_dogrula.json")
# hakem: kural A ile yeniden bakılmış etiketler varsa onlar (elle_etiket.py --kural-a)
ELLE_YOL = next(y for y in (os.path.join(_KOKIN, "_egitim", "elle_etiket_a.json"),
                            os.path.join(_KOKIN, "_egitim", "elle_etiket.json")) if os.path.exists(y))
import model_ayar as _ma                                 # noqa: E402
ESZAMANLI = _ma.eszamanli(4)        # 2026-12-01: ortak sunucu kuralı en fazla 2 (eskiden 4)
KAYIT_ARALIGI = 20
SURUM = "sam3+yildirim_ai_v3"

BICIM_AD = {
    "metal_konteyner": "metal konteyner",
    "tekerlekli_plastik": "tekerlekli plastik kova",
    "direk_kovasi": "direk kovası",
    "park_kovasi": "park kovası",
    "can_kumbara": "çan cam kumbarası",
    "giyim_kumbarasi": "giyim kumbarası",
    "kutu_kumbara": "geri dönüşüm kumbarası",
    "yeralti": "yeraltı konteyner",
    "diger": "diğer",
}

PROMPT_V3 = (
    "Bu kare bir sokak fotoğrafından. Otomatik bir model burada 'çöp kovası' olduğunu "
    "söylüyor ama sık yanılır. Soru: karenin ORTASINDA ya da ortasına BİTİŞİK yerde "
    "gerçek bir çöp kovası var mı? Konum birkaç metre kayabilir: ortadaki nesne bir pano "
    "olsa bile hemen yanında kova varsa 'cop_kovasi' de ve O KOVAYI tarif et. Karenin "
    "kenarlarındaki uzak nesneleri sayma.\n"
    "\"sonuc\":\n"
    "  'cop_kovasi'  : çöp kovası / atık konteyneri / geri dönüşüm ya da giyim kumbarası\n"
    "  'baska_nesne' : ortada ve bitişiğinde hiç çöp kovası yok\n"
    "  'goremiyorum' : seçilemiyor (çok bulanık, kapalı, uzak)\n"
    "DİKKAT — metal konteyner ile elektrik/telekom panosu ikisi de gri metal ve "
    "dikdörtgendir; şu işaretlerle ayır:\n"
    "  metal konteyner: altında TEKERLEK, üstte eğimli ya da YUKARI açılan kapak, çoğu "
    "'Yıldırım Belediyesi' yazılı, kapak aralığından çöp görünebilir -> çöp kovası.\n"
    "  elektrik/telekom panosu: BETON KAİDE üstünde, tekerleksiz, düz üstlü, ÖNDEN açılan "
    "kapı, kilit, havalandırma ızgarası, sarı/beyaz uyarı etiketi -> çöp kovası DEĞİL.\n"
    "Diğer çöp kovası olmayanlar: dondurma/içecek dolabı (Algida, Golf…), otobüs durağı, "
    "kasa, saksı, sarı PTT posta kutusu, araç, inşaat malzemesi.\n"
    "\"bicim\" (yalnız cop_kovasi ise) — ŞEKLE göre karar ver; üzerindeki belediye adı ve yazılar biçimi "
    "belirlemez:\n"
    "  metal_konteyner   : büyük, 4 tekerlekli metal konteyner\n"
    "  tekerlekli_plastik: 2 tekerlekli kapaklı plastik kova (mavi, yeşil, gri; renk biçimi değiştirmez)\n"
    "  direk_kovasi      : direğe ya da duvara ASILI küçük kova; renk ve malzeme değişir (turuncu, sarı, "
    "yeşil…; plastik ya da delikli metal silindir) — belirleyici olan asılı olması\n"
    "  park_kovasi       : parkta / yaya yolunda duran silindir kova: AHŞAP ÇITALI (direğe takılı olsa bile "
    "park kovasıdır) ya da ayaklı / U çerçeveye takılı metal silindir; içinde poşet olabilir\n"
    "  can_kumbara       : çan / şişe biçimli cam kumbarası; üstte yuvarlak atma delikleri, çoğu yeşil-beyaz ve "
    "'CAM' logolu; boyanmış, desenli olabilir\n"
    "  giyim_kumbarasi   : insan boyunda uzun dikdörtgen kutu, çoğu ev biçimli eğimli çatı; önde ya da üstte "
    "kıyafet atma kapağı (çekmeceli ağız); renk değişir (yeşil, mavi, krem…)\n"
    "  kutu_kumbara      : geri dönüşüm (ambalaj) kumbarası: bel-göğüs boyunda GENİŞ kutu, üstü bombeli / "
    "kubbeli kapak ya da döner kapaklı atma ağzı, çoğu mavi; giyim kumbarasından alçak ve geniş, çatısız. "
    "Kağıt, pil vb. küçük kutular da buraya\n"
    "  yeralti           : yeraltı konteynerinin yer üstündeki atma ağzı\n"
    "  diger             : hiçbiri\n"
    "\"category\" (atık türü) — RENK TEK BAŞINA TÜR DEĞİLDİR: Yıldırım'da mavi/yeşil "
    "tekerlekli kova genel atıktır. Yalnız şunlara göre: KAĞIT / PLASTİK / AMBALAJ yazısı "
    "ya da geri dönüşüm sembolü -> kaagit_plastik; çan kumbara ya da CAM yazısı -> cam; "
    "METAL yazısı -> metal; giyim kumbarası ya da GİYİM / TEKSTİL yazısı -> giyim; diğer "
    "her çöp kovası/konteyner -> genel_atik.\n"
    "Sadece JSON dön: {\"sonuc\": \"cop_kovasi|baska_nesne|goremiyorum\", "
    "\"nesne\": \"kısaca ne\", \"bicim\": \"" + "|".join(BICIM_AD) + "\", "
    "\"category\": \"genel_atik|kaagit_plastik|metal|cam|giyim|belirsiz\", "
    "\"renk\": \"...\", \"yazi\": \"okunan yazı ya da boş\"}"
)


def _oku(yol):
    if os.path.exists(yol):
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _yaz(yol, veri):
    gecici = yol + ".tmp"
    with open(gecici, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=1)
    os.replace(gecici, yol)


def _sor(img_yol):
    with open(img_yol, "rb") as f:
        veri = app._veri_url_uret(base64.b64encode(f.read()).decode())
    for deneme in range(3):
        try:
            return app._guvenli_json_ayristir(app._yildirim_ai_goruntu(PROMPT_V3, veri))
        except Exception as e:                # HTTPException / ağ / bozuk JSON
            hata = e
            time.sleep(3 * (deneme + 1))
    raise RuntimeError(f"LLM: {getattr(hata, 'detail', hata)}")


def _girdi(kova_id, kova, sam3):
    """SAM 3 kova bulduysa sıkı kırpıntı, yoksa özgün Mapillary kırpıntısı."""
    s = sam3.get(kova_id) or {}
    yol = s.get("kirp") or kova.get("kare")
    return os.path.join(_KOKIN, yol.replace("\\", os.sep)) if yol else None


def dogrula(kimlikler):
    kova = _oku(KOVA_TURU_YOL)
    sam3 = _oku(SAM3_YOL)
    sonuc = _oku(SONUC_YOL)
    isler = []
    for k in kimlikler:
        girdi = _girdi(k, kova[k], sam3)
        eski = sonuc.get(k, {})
        # aynı girdiyle başarıyla sorulduysa yeniden sorma
        if girdi and os.path.exists(girdi) and not (eski.get("girdi") == os.path.relpath(girdi, _KOKIN)
                                                    and eski.get("durum") != "hata"):
            isler.append((k, girdi))
    print(f"Yıldırım AI v3: {len(isler)} kare sorulacak ({len(kimlikler) - len(isler)} önbellekte/kare yok)")

    def tek(k, girdi):
        rel = os.path.relpath(girdi, _KOKIN)
        try:
            c = _sor(girdi)
            s = kova_turu._sonuc(c, girdi=rel)
            b = str(c.get("bicim", "")).strip().lower()
            s["tip"] = b if s["durum"] == "tamam" and b in BICIM_AD else None
            return k, s
        except Exception as e:
            return k, {"durum": "hata", "hata": str(e)[:200], "girdi": rel}

    with ThreadPoolExecutor(ESZAMANLI) as ex:
        for n, f in enumerate(as_completed([ex.submit(tek, k, g) for k, g in isler]), 1):
            k, s = f.result()
            sonuc[k] = s
            if n % KAYIT_ARALIGI == 0 or n == len(isler):
                _yaz(SONUC_YOL, sonuc)
                print(f"  {n}/{len(isler)}")
    print("hata:", sum(1 for k in kimlikler if sonuc.get(k, {}).get("durum") == "hata"))
    return sonuc


def test():
    elle = {k: v for k, v in _oku(ELLE_YOL).items() if v in ("cop_kovasi", "cop_degil")}
    sonuc = dogrula(sorted(elle))
    kova = _oku(YEDEK_YOL) or _oku(KOVA_TURU_YOL)
    ikili = lambda d: "cop_kovasi" if d == "tamam" else "cop_degil"     # noqa: E731
    print(f"\nHakem: elle etiket ({len(elle)} kare, kural A)")
    print(f"{'yöntem':<22}{'doğru %':>8}  {'yanlış kova yakalama':>21}  {'gerçek kova kaybı':>18}")
    for ad, karar in (("bugünkü (AI v1)", {k: ikili(kova[k]["durum"]) for k in elle}),
                      ("SAM 3 + AI v3", {k: ikili(sonuc[k]["durum"]) for k in elle
                                         if sonuc.get(k, {}).get("durum") != "hata"})):
        m = Counter((elle[k], karar[k]) for k in karar)
        n = sum(m.values())
        dogru = m[("cop_kovasi", "cop_kovasi")] + m[("cop_degil", "cop_degil")]
        print(f"{ad:<22}{100 * dogru / n:>8.1f}  "
              f"{m[('cop_degil', 'cop_degil')]:>13}/{m[('cop_degil', 'cop_degil')] + m[('cop_degil', 'cop_kovasi')]:<7}  "
              f"{m[('cop_kovasi', 'cop_degil')]:>10}/{m[('cop_kovasi', 'cop_kovasi')] + m[('cop_kovasi', 'cop_degil')]}")
    print("biçim:", dict(Counter(sonuc[k].get("tip") for k in elle if sonuc[k].get("durum") == "tamam").most_common()))
    print("kategori:", dict(Counter(sonuc[k].get("kategori") for k in elle if sonuc[k].get("durum") == "tamam").most_common()))


def uygula():
    kova = _oku(KOVA_TURU_YOL)
    sonuc = dogrula(sorted(k for k, v in kova.items() if v.get("kare")))
    hatali = [k for k, v in sonuc.items() if v.get("durum") == "hata"]
    if hatali:
        print(f"{len(hatali)} kovada AI hatası var; yeniden çalıştırın (önbellekten sürer). "
              "kova_turu.json DEĞİŞTİRİLMEDİ.")
        return
    if not os.path.exists(YEDEK_YOL):
        shutil.copy2(KOVA_TURU_YOL, YEDEK_YOL)
    eski_ozet = Counter((v["durum"], v.get("kategori")) for v in kova.values())
    for k, s in sonuc.items():
        if k not in kova:
            continue
        kova[k].update({
            "durum": s["durum"], "kategori": s.get("kategori"), "nesne": s.get("nesne"),
            "tip": s.get("tip"), "renk": s.get("renk"), "yazi": s.get("yazi"),
            "dogrulama": SURUM, "dogrulama_kare": s.get("girdi"),
        })
    _yaz(KOVA_TURU_YOL, kova)
    yeni_ozet = Counter((v["durum"], v.get("kategori")) for v in kova.values())
    print("\nönce:", dict(eski_ozet.most_common()))
    print("sonra:", dict(yeni_ozet.most_common()))
    print("biçim:", dict(Counter(v.get("tip") for v in kova.values() if v["durum"] == "tamam").most_common()))
    print(f"yedek: {YEDEK_YOL}\nŞimdi: python mapillary_envanter.py")


if __name__ == "__main__":
    if "--uygula" in sys.argv:
        uygula()
    else:
        test()
