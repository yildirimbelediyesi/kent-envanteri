# -*- coding: utf-8 -*-
"""Ruhsat kıyaslama çekirdeği (ruhsat_kiyas.py) SENTETİK doğrulama. Ağ YOK, veritabanı YOK, gerçek ruhsat verisi YOK.
  - birim: Türkçe normalizasyon, Eczane/Eczene, Market/Marketçi (ad değil tür ayırır), tüzel ek, konumsuz ruhsat aday değil
  - KVKK: çıktıda ruhsat adı/unvanı alanı yok
  - sentetik dünya: sokak boyunca ~8 m aralıkla dükkân; %80'inin ruhsatı var (konum gürültüsü, %35 iki harf hatalı ad,
    %20 yalnız kişi adlı ruhsat); %20'sinin ruhsatı yok (gerçek "kayıt yok"); ayrıca envanterde karşılığı olmayan %20
    "yetim" ruhsat (üst kat ofis/depo, kaçırılmış dükkân). Ölçülen: yanlış damga oranı, recall, eşleşen yanlışı, belirsiz payı.
  Kullanıcı hedefi: yanlış damga < %5.   Eşik/taban bu testi geçirmek için değiştirilmez; sonuç olduğu gibi raporlanır.
"""
import os
import random
import sys

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK)
import ruhsat_kiyas as R  # noqa: E402

SAY = {"gecti": 0, "kaldi": 0}


def kontrol(ad, kosul, ayrinti=""):
    SAY["gecti" if kosul else "kaldi"] += 1
    print(("  [OK]   " if kosul else "  [FAIL] ") + ad + ("" if kosul else f": {ayrinti}"))


