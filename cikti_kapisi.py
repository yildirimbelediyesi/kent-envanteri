# -*- coding: utf-8 -*-
#
# ÇIKTI KAPISI (2026-11-25, Opus mimari kararı) — PostGIS'e yazmadan ve Excel/GPKG üretmeden ÖNCE çalışır.
# Kapı kapalıysa HİÇBİR çıktı yazılmaz (önceki PostGIS/Excel/GPKG korunur), çıkış kodu 2, rapor kapi_rapor.json.
#   1. Regresyon seti: ad_duzeltme_test.py — tek test kalsa kapı kapanır (geçersiz kılınamaz; test yanlışsa
#      testi düzelt — ad_duzeltme_testi.json'daki değişiklik görünür ve gerekçelidir).
#   2. Öz denetim: envanter_kontrol.py — FAIL varsa kapı kapanır.
#   3. Sayı koruma: toplam dükkân / kova / her tür, calisma_gecmisi.json'daki son YAYIMLANAN çalıştırmaya göre
#      açıklamasız düşerse kapanır. Açıklama = o zamandan beri eklenen sil / birleştirme / dükkân-dışı tür
#      kararları (karar_deposu.sayac). Eşik: max(3, min(20, %3)) kayıt. Bilinçli büyük değişiklik:
#      --kapi-gec="neden" (yalnız 3. adımı geçer; neden geçmişe yazılır).
#      3b (2026-11-25): yan dükkân kaybı / kesik komşu ad adayı (envanter_kontrol D14/D15, yan_dukkan.py) son
#      yayımlanan çalıştırmada yoksa YENİ sayılır ve kapı kapanır (aynı --kapi-gec ile geçilir).
#   Boş girdi (2026-12-01, A2-3): regresyon kümesi 0/0, yayımlanacak dükkân 0 ya da envanter_kontrol sonucu
#      PASS/WARN dışı ise kapı KAPALI (belirsiz = açık değil). --kapi-gec bunları geçmez; boş neden ("--kapi-gec=")
#      bayrak yok sayılır (kapi_gec_nedeni). sayi=False yalnız sayi_kapali_neden ile (yoksa ValueError).
#      Testler: tests/kapi_bos_test.py
#   python envanter_cikti.py --kuru      kapıyı çalıştır, hiçbir şey yazma (0: açık, 2: kapalı)
import datetime
import json
import math
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dukkan_oku as d  # noqa: E402

GECMIS = "calisma_gecmisi.json"
RAPOR = "kapi_rapor.json"


def esik(onceki):
    return max(3, min(20, math.ceil(0.03 * onceki)))


def _gecmis():
    g = d._oku_json(os.path.join(d.KLASOR, GECMIS))
    return g.get("calismalar", []) if g else []


def ozet(dukkan, kova):
    import karar_deposu as kd
    return {"dukkan": len(dukkan), "kova": len(kova), "tur": dict(Counter(r["tur"] for r in dukkan if r.get("tur"))),
            "karar": kd.sayac()}


