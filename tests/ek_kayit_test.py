# -*- coding: utf-8 -*-
"""Ek kayıtlar (ek_kayitlar.json, 2026-12-03) — geçici klasör fikstürü; canlı dosyaya YAZMAZ.
Sınar: eski kayıt korunur · ikinci çalıştırma yinelenme üretmez · inceleme asla Yüksek değil · dedup (anahtar /
kanıt / mesafe) · kaldirildi açıklanır · gerçek silme / dosyadan kimlik silme / dosya yok / bozuk dosya ENGEL ·
--kapi-gec ve sayi=False 3a'yı geçmez · PostGIS: geçersiz dosya / korunan kaynak / tanımsız kaynak reddi ve
yinelenen anahtarda geri alma (yalnız geliştirme şemasında; canlı 'public' şemada PostGIS bölümü ATLANIR).
Gerçek klasörde ek_kayitlar.json varsa: yayın kümesinde tüm ek kimlikler yayında ya da birleşmiş olmalı."""
import copy
import json
import os
import shutil
import sys
import tempfile

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK)
import dukkan_oku as d  # noqa: E402
import ek_kayit  # noqa: E402
import cikti_kapisi as kapi  # noqa: E402

HATA = []


def bak(ad, kosul):
    print(f"  [{'GEÇTİ' if kosul else 'KALDI'}] {ad}")
    if not kosul:
        HATA.append(ad)


def dk(kirp, ad, lat, lon, tur="giyim", guven="Yüksek"):
    return {"ad": ad, "tur": tur, "tur_ad": tur, "tur_kaynak": "test", "mahalle": "M", "lat": lat, "lon": lon,
            "teyit": "t", "google_maps": "g", "mapillary": "m", "kirp": kirp, "guven": guven, "guven_neden": "hat"}


def kv(kirp, lat, lon, bicim="yuvarlak", guven="Yüksek"):
    return {"bicim": bicim, "mahalle": "M", "lat": lat, "lon": lon, "teyit": "t", "google_maps": "g",
            "mapillary": "m", "kirp": kirp, "guven": guven}


def ek(ek_id, varlik, kayit, durum="inceleme", kaynak="test_ek", **ekstra):
    e = {"ek_id": ek_id, "varlik": varlik, "kaynak": kaynak, "olusturma": "2026-12-03T10:00:00", "durum": durum,
         "dogrulama": {"kim": "test", "sinif": "gercek", "not": "n"}, "kayit": kayit}
    e.update(ekstra)
    return e


# hat: 3 dükkân + 2 kova. ek: 1 doğrulandı + 1 inceleme (yeni), 1 aynı anahtar, 1 kanıt ortak, 1 25 m içi aynı ad,
# 1 kaldırıldı; kova: 1 yeni inceleme, 1 6 m içi aynı biçim.
HAT_DK = [dk("k/a.jpg", "ALFA GIYIM", 40.2000, 29.1000), dk("k/b.jpg", "BETA MARKET", 40.2010, 29.1010),
          dk("k/c.jpg", "GAMA FIRIN", 40.2020, 29.1020, tur="firin_pastane")]
HAT_KV = [kv("k/kv1.jpg", 40.2100, 29.1100), kv("k/kv2.jpg", 40.2110, 29.1110)]
VERI = {"surum": 1, "kayitlar": [
    ek("e/d1", "dukkan", dk("k/x1.jpg", "YENI DOGRU", 40.2500, 29.1500), durum="dogrulandi"),
    ek("e/d2", "dukkan", dk("k/x2.jpg", "YENI SUPHELI", 40.2510, 29.1510)),
    ek("e/d3", "dukkan", dk("k/a.jpg", "ALFA GIYIM", 40.2000, 29.1000)),                       # aynı anahtar
    ek("e/d4", "dukkan", dk("k/x4.jpg", "BETA MARKET", 40.3000, 29.3000), kanit=["k/b.jpg"]),  # ortak kanıt
    ek("e/d5", "dukkan", dk("k/x5.jpg", "GAMA FIRIN", 40.20205, 29.10205, tur="firin_pastane")),  # ~7 m aynı ad
    ek("e/d6", "dukkan", dk("k/x6.jpg", "KALDIRILAN", 40.2600, 29.1600), durum="kaldirildi",
       kaldirma={"neden": "yanlış pozitif", "zaman": "2026-12-03T11:00:00", "kim": "test"}),
    ek("e/k1", "kova", kv("k/xk1.jpg", 40.2700, 29.1700)),
    ek("e/k2", "kova", kv("k/xk2.jpg", 40.21002, 29.11002)),                                  # ~3 m aynı biçim
]}