def birim():
    kontrol("norm: İ/ı doğru küçülür, aksan atılır", R.norm("İSTİKLAL ÇİĞKÖFTE") == "istiklal cigkofte", R.norm("İSTİKLAL ÇİĞKÖFTE"))
    kontrol("norm: tüzel ek atılır", R.norm("DOĞAN EMLAK LTD. ŞTİ.") == "dogan emlak", R.norm("DOĞAN EMLAK LTD. ŞTİ."))
    kontrol("ad: ECZANE/ECZENE ≥0,85", R.ad_puani("ECZANE", "ECZENE") >= 0.85, R.ad_puani("ECZANE", "ECZENE"))
    kontrol("ad: tüzel ek farkı 1,0", R.ad_puani("DOĞAN EMLAK", "DOĞAN EMLAK LTD ŞTİ") >= 0.99)
    kontrol("ad: YILDIZ MARKET/YILMAZ MARKET otomatik güçlü değil (<0,90)", R.ad_puani("YILDIZ MARKET", "YILMAZ MARKET") < R.AD_GUCLU,
            R.ad_puani("YILDIZ MARKET", "YILMAZ MARKET"))
    kontrol("tür: aynı 1, çelişen 0, belirsiz None", R.tur_puani("kasap", "kasap") == 1.0 and R.tur_puani("kasap", "kuafor") == 0.0
            and R.tur_puani("belirsiz", "kasap") is None)
    kontrol("konum: 15 m=1, 75 m=0, 45 m≈0,5", R.konum_puani(10) == 1.0 and R.konum_puani(75) == 0.0 and abs(R.konum_puani(45) - 0.5) < 0.01)
    d = {"id": 1, "ad": "A", "lat": 40.2, "lon": 29.1}
    kontrol("konumsuz ruhsat aday olmaz", R.adaylar(d, [{"ruhsat_id": "r", "lat": None, "lon": None, "ad_adaylari": ["A"]}]) == [])
    # çıktı KVKK
    dk = {"id": 1, "ad": "ÖRNEK FIRIN", "tur": "firin", "mahalle": "X", "guven": "Yüksek", "teyit": "claude_gozle", "kanit": "k.jpg",
          "mapillary_url": "u", "lat": 40.2, "lon": 29.1}
    ru = [{"ruhsat_id": "r1", "lat": 40.20001, "lon": 29.1, "ad_adaylari": ["ÖRNEK FIRIN LTD"], "tur": "firin", "aktif": True,
           "mahalle": "X"}]
    s = R.karsilastir([dk], ru)
    c = s["eslesen"][0] if s["eslesen"] else {}
    kontrol("yakın+aynı ad+aynı tür -> eşleşen", bool(c), {k: len(v) for k, v in s.items()})
    kontrol("KVKK: çıktıda ruhsat adı/unvan alanı yok", not any(k in c for k in ("unvan", "ad_soyad", "ruhsat_ad", "ad_adaylari")), list(c))
    kontrol("çıktıda ruhsat_id ve puanlar var", c.get("ruhsat_id") == "r1" and c.get("toplam") is not None)
    # yalnız kapalı ruhsat
    ru2 = [{**ru[0], "aktif": False}]
    kontrol("yalnız kapalı ruhsat -> kapali_ruhsat listesi", len(R.karsilastir([dk], ru2)["kapali_ruhsat"]) == 1)
    # hiç ruhsat yok + tüm koşullar -> kayıt bulunamadı
    kontrol("hiç ruhsat yok + güvenilir -> kayit_bulunamadi", len(R.karsilastir([dk], [])["kayit_bulunamadi"]) == 1)
    zayif = {**dk, "guven": "Orta"}
    s2 = R.karsilastir([zayif], [])
    kontrol("güven Yüksek değil -> 'kayıt bulunamadı' DEĞİL, belirsiz", not s2["kayit_bulunamadi"] and len(s2["belirsiz"]) == 1)
    belirsiz_tur = {**dk, "tur": "belirsiz"}
    kontrol("tür belirsiz -> 'kayıt bulunamadı' DEĞİL", not R.karsilastir([belirsiz_tur], [])["kayit_bulunamadi"])
    kanitsiz = {**dk, "kanit": None}
    kontrol("kanıt karesi yok -> 'kayıt bulunamadı' DEĞİL", not R.karsilastir([kanitsiz], [])["kayit_bulunamadi"])
    # konum yakın, ad farklı -> belirsiz (asla kayıt bulunamadı)
    ru3 = [{**ru[0], "ad_adaylari": ["TAMAMEN FARKLI İSİM"], "tur": "kuafor"}]
    s3 = R.karsilastir([dk], ru3)
    kontrol("konum yakın ad farklı -> belirsiz", len(s3["belirsiz"]) == 1 and not s3["kayit_bulunamadi"], {k: len(v) for k, v in s3.items()})
    # ad aynı konum uzak (100 m, aynı mahalle)
    ru4 = [{**ru[0], "lat": 40.2009, "lon": 29.1}]
    s4 = R.karsilastir([dk], ru4)
    kontrol("ad aynı konum 100 m -> belirsiz (olası eşleşme)", len(s4["belirsiz"]) == 1 and not s4["kayit_bulunamadi"],
            {k: len(v) for k, v in s4.items()})


# ─── sentetik dünya ─────────────────────────────────────────────────────────────────────────────
KOKLER = ["YILDIZ", "ASLAN", "GÜL", "AKDENİZ", "BAŞAK", "MERT", "ÖZKAN", "TUNA", "ÇINAR", "DOĞAN", "KARDEŞLER", "ESEN", "ARI",
          "BEREKET", "HİLAL", "NUR", "ZEYNEP", "SEDEF", "ÖZDEMİR", "KAYA", "ATLAS", "LİDER", "MAVİ", "EGE", "BURSA", "OLİMPİK",
          "ALTIN", "GÜNEŞ", "UMUT", "KARACA", "TOPRAK", "DEFNE", "ÇAĞRI", "BAHAR", "SERDAR", "YEŞİL", "KALE", "SULTAN", "ORKİD", "PINAR"]
SEKT = {"market": "MARKET", "eczane": "ECZANE", "kuafor": "KUAFÖR", "firin": "FIRIN", "kasap": "KASAP", "kafe": "KAFE",
        "emlak": "EMLAK", "optik": "OPTİK", "kirtasiye": "KIRTASİYE", "oto": "OTO"}


def boz(s, rnd):
    h = list(s)
    sub = {"A": "E", "E": "A", "İ": "L", "O": "C", "U": "V", "N": "M", "R": "N", "S": "5", "K": "X"}
    for _ in range(2):
        i = rnd.randrange(len(h))
        h[i] = sub.get(h[i], h[i])
    return "".join(h)