def sayi_denetle(simdi, onceki):
    """-> (engel listesi, bilgi listesi). onceki None ise (ilk çalıştırma) engel yok."""
    if not onceki:
        return [], ["geçmiş yok: bu çalıştırma taban olur"]
    ka, kb = onceki.get("karar", {}), simdi["karar"]
    ac = sum(max(0, kb.get(x, 0) - ka.get(x, 0)) for x in ("sil", "birlestir_kirp", "tur_dukkan_degil"))
    ac_kova = max(0, kb.get("kova_sil", 0) - ka.get("kova_sil", 0))
    engel, bilgi = [], [f"açıklama (yeni sil/birleştirme/dükkân-dışı kararı): dükkân {ac} · kova {ac_kova}"]

    def bak(ad, once, sim, acik):
        dus = once - sim
        if dus > 0 and dus - acik > esik(once):
            engel.append(f"{ad}: {once} -> {sim} (düşüş {dus}, açıklanan {acik}, eşik {esik(once)})")
        elif sim - once > esik(once):
            bilgi.append(f"{ad}: {once} -> {sim} (artış {sim - once}; beklenmiyorsa bakın)")
        elif sim != once:
            bilgi.append(f"{ad}: {once} -> {sim}")
    bak("dükkân toplam", onceki["dukkan"], simdi["dukkan"], ac)
    bak("kova toplam", onceki["kova"], simdi["kova"], ac_kova)
    # türler arası kayma: tür değişikliği bir türü düşürür (açıklama: aynı açıklama sayısı)
    for t in sorted(set(onceki.get("tur", {})) | set(simdi["tur"])):
        bak(f"tür {t}", onceki.get("tur", {}).get(t, 0), simdi["tur"].get(t, 0), ac)
    # 2026-11-25 (Opus) yan dükkân kaybı (D14/D15): son yayımlanan çalıştırmada OLMAYAN aday grubu = yeni kayıp
    # şüphesi -> kapı kapanır (eski birikim geçer; Mapillary'ye bakıp karar_deposu ile düzelt ya da --kapi-gec).
    if "yan_dukkan" in simdi:
        if "yan_dukkan" not in onceki:
            bilgi.append(f"yan dükkân adayı {len(simdi['yan_dukkan'])}: tabanda alan yok, bu çalıştırma taban olur")
        else:
            eski = {k for g in onceki["yan_dukkan"] for k in g["anahtar"]}
            yeni = [g for g in simdi["yan_dukkan"] if not set(g["anahtar"]) & eski]
            if yeni:
                engel.append(f"yeni yan dükkân kaybı/kesik ad adayı {len(yeni)} (dukkan_supheli.json kayip_aday/"
                             f"kesik_komsu): " + "; ".join(g["ad"] for g in yeni[:10]))
            elif len(simdi["yan_dukkan"]) != len(onceki["yan_dukkan"]):
                bilgi.append(f"yan dükkân adayı: {len(onceki['yan_dukkan'])} -> {len(simdi['yan_dukkan'])}")
    return engel, bilgi


def yan_ozet(kayip, kesik):
    """D14/D15 sonucunu geçmişe yazılacak biçime indir: [{ad, anahtar:[...]}] (grup = tüm üye okuma anahtarları)."""
    if kayip is None:
        return None
    return ([{"ad": a["ad"], "anahtar": sorted([a["anahtar"]] + a.get("ayni_ad_anahtar", []))} for a in kayip]
            + [{"ad": f"{k['ad']} <- {k['tam_okuma']}", "anahtar": ["kesik:" + k["anahtar"]]} for k in kesik or []])


def kapi_gec_nedeni(argv=None):
    """--kapi-gec="neden" bayrağı (2026-12-01, A2-1 belgelendi):
    - YALNIZ 3. adımı (sayı koruma + 3b yan dükkân) geçer; regresyon (1), öz denetim FAIL (2) ve boş girdi
      engellerini GEÇMEZ.
    - Neden metni zorunlu: boş ya da yalnız boşluk ise bayrak YOK sayılır (kapı kapalı kalır).
    - Kullanılırsa kapi_rapor.json 'kapi_gec' alanına ve (kaydet ile) calisma_gecmisi.json'a yazılır.
    - Kaynak: sys.argv (envanter_cikti.py / postgis_aktar.py komut satırı); argv verilirse o kullanılır."""
    gec = next((a.split("=", 1)[1] for a in (sys.argv if argv is None else argv) if a.startswith("--kapi-gec=")), None)
    return gec.strip() if gec and gec.strip() else None