def birim():
    print("== ek_kayit birim ==")
    bak("geçerli dosya hatasız", ek_kayit.denetle_veri(VERI) == [])
    v = copy.deepcopy(VERI)
    v["kayitlar"].append(copy.deepcopy(v["kayitlar"][0]))
    bak("yinelenen ek_id hata", any("yinelenmiş" in h for h in ek_kayit.denetle_veri(v)))
    v = copy.deepcopy(VERI)
    v["kayitlar"][0]["kaynak"] = "mapillary_envanter"
    bak("korunan kaynak hata", any("kaynak" in h for h in ek_kayit.denetle_veri(v)))
    v = copy.deepcopy(VERI)
    del v["kayitlar"][5]["kaldirma"]
    bak("kaldirildi + kaldirma yok hata", any("kaldirma" in h for h in ek_kayit.denetle_veri(v)))
    v = copy.deepcopy(VERI)
    v["kayitlar"][1]["kayit"]["kirp"] = ""
    bak("zorunlu alan eksik hata", any("eksik" in h for h in ek_kayit.denetle_veri(v)))

    hat_dk, hat_kv = copy.deepcopy(HAT_DK), copy.deepcopy(HAT_KV)
    D, K, s = ek_kayit.birlestir(hat_dk, hat_kv, VERI)
    bak("hat listeleri değişmedi", hat_dk == HAT_DK and hat_kv == HAT_KV)
    bak("eski (hat) kayıtlar korunur, sırası aynı", D[:3] == HAT_DK and K[:2] == HAT_KV)
    bak("yeni ek dükkân yayında (d1, d2)", [r["_ek_id"] for r in D[3:]] == ["e/d1", "e/d2"])
    bak("aynı anahtar / ortak kanıt / 25 m aynı ad -> birlesti",
        [s[k]["durum"] for k in ("e/d3", "e/d4", "e/d5")] == ["birlesti"] * 3)
    bak("kaldirildi yayımlanmaz", s["e/d6"]["durum"] == "kaldirildi" and all(r.get("_ek_id") != "e/d6" for r in D))
    bak("kova: yeni yayında, 6 m aynı biçim birlesti", s["e/k1"]["durum"] == "yayinda" and s["e/k2"]["durum"] == "birlesti")
    g = {r["_ek_id"]: r["guven"] for r in D + K if r.get("_ek_id")}
    bak("doğrulandı Yüksek, inceleme Düşük", g == {"e/d1": "Yüksek", "e/d2": "Düşük", "e/k1": "Düşük"})
    bak("inceleme notu guven_neden'de", "İNCELEME" in next(r["guven_neden"] for r in D if r.get("_ek_id") == "e/d2"))
    v = copy.deepcopy(VERI)
    v["kayitlar"][1]["kayit"]["guven"] = "Yüksek"          # dosyada elle Yüksek yazılsa bile
    D2, _, _ = ek_kayit.birlestir(HAT_DK, HAT_KV, v)
    bak("inceleme kaydı dosyada 'Yüksek' yazsa da Düşük yayımlanır",
        next(r["guven"] for r in D2 if r.get("_ek_id") == "e/d2") == "Düşük")
    uzak = copy.deepcopy(VERI)
    uzak["kayitlar"] = [ek("e/u", "dukkan", dk("k/u.jpg", "BASKA AD", 40.20201, 29.10201))]
    bak("yakın ama farklı ad birleşmez", ek_kayit.birlestir(HAT_DK, HAT_KV, uzak)[2]["e/u"]["durum"] == "yayinda")
    uzak["kayitlar"] = [ek("e/u", "kova", kv("k/u.jpg", 40.2101, 29.1101))]   # ~14 m
    bak("kova 6 m dışı birleşmez", ek_kayit.birlestir(HAT_DK, HAT_KV, uzak)[2]["e/u"]["durum"] == "yayinda")

    # ikinci çalıştırma: hat aynı -> aynı küme; anahtarlar tekil; sınıflama kayıp yok
    D_b, K_b, s_b = ek_kayit.birlestir(copy.deepcopy(HAT_DK), copy.deepcopy(HAT_KV), VERI)
    bak("ikinci çalıştırma aynı küme (idempotent)", D_b == D and K_b == K and s_b == s)
    an = [ek_kayit.anahtar("dukkan", r) for r in D] + [ek_kayit.anahtar("kova", r) for r in K]
    bak("yayın kümesinde yinelenen anahtar yok", len(an) == len(set(an)))
    sn, yk = ek_kayit.siniflandir(D, K, VERI)
    bak("siniflandir: kayıp yok, Yüksek inceleme yok", not [k for k, b in sn.items() if b["durum"] == "kayip"] and not yk)
    bak("siniflandir birleşenleri bulur", all(sn[k]["durum"] == "birlesti" for k in ("e/d3", "e/d4", "e/d5", "e/k2")))
    pg = [{a: b for a, b in r.items() if not a.startswith("_")} for r in D]      # PostGIS'ten okunmuş gibi
    sp, yp = ek_kayit.siniflandir(pg, [{a: b for a, b in r.items() if not a.startswith("_")} for r in K], VERI)
    bak("PostGIS biçimi: aynı anahtarlı hat satırı birlesti, ek satırı yayında, Yüksek inceleme yok",
        sp["e/d3"]["durum"] == "birlesti" and sp["e/d2"]["durum"] == "yayinda" and not yp)
    pg2 = [dict(r, guven="Yüksek") if "e/d2" in (r.get("guven_neden") or "") else r for r in pg]
    pk = [{a: b for a, b in r.items() if not a.startswith("_")} for r in K]
    bak("PostGIS biçimi: inceleme kaydı Yüksek ise yakalanır", ek_kayit.siniflandir(pg2, pk, VERI)[1] == ["e/d2"])
    return D, K, s