def dunya(n=1500, seed=11, yetim=0.20, tur_hata=0.10):
    """yetim: envanterde karşılığı OLMAYAN ruhsat oranı (ruhsatlı dükkân sayısına göre). Gerçekte üst kat ofis/depo,
    tabelasız işyeri, kapanmış ama kaydı aktif, envanterin kaçırdığı dükkân ruhsatları sokakta bulunur; bunlar
    'kayıt yok'u engeller (recall düşer) ve ruhsatsız dükkâna yanlış eşleşme riski yaratır. Dünyayı ZORLAŞTIRIR.
    tur_hata: ruhsat faaliyet konusunun envanter türüne yanlış eşlenme oranı."""
    rnd = random.Random(seed)
    dk, ru = [], []
    sokak_boy = 60            # bir sokakta 60 dükkân (~480 m)
    for i in range(n):
        s, k = divmod(i, sokak_boy)
        gercek_lat = 40.20 + s * 0.0012                 # sokaklar ~130 m arayla
        gercek_lon = 29.10 + k * (8.0 / 85000.0)       # ~8 m aralık
        tur = rnd.choice(list(SEKT))
        ad = f"{rnd.choice(KOKLER)} {SEKT[tur]}"
        okunan = boz(ad, rnd) if rnd.random() < 0.35 else ad
        d = {"id": i, "ad": okunan, "tur": tur, "mahalle": f"M{s // 3}", "guven": "Yüksek", "teyit": "claude_gozle",
             "kanit": f"k{i}.jpg", "mapillary_url": f"u{i}",
             "lat": gercek_lat + rnd.gauss(0, 4.0 / 111320), "lon": gercek_lon + rnd.gauss(0, 4.0 / 85000)}
        dk.append(d)
        d["_ruhsatli"] = rnd.random() < 0.80
        if d["_ruhsatli"]:
            r = rnd.random()
            sig = 8.0 if rnd.random() < 0.85 else 25.0    # %15 geocode sapması
            adaylar = [f"{ad.split()[0]} {SEKT[tur].title()} LTD. ŞTİ."]
            if r < 0.20:
                adaylar = []                              # yalnız kişi adı: ad sinyali yok
            elif r < 0.30:
                adaylar = [f"{rnd.choice(KOKLER)} {SEKT[tur]} TİC."]   # unvan tabeladan farklı
            ru.append({"ruhsat_id": f"r{i}", "lat": gercek_lat + rnd.gauss(0, sig / 111320), "lon": gercek_lon + rnd.gauss(0, sig / 85000),
                       "ad_adaylari": adaylar, "tur": tur if rnd.random() >= tur_hata else rnd.choice(list(SEKT)), "aktif": True,
                       "mahalle": d["mahalle"]})
    sokak_say = (n - 1) // sokak_boy + 1
    for j in range(int(len(ru) * yetim)):
        s = rnd.randrange(sokak_say)
        k = rnd.uniform(0, min(sokak_boy, n - s * sokak_boy) - 1)
        t = rnd.choice(list(SEKT)) if rnd.random() < 0.5 else "ofis"          # yarısı dükkân türü değil (ofis/depo)
        r = rnd.random()
        adaylar = [] if r < 0.3 else [f"{rnd.choice(KOKLER)} {SEKT.get(t, 'DANIŞMANLIK').title()} LTD. ŞTİ."]
        ru.append({"ruhsat_id": f"y{j}", "lat": 40.20 + s * 0.0012 + rnd.gauss(0, 8.0 / 111320),
                   "lon": 29.10 + k * (8.0 / 85000.0) + rnd.gauss(0, 8.0 / 85000), "ad_adaylari": adaylar, "tur": t,
                   "aktif": True, "mahalle": f"M{s // 3}"})
    return dk, ru