def denetle(dukkan, kova, hat_dukkan=None, sayi=True, sayi_kapali_neden=None):
    """dukkan/kova: yayımlanacak kayıtlar (PostGIS'ten okunmuş olabilir). hat_dukkan: regresyon testinin ölçtüğü hat
    kayıtları (envanter_cikti.kayitlar; verilmezse dukkan). -> (acik, rapor)
    2026-12-01 (A2-2/A2-3):
    - Boş girdi KAPALI: regresyon kümesi boş (0/0 = belirsiz, geçti sayılmaz) ya da yayımlanacak dükkân 0 ise engel.
    - envanter_kontrol PASS/WARN dışında bir şey döndürürse (None vb.) engel (yalnız tam "FAIL" değil).
    - sayi=False (sayı denetimini kapatma) yalnız açık gerekçeyle: sayi_kapali_neden boşsa ValueError; gerekçe
      rapora ('sayi_kapali') ve bilgiye yazılır, sessizce düşmez.
    - yan dükkân denetimi çalışmadıysa (SON_YAN boş) bilgiye yazılır."""
    if not sayi and not (isinstance(sayi_kapali_neden, str) and sayi_kapali_neden.strip()):
        raise ValueError("denetle(sayi=False) açık gerekçe ister: sayi_kapali_neden='...'")
    import ad_duzeltme_test as adt
    import envanter_kontrol as ek
    rapor = {"zaman": datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"), "engel": [], "bilgi": []}
    if not dukkan:
        rapor["engel"].append("boş girdi: yayımlanacak dükkân 0 (kapı boş girdide açılmaz)")
    print("\n=== ÇIKTI KAPISI 1/3: regresyon seti (ad_duzeltme_test) ===")
    gecen, toplam = adt.olc(hat_dukkan if hat_dukkan is not None else dukkan)
    if not toplam:
        rapor["engel"].append("regresyon kümesi boş (0/0): sonuç belirsiz, geçti sayılmaz")
    elif gecen != toplam:
        rapor["engel"].append(f"regresyon testi {gecen}/{toplam}: kalan testler yukarıda (KALDI)")
    print("\n=== ÇIKTI KAPISI 2/3: öz denetim (envanter_kontrol) ===")
    genel = ek.main()
    if genel == "FAIL":
        rapor["engel"].append("envanter_kontrol FAIL (denetim.json)")
    elif genel not in ("PASS", "WARN"):
        rapor["engel"].append(f"envanter_kontrol sonucu belirsiz ({genel!r}): geçti sayılmaz")
    simdi = ozet(dukkan, kova)
    yo = yan_ozet(ek.SON_YAN.get("kayip"), ek.SON_YAN.get("kesik"))
    if yo is not None:
        simdi["yan_dukkan"] = yo
    else:
        rapor["bilgi"].append("yan dükkân denetimi (D14/D15) bu çalıştırmada sonuç vermedi: 3b atlandı")
    rapor["simdi"] = simdi
    print("\n=== ÇIKTI KAPISI 3/3: sayı koruma (calisma_gecmisi.json) ===")
    g = _gecmis()
    engel, bilgi = sayi_denetle(simdi, g[-1] if g else None)
    gec = kapi_gec_nedeni()
    if engel and gec:
        bilgi.append(f"SAYI KAPISI ELLE GEÇİLDİ: {gec}")
        rapor["kapi_gec"] = gec
        engel = []
    if not sayi:
        bilgi.append(f"SAYI DENETİMİ KAPALI (çağıran gerekçesi): {sayi_kapali_neden.strip()}"
                     + (f" — bastırılan engel {len(engel)}" if engel else ""))
        rapor["sayi_kapali"] = sayi_kapali_neden.strip()
        engel = []
    rapor["engel"] += engel
    rapor["bilgi"] += bilgi
    for x in bilgi:
        print("  ", x)
    acik = not rapor["engel"]
    rapor["sonuc"] = "ACIK" if acik else "KAPALI"
    d._yaz_json(os.path.join(d.KLASOR, RAPOR), rapor)
    if acik:
        print(f"KAPI AÇIK: dükkân {simdi['dukkan']} · kova {simdi['kova']}")
    else:
        print("KAPI KAPALI — çıktı YAZILMADI, önceki PostGIS/Excel/GPKG korundu:")
        for x in rapor["engel"]:
            print("   ✗", x)
        print(f"   rapor: {os.path.join(d.KLASOR, RAPOR)}")
    return acik, rapor


def kaydet(rapor, mod):
    """Başarıyla yayımlanan çalıştırmayı geçmişe ekle (sonraki çalıştırmanın tabanı)."""
    yol = os.path.join(d.KLASOR, GECMIS)
    g = d._oku_json(yol) or {"_aciklama": "Yayımlanan her envanter çalıştırmasının sayıları (cikti_kapisi.py). "
                                          "Son giriş = sayı kapısının tabanı. Elle silmeyin."}
    s = dict(rapor["simdi"], zaman=rapor["zaman"], mod=mod)
    if rapor.get("kapi_gec"):
        s["kapi_gec"] = rapor["kapi_gec"]
    g.setdefault("calismalar", []).append(s)
    d._yaz_json(yol, g)