def kapi_3a(D, K, s, tmp):
    print("== kapı 3a / sayı açıklaması (geçici klasör) ==")
    yol = os.path.join(tmp, ek_kayit.DOSYA)
    with open(yol, "w", encoding="utf-8") as f:
        json.dump(VERI, f, ensure_ascii=False)
    oz = ek_kayit.ozet(s)
    taban = {"dukkan": len(D), "kova": len(K), "tur": {}, "karar": {}, "ek": oz}
    e, _, _, _ = kapi.ek_denetle(D, K, taban)
    bak("tam küme: 3a engel yok", e == [])
    eksik = [r for r in D if r.get("_ek_id") != "e/d2"]
    e, _, _, _ = kapi.ek_denetle(eksik, K, taban)
    bak("ek kayıt yayından düşerse (gerçek silme) KAYIP engeli", any("KAYBI" in x and "e/d2" in x for x in e))
    yuksek = [dict(r, guven="Yüksek") if r.get("_ek_id") == "e/d2" else r for r in D]
    e, _, _, _ = kapi.ek_denetle(yuksek, K, taban)
    bak("inceleme kaydı Yüksek yayımlanırsa engel", any("inceleme" in x for x in e))
    v = copy.deepcopy(VERI)
    v["kayitlar"] = [x for x in v["kayitlar"] if x["ek_id"] != "e/d2"]
    with open(yol, "w", encoding="utf-8") as f:
        json.dump(v, f, ensure_ascii=False)
    e, _, _, _ = kapi.ek_denetle(eksik, K, taban)
    bak("kimlik dosyadan silinirse engel", any("silinmiş" in x and "e/d2" in x for x in e))
    os.remove(yol)
    e, _, _, _ = kapi.ek_denetle(D, K, taban)
    bak("dosya yok ama tabanda ek vardı -> engel", any("YOK" in x for x in e))
    e, _, _, oz0 = kapi.ek_denetle(HAT_DK, HAT_KV, {"dukkan": 3, "kova": 2, "tur": {}, "karar": {}})
    bak("dosya yok ve tabanda ek yok -> engel yok (eski davranış)", e == [] and oz0 is None)
    with open(yol, "w", encoding="utf-8") as f:
        f.write("{bozuk")
    e, _, _, _ = kapi.ek_denetle(D, K, taban)
    bak("bozuk dosya -> engel", any("geçersiz" in x for x in e))

    # kaldırma açıklaması: tabanda yayında olan d2 şimdi kaldirildi -> düşüş açıklanır
    v = copy.deepcopy(VERI)
    v["kayitlar"][1].update(durum="kaldirildi", kaldirma={"neden": "n", "zaman": "z", "kim": "k"})
    with open(yol, "w", encoding="utf-8") as f:
        json.dump(v, f, ensure_ascii=False)
    D3, K3, s3 = ek_kayit.birlestir(HAT_DK, HAT_KV, v)
    e, _, s3k, oz3 = kapi.ek_denetle(D3, K3, taban)
    bak("kaldirildi: 3a engel yok", e == [])
    aci = kapi.ek_aciklama(oz3, taban, s3k)
    bak("kaldirildi açıklaması dükkân 1, tür giyim 1",
        aci["dukkan"]["kaldirildi"] == 1 and aci["tur"]["kaldirildi"].get("giyim") == 1)
    # sayı kapısı: eşik değişmeden; 100 -> 95 düşüşün 5'i ek kaldırma ise açık, açıklama yoksa kapalı
    once = {"dukkan": 100, "kova": 10, "tur": {}, "karar": {}}
    simdi = {"dukkan": 95, "kova": 10, "tur": {}, "karar": {}}
    ek5 = {"dukkan": {"birlesti": 2, "kaldirildi": 3}, "kova": {}, "tur": {}}
    bak("sayı: açıklanan ek düşüşü engel değil", kapi.sayi_denetle(simdi, once, ek5)[0] == [])
    bak("sayı: açıklanmayan düşüş (gerçek silme) engel", kapi.sayi_denetle(simdi, once)[0] != [])
    bak("eşik değişmedi (3..20, %3)", kapi.esik(100) == 3 and kapi.esik(10) == 3 and kapi.esik(1000) == 20)
    with open(yol, "w", encoding="utf-8") as f:
        json.dump(VERI, f, ensure_ascii=False)