def olc(tohumlar=(11, 12, 13), **kw):
    """Birkaç tohumun TOPLAMI (tek tohumda yanlış damga sayısı 5 civarı; tek tohum gürültülü)."""
    t = dict(dk=0, ru=0, ruhsatli=0, yok=0, damga=0, yanlis=0, esl=0, esl_y=0, bel=0, kap=0)
    for sd in tohumlar:
        dk, ru = dunya(seed=sd, **kw)
        s = R.karsilastir(dk, ru)
        var = {d["id"]: d["_ruhsatli"] for d in dk}
        t["dk"] += len(dk); t["ru"] += len(ru); t["ruhsatli"] += sum(var.values()); t["yok"] += sum(not v for v in var.values())
        t["damga"] += len(s["kayit_bulunamadi"]); t["yanlis"] += sum(1 for c in s["kayit_bulunamadi"] if var[c["dukkan_id"]])
        t["esl"] += len(s["eslesen"])
        t["esl_y"] += sum(1 for c in s["eslesen"] if not var[c["dukkan_id"]] or c["ruhsat_id"] != f"r{c['dukkan_id']}")
        t["bel"] += len(s["belirsiz"]); t["kap"] += len(s["kapali_ruhsat"])
    t["oran_damga"] = t["yanlis"] / t["damga"] if t["damga"] else 0.0
    t["oran_ruhsatli"] = t["yanlis"] / t["ruhsatli"]
    t["recall"] = (t["damga"] - t["yanlis"]) / t["yok"]
    t["oran_esl"] = t["esl_y"] / max(t["esl"], 1)
    t["belirsiz_pay"] = t["bel"] / t["dk"]
    return t


def yaz(ad, t):
    print(f"\n  [{ad}] {t['dk']} dükkân ({t['ruhsatli']} ruhsatlı, {t['yok']} ruhsatsız), {t['ru']} ruhsat")
    print(f"    listeler: eşleşen {t['esl']}, kayıt bulunamadı {t['damga']}, belirsiz {t['bel']}, kapalı {t['kap']}")
    print(f"    damga {t['damga']} -> doğru {t['damga'] - t['yanlis']}, YANLIŞ {t['yanlis']} => yanlış damga %{t['oran_damga'] * 100:.1f}"
          f" (damgalananların), %{t['oran_ruhsatli'] * 100:.1f} (ruhsatlı dükkânların)")
    print(f"    recall (gerçek ruhsatsız yakalanma) %{t['recall'] * 100:.1f};  eşleşen yanlış %{t['oran_esl'] * 100:.1f};"
          f"  belirsiz payı %{t['belirsiz_pay'] * 100:.1f}")
    if t["recall"] < 0.30:
        print("    UYARI: recall < %30 — damga az ama gerçek ruhsatsızların çoğu belirsize düşüyor (insan yükü)")


def sentetik():
    # Ana senaryo: %20 yetim ruhsat (envanterde karşılığı yok), tür eşleme hatası %10. Eşikler bu teste göre GEVŞETİLMEZ.
    t = olc()
    yaz("ana: yetim %20, tür hatası %10, 3 tohum", t)
    kontrol("sentetik: yanlış damga oranı < %5 (kullanıcı hedefi)", t["oran_damga"] < 0.05, f"%{t['oran_damga'] * 100:.1f}")
    kontrol("sentetik: ruhsatlı dükkânların yanlış damga payı < %5", t["oran_ruhsatli"] < 0.05, f"%{t['oran_ruhsatli'] * 100:.1f}")
    kontrol("sentetik: eşleşenlerin yanlış oranı < %5", t["oran_esl"] < 0.05, f"%{t['oran_esl'] * 100:.1f}")
    kontrol("sentetik: damga boş değil (bir şey yakalıyor)", t["damga"] > 0 and t["recall"] > 0.10, f"recall %{t['recall'] * 100:.1f}")
    # Duyarlılık (yalnız rapor, geç/kal yok): yetim yok (iyimser), tür hatası %20 (kötümser)
    yaz("duyarlılık: yetim yok", olc(yetim=0.0))
    yaz("duyarlılık: tür hatası %20", olc(tur_hata=0.20))


def main():
    print("== birim")
    birim()
    print("== sentetik dünya")
    sentetik()
    print(f"SONUÇ: ruhsat kıyas {SAY['gecti']}/{SAY['gecti'] + SAY['kaldi']} geçti (gerçek ruhsat verisi/ağ/veritabanı kullanılmadı)")
    return 0 if SAY["kaldi"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