def kapi_gecilmez(D, K, tmp):
    """denetle(): --kapi-gec ve sayi=False 3a ek engellerini GEÇMEZ (adım 1/2 sahte)."""
    print("== --kapi-gec / sayi=False 3a'yı geçmez ==")
    import types
    sahte_adt = types.SimpleNamespace(olc=lambda r: (1, 1))
    sahte_ek = types.SimpleNamespace(main=lambda: "PASS", SON_YAN={})
    eski_mod = {m: sys.modules.get(m) for m in ("ad_duzeltme_test", "envanter_kontrol")}
    eski_ozet, eski_argv = kapi.ozet, sys.argv
    sys.modules["ad_duzeltme_test"], sys.modules["envanter_kontrol"] = sahte_adt, sahte_ek
    kapi.ozet = lambda a, b: {"dukkan": len(a), "kova": len(b), "tur": {}, "karar": {}}
    try:
        with open(os.path.join(tmp, kapi.GECMIS), "w", encoding="utf-8") as f:
            json.dump({"calismalar": [{"dukkan": len(D), "kova": len(K), "tur": {}, "karar": {},
                                       "ek": ek_kayit.ozet(ek_kayit.birlestir(HAT_DK, HAT_KV, VERI)[2])}]}, f)
        eksik = [r for r in D if r.get("_ek_id") != "e/d1"]
        sys.argv = ["x", "--kapi-gec=test gerekçesi"]
        acik, r = kapi.denetle(eksik, K)
        bak("--kapi-gec ile ek kaybı yine KAPALI", not acik and any("KAYBI" in x for x in r["engel"]))
        sys.argv = ["x"]
        acik, r = kapi.denetle(eksik, K, sayi=False, sayi_kapali_neden="test")
        bak("sayi=False ile ek kaybı yine KAPALI", not acik and any("KAYBI" in x for x in r["engel"]))
        acik, r = kapi.denetle(D, K)
        bak("tam yayın kümesi AÇIK", acik)
    finally:
        sys.argv, kapi.ozet = eski_argv, eski_ozet
        for m, v in eski_mod.items():
            if v is None:
                sys.modules.pop(m, None)
            else:
                sys.modules[m] = v


def postgis(tmp):
    """Yalnız geliştirme şemasında (current_schema gelistirme_*). Canlı 'public'te ATLANIR."""
    print("== PostGIS reddi / geri alma ==")
    import postgis_aktar as pa
    yol = os.path.join(tmp, ek_kayit.DOSYA)
    with open(yol, "w", encoding="utf-8") as f:
        f.write("{bozuk")
    try:
        pa.envanter_yukle([], [])
        bak("bozuk ek dosyası: PostGIS'e yazmadan çıkar", False)
    except SystemExit as x:
        bak("bozuk ek dosyası: PostGIS'e yazmadan çıkar", "geçersiz" in str(x))
    eski_korunan = pa.KORUNAN_KAYNAK          # 2026-12-08: yol_durumu kalkınca tek korunan = hat; mekanizma geçici adla sınanır
    pa.KORUNAN_KAYNAK = set(eski_korunan) | {"korunan_deneme"}
    try:
        pa.envanter_yukle([dict(HAT_DK[0], _kaynak="korunan_deneme")], [], ek_kaynaklar=[])
        bak("korunan kaynağa ek yazımı reddedilir", False)
    except SystemExit as x:
        bak("korunan kaynağa ek yazımı reddedilir", "hat kaynağıyla" in str(x))
    finally:
        pa.KORUNAN_KAYNAK = eski_korunan
    # 2026-12-03: gerçek PostGIS senaryoları YALNIZ ayrı geliştirme instance'ında (ENVANTER_ORTAM=gelistirme) koşar;
    # bu modda atlama BAŞARISIZLIKTIR. Mod dışında hiç bağlanılmaz (canlı 5432'ye bağlantı denemesi yok).
    if not getattr(pa, "GELISTIRME", False):      # canlı kopyada özniteliği yok: gerçek PostGIS senaryosu atlanır
        print("  [ATLANDI] ENVANTER_ORTAM=gelistirme değil: gerçek PostGIS senaryosu koşmaz (bağlanılmadı)")
        return
    try:
        import psycopg
        con = psycopg.connect(**pa.BAGLANTI, connect_timeout=5)
        pa._go.kimlik_dogrula(con, pa.GELISTIRME_AYAR)
        sema = con.execute("SELECT current_schema()").fetchone()[0]
        con.rollback()
    except Exception as x:  # noqa: BLE001
        bak(f"geliştirme PostGIS'e bağlanıp kimlik doğrulanır ({x.__class__.__name__}: {str(x)[:160]})", False)
        return
    bak(f"geliştirme kimliği doğru (port {pa.BAGLANTI['port']}, db {pa.BAGLANTI['dbname']}, şema {sema})",
        sema == pa.GELISTIRME_AYAR["sema"])

    def imza():
        out = {}
        for t in ("tarama", "dukkanlar", "kovalar", "duzeltme"):
            out[t] = con.execute(f"SELECT count(*), md5(coalesce(string_agg(md5(row(t.*)::text), '' ORDER BY "
                                 f"md5(row(t.*)::text)), '')) FROM {t} t").fetchone()
        con.rollback()
        return out
    once = imza()
    kaynaklar = [r[0] for r in con.execute("SELECT DISTINCT kaynak FROM tarama")]
    con.rollback()
    ek_k = sorted(set(kaynaklar) - {"mapillary_envanter"})
    if not ek_k:                           # tanımsız kaynak yoksa çağrı gerçekten yazar: senaryo kurulamaz
        con.close()
        bak("geliştirme veritabanında ek tarama kaynağı var (senaryo kurulabilir)", False)
        return
    try:
        pa.envanter_yukle(list(HAT_DK), [], ek_kaynaklar=[])
        bak("tanımsız kaynak (dosyada yok) -> hiçbir şey yazılmaz", False)
    except SystemExit as x:
        bak("tanımsız kaynak (dosyada yok) -> hiçbir şey yazılmaz", "tanımsız" in str(x))
    bak("  imza değişmedi", imza() == once)
    cift = [dict(HAT_DK[0], _kaynak=ek_k[0])]
    try:
        pa.envanter_yukle(list(HAT_DK) + cift, [], ek_kaynaklar=ek_k)
        bak("hat + ek aynı anahtar -> geri alınır", False)
    except SystemExit as x:
        bak("hat + ek aynı anahtar -> geri alınır", "yinelenen" in str(x))
    bak("  geri alma sonrası tablo imzası değişmedi (dizi sayacı hariç)", imza() == once)
    con.close()


def gercek_klasor():
    print("== gerçek klasör (ENVANTER_KLASOR) ==")
    veri, hata = ek_kayit.oku()
    if veri is None and not hata:
        print(f"  [ATLANDI] {ek_kayit.yol()} yok")
        return
    bak("ek_kayitlar.json geçerli", not hata)
    if hata:
        return
    import envanter_cikti as ec
    dkk, kvv = ec.yayin_kayitlari()[:2]
    s, yk = ek_kayit.siniflandir(dkk, kvv, veri)
    kayip = [k for k, b in s.items() if b["durum"] == "kayip"]
    bak(f"tüm ek kayıtlar ({len(s)}) yayında/birleşmiş/kaldırılmış; kayıp {kayip[:5]}", not kayip)
    bak("inceleme kaydı Yüksek yayımlanmıyor", not yk)
    an = [ek_kayit.anahtar("dukkan", r) for r in dkk]
    bak(f"yayın kümesinde yinelenen dükkân anahtarı yok ({len(an)})", len(an) == len(set(an)))
    an = [r["kirp"] for r in kvv]
    bak(f"yayın kümesinde yinelenen kova anahtarı yok ({len(an)})", len(an) == len(set(an)))
    dk2, kv2 = ec.yayin_kayitlari()[:2]
    bak("ikinci çağrı aynı küme", dk2 == dkk and kv2 == kvv)


def main():
    tmp = tempfile.mkdtemp(prefix="ek_kayit_test_")
    gercek = d.KLASOR
    try:
        D, K, s = birim()
        d.KLASOR = tmp                     # ek_kayit.oku / kapı dosyaları geçici klasöre
        kapi_3a(D, K, s, tmp)
        kapi_gecilmez(D, K, tmp)
        postgis(tmp)
    finally:
        d.KLASOR = gercek
        shutil.rmtree(tmp, ignore_errors=True)
    gercek_klasor()
    print(f"ek kayıt testi: {'GEÇTİ' if not HATA else 'KALDI ' + str(len(HATA))}")
    return 1 if HATA else 0


if __name__ == "__main__":
    sys.exit(main())
