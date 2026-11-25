# -*- coding: utf-8 -*-
# KAPI SINAMASI (2026-11-25, Opus): koruma mekanizmalarının kendisi çalışıyor mu? Kapıları BİLEREK tetikler.
# Gerçek karar/çıktı dosyalarına YAZMAZ: karar deposu sınaması geçici klasörde, çıktı sınaması sahte
# PostGIS/Excel yazıcılarıyla yapılır. (envanter_kontrol yine denetim.json'u yeniler; bu normaldir.)
#   python kapi_test.py          -> her madde GEÇTİ olmalı (biri kalırsa çıkış 1)
import copy
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dukkan_oku as d  # noqa: E402

SONUC = []


def bak(ad, kosul, ek=""):
    SONUC.append(bool(kosul))
    print(f"  [{'GEÇTİ' if kosul else 'KALDI'}] {ad}" + (f"  :: {ek}" if ek and not kosul else ""))


def karar_deposu_sinama():
    import karar_deposu as kd
    print("— karar deposu (geçici klasör)")
    gercek = d.KLASOR
    tmp = tempfile.mkdtemp(prefix="karar_sinama_")
    try:
        d.KLASOR = tmp
        eski = {"kirp/a.jpg|MERCAN SIGORTA": {"dogru": True, "neden": "eski"},
                "kirp/b.jpg|PEPELO": {"ad": "PEPELO", "neden": "eski"}}
        json.dump(eski, open(os.path.join(tmp, kd.KARAR), "w", encoding="utf-8"), ensure_ascii=False)
        okuma = {"kirp/a.jpg": {"dukkanlar": [{"ad": "MERCAN SIGORTA", "metin": ""}, {"ad": "ERTU SIGORTA", "metin": ""}]}}
        # 1. ortak kırpıntı: iki kayıt aynı kırpıntı; her okuma yalnız en iyi uyan kayda bağlanmalı
        t = kd.Toplu("sinama")
        bag = t.kayitlardan([{"no": 104, "ad": "MERCAN SIGORTA", "kanit": ["kirp/a.jpg"], "deger": {"dogru": True}},
                             {"no": 132, "ad": "ERTU SIGORTA", "kanit": ["kirp/a.jpg"], "deger": {"ad": "ERTUNÇ SİGORTA"}}],
                            okuma=okuma)
        bak("ortak kırpıntı: her okuma tek kayda bağlandı",
            bag.get(104) == ["kirp/a.jpg|MERCAN SIGORTA"] and bag.get(132) == ["kirp/a.jpg|ERTU SIGORTA"], str(bag))
        # 2. eski farklı karar sessizce ezilmez
        t = kd.Toplu("sinama")
        t.ekle("kirp/a.jpg|MERCAN SIGORTA", {"sil": True})
        t.ekle("kirp/c.jpg|YENİ", {"dogru": True})
        r = t.yaz()
        K = json.load(open(os.path.join(tmp, kd.KARAR), encoding="utf-8"))
        bak("eski karar korundu (üstüne yazılmadı)", K["kirp/a.jpg|MERCAN SIGORTA"].get("dogru") and
            r["korundu"] == ["kirp/a.jpg|MERCAN SIGORTA"], str(r))
        bak("yeni karar eklendi + yedek alındı", "kirp/c.jpg|YENİ" in K and r["yedek"] and os.path.exists(r["yedek"]))
        bak("günlük satırı yazıldı", os.path.exists(os.path.join(tmp, kd.GUNLUK)))
        # 3. bilerek değiştirme yalnız açık izinle ve günlüğe eski değerle
        t = kd.Toplu("sinama")
        t.ekle("kirp/a.jpg|MERCAN SIGORTA", {"sil": True})
        r = t.yaz(ustune_yaz={"kirp/a.jpg|MERCAN SIGORTA"})
        gun = [json.loads(s) for s in open(os.path.join(tmp, kd.GUNLUK), encoding="utf-8")]
        bak("açık izinle değişti, eski değer günlükte", r["degistir"] and gun[-1]["eski"].get("dogru"))
        # 4. aynı yazımda aynı anahtara farklı karar -> hiçbir şey yazılmaz
        once = open(os.path.join(tmp, kd.KARAR), encoding="utf-8").read()
        t = kd.Toplu("sinama")
        t.ekle("kirp/d.jpg|X", {"dogru": True}, kim="#1")
        t.ekle("kirp/d.jpg|X", {"sil": True}, kim="#2")
        try:
            t.yaz()
            bak("çakışma yazımı durdurdu", False, "KararCakisma beklenirdi")
        except kd.KararCakisma:
            bak("çakışma yazımı durdurdu", open(os.path.join(tmp, kd.KARAR), encoding="utf-8").read() == once)
        # 5. biçim hatası (neden yok / iki karar birden)
        t = kd.Toplu("sinama")
        t.ekle("kirp/e.jpg|Y", {"dogru": True, "sil": True})
        try:
            t.yaz()
            bak("biçim hatası reddedildi", False)
        except kd.KararHatasi:
            bak("biçim hatası reddedildi", True)
        # 6. yazıcı dışı değişiklik D10'da görünür
        K = json.load(open(os.path.join(tmp, kd.KARAR), encoding="utf-8"))
        K["kirp/f.jpg|ELLE"] = {"sil": True, "neden": "elle"}
        json.dump(K, open(os.path.join(tmp, kd.KARAR), "w", encoding="utf-8"), ensure_ascii=False)
        bak("yazıcı dışı değişiklik yakalandı", any(kd.KARAR in u for u in kd.denetle(sessiz=True)["uyari"]))
        # 7-11. KOVA (2026-11-25): kova_karar.json da aynı güvenli yazıcıdan geçer
        kv = {"kirp/k1.jpg": {"dogru": True, "birlestir": "kirp/k2.jpg", "neden": "eski"},
              "kirp/k2.jpg": {"dogru": True, "neden": "eski"}}
        json.dump(kv, open(os.path.join(tmp, kd.KOVA), "w", encoding="utf-8"), ensure_ascii=False)
        kd.Toplu("sinama", kd.KOVA).yaz()                     # özet oluşsun
        kd._ozet_yaz(kd.KOVA)
        t = kd.Toplu("sinama", kd.KOVA)
        t.ekle("kirp/k1.jpg", {"dogru": True})                # sayfa yeniden 'doğru' dedi
        t.ekle("kirp/k3.jpg", {"sil": True})
        r = t.yaz()
        K = json.load(open(os.path.join(tmp, kd.KOVA), encoding="utf-8"))
        bak("kova: birleştirme bilgisi korundu, yeni karar eklendi + yedek",
            K["kirp/k1.jpg"].get("birlestir") == "kirp/k2.jpg" and K["kirp/k3.jpg"].get("sil") and r["yedek"]
            and r["ayni"] == ["kirp/k1.jpg"], str(r))
        t = kd.Toplu("sinama", kd.KOVA)
        t.ekle("kirp/k2.jpg", {"sil": True})
        r = t.yaz()
        K = json.load(open(os.path.join(tmp, kd.KOVA), encoding="utf-8"))
        bak("kova: eski 'doğru' kararı sessizce ezilmedi", K["kirp/k2.jpg"].get("dogru") and r["korundu"] == ["kirp/k2.jpg"])
        once = open(os.path.join(tmp, kd.KOVA), encoding="utf-8").read()
        t = kd.Toplu("sinama", kd.KOVA)
        t.ekle("kirp/k4.jpg", {"dogru": True}, kim="#1")
        t.ekle("kirp/k4.jpg", {"sil": True}, kim="#2")
        try:
            t.yaz()
            bak("kova: ortak kırpıntı çakışması yazımı durdurdu", False)
        except kd.KararCakisma:
            bak("kova: ortak kırpıntı çakışması yazımı durdurdu", open(os.path.join(tmp, kd.KOVA), encoding="utf-8").read() == once)
        t = kd.Toplu("sinama", kd.KOVA)
        t.ekle("kirp/k5.jpg|AD", {"dogru": True})
        t.ekle("kirp/k6.jpg", {"dogru": True, "bicim": "uzay_gemisi"})
        bak("kova: biçim hatası reddedildi", len(t.hatalar) == 2, str(t.hatalar))
        K["kirp/k9.jpg"] = {"sil": True, "neden": "elle"}
        json.dump(K, open(os.path.join(tmp, kd.KOVA), "w", encoding="utf-8"), ensure_ascii=False)
        bak("kova: yazıcı dışı değişiklik D10'da yakalandı", any(kd.KOVA in u for u in kd.denetle(sessiz=True)["uyari"]))
    finally:
        d.KLASOR = gercek
        shutil.rmtree(tmp, ignore_errors=True)


def sayi_sinama():
    import cikti_kapisi as kapi
    print("— sayı kapısı (birim)")
    on = {"dukkan": 1302, "kova": 495, "tur": {"banka_finans": 31, "yeme_icme": 161},
          "karar": {"sil": 100, "birlestir_kirp": 50, "tur_dukkan_degil": 10, "kova_sil": 5}}
    s = copy.deepcopy(on)
    s["dukkan"] = 1270                                                   # 32 açıklamasız düşüş
    bak("açıklamasız 32 dükkân düşüşü engellendi", kapi.sayi_denetle(s, on)[0])
    s["karar"]["sil"] = 130                                              # 30 yeni sil kararı açıklıyor
    bak("yeni sil kararlarıyla açıklanan düşüş geçti", not kapi.sayi_denetle(s, on)[0], str(kapi.sayi_denetle(s, on)[0]))
    s = copy.deepcopy(on)
    s["tur"]["banka_finans"] = 26                                        # tür kayması 5 (eşik 3)
    bak("tür sayısı kayması engellendi", kapi.sayi_denetle(s, on)[0])
    s = copy.deepcopy(on)
    s["kova"] = 470
    bak("kova düşüşü engellendi", kapi.sayi_denetle(s, on)[0])
    s = copy.deepcopy(on)
    s["dukkan"], s["tur"]["yeme_icme"] = 1300, 159
    bak("küçük (eşik altı) değişim geçti", not kapi.sayi_denetle(s, on)[0])
    # 2026-11-25 yan dükkân kaybı (D14/D15): yalnız YENİ aday grubu kapıyı kapatır
    on2 = dict(copy.deepcopy(on), yan_dukkan=[{"ad": "ESKİ", "anahtar": ["kirp/a.jpg|ESKİ", "kirp/b.jpg|ESKİ"]}])
    s = dict(copy.deepcopy(on), yan_dukkan=[{"ad": "ESKİ", "anahtar": ["kirp/b.jpg|ESKİ"]}])
    bak("aynı yan dükkân birikimi geçti", not kapi.sayi_denetle(s, on2)[0], str(kapi.sayi_denetle(s, on2)[0]))
    s["yan_dukkan"].append({"ad": "YENER", "anahtar": ["kirp/400.jpg|YENER", "kirp/405.jpg|YENER"]})
    bak("yeni yan dükkân kaybı adayı engellendi", any("YENER" in x for x in kapi.sayi_denetle(s, on2)[0]))
    bak("tabanda yan_dukkan alanı yoksa engel yok", not kapi.sayi_denetle(s, on)[0])


def yan_dukkan_sinama():
    """BENAKS yanı vakası (2026-11-25, kullanıcı Mapillary fotoğrafı) sentetik fikstürle: düzeltme ÖNCESİ kararlarla
    YUSUFOĞLU (neden komşu adı anıyor), YENER (iki görüş, toplu silme, yan dükkân envanterde), SİMİTÇİ (kova iddiası,
    yakında kova yok) kayıp adayı; 'AYLA DÖNER' kesik komşu. Düzeltilmiş envanterde aday yok; tek kırpıntılı logo
    silmesi (gürültü) listelenmez."""
    import yan_dukkan as yd
    print("— yan dükkân kaybı denetimi (sentetik)")
    la, lo = 40.18239, 29.09592
    m = 1 / 111000.0                                    # ~1 m enlem
    yer = {"Y1": {"lat": la, "lon": lo, "kirpintilar": []}, "Y2": {"lat": la + 4 * m, "lon": lo, "kirpintilar": []},
           "Y3": {"lat": la - 12 * m, "lon": lo, "kirpintilar": []}, "Y4": {"lat": la + 300 * m, "lon": lo, "kirpintilar": []},
           "Y5": {"lat": la + 2 * m, "lon": lo, "kirpintilar": []}}

    def ok(y, *adlar):
        return {"yer": y, "dukkanlar": [{"ad": a, "metin": a, "kesik": False} for a in adlar]}
    okuma = {"kirp/400.jpg": ok("Y1", "YAYLA DÖNER", "YUSUFOĞLU DÖNER SALONU", "YENER"),
             "kirp/405.jpg": ok("Y2", "YUSUFOĞULLARI", "YENER"),
             "kirp/3037.jpg": ok("Y5", "YAYLA DÖNER"),
             "kirp/379.jpg": ok("Y3", "SİMİTÇİ"),
             "kirp/9000.jpg": ok("Y4", "MÜLLÜ AKÜ")}
    K = {"kirp/400.jpg|YENER": {"sil": True, "neden": "goz_kontrol"},
         "kirp/405.jpg|YENER": {"sil": True, "neden": "goz_kontrol"},
         "kirp/405.jpg|YUSUFOĞULLARI": {"sil": True, "neden": "goz_kontrol"}}
    T = {"kirp/400.jpg|YUSUFOĞLU DÖNER SALONU": {"tur": "silindi_goz", "neden": "YAYLA DÖNER tabelasının yanlış okunması (1 m)"},
         "kirp/379.jpg|SİMİTÇİ": {"tur": "silindi_goz", "neden": "çöp kovası üzerindeki yazı, dükkân değil"},
         "kirp/9000.jpg|MÜLLÜ AKÜ": {"tur": "silindi_goz", "neden": "MUTLU AKÜ logosu, ayrı dükkân değil"}}
    kova = [(la - 36 * m, lo)]                          # SİMİTÇİ'ye 24 m
    once = [{"ad": "AYLA DÖNER", "lat": la, "lon": lo, "kirp": "kirp/400.jpg"}]
    kay, kes = yd.adaylar(once, okuma=okuma, yer=yer, K=K, T=T, elenen=set(), teyit=[], kova=kova)
    adlar = {yd._n(a["ad"]) for a in kay}
    bak("YUSUFOĞLU (neden komşu adı anıyor) aday", any("yusufoglu" in a for a in adlar), str(kay))
    bak("YENER (iki görüş + toplu silme) aday", "yener" in adlar, str(kay))
    bak("SİMİTÇİ (kova iddiası doğrulanamıyor) aday", "simitci" in adlar, str(kay))
    bak("AYLA DÖNER kesik komşu", any(k["ad"] == "AYLA DÖNER" and k["tam_okuma"] == "YAYLA DÖNER" for k in kes), str(kes))
    bak("tek kırpıntılı logo silmesi listelenmedi", "mullu aku" not in adlar, str(kay))
    sonra = [{"ad": a, "lat": la, "lon": lo, "kirp": "kirp/400.jpg"} for a in
             ("YAYLA DÖNER ASIM USTA", "YUSUFOĞULLARI DÖNER SALONU", "YENER")] + \
            [{"ad": "SİMİTÇİ", "lat": la - 12 * m, "lon": lo, "kirp": "kirp/379.jpg"}]
    kay2, kes2 = yd.adaylar(sonra, okuma=okuma, yer=yer, K=K, T=T, elenen=set(), teyit=[], kova=kova)
    bak("düzeltilmiş envanterde aday yok", not kay2 and not kes2, f"{kay2} {kes2}")


def uctan_uca_sinama():
    """Gerçek kayıtlarla: (a) bugünkü hat kapıdan geçer, (b) bir regresyon testini bozan kayıt kaybı ve
    (c) açıklamasız sayı düşüşü kapıyı kapatır ve envanter_cikti.main PostGIS/Excel'e YAZMAZ."""
    import cikti_kapisi as kapi
    import envanter_cikti as ec
    import postgis_aktar as pa
    print("— uçtan uca (gerçek kayıtlar, sahte yazıcılar)")
    yazildi = []
    asil = (pa.envanter_yukle, ec.yaz, ec.kayitlar, kapi.kaydet, d._yaz_json, sys.argv)
    gercek_kayitlar = ec.kayitlar
    # envanter_kontrol bozuk senaryolarda dukkan_supheli.json kuyruklarını (tur_supheli/kayip_aday/kesik_komsu)
    # sahte kayıtlarla yeniden yazar: sınama sonunda eski haline döndür
    sy = os.path.join(d.KLASOR, "dukkan_supheli.json")
    sy_yedek = open(sy, "rb").read() if os.path.exists(sy) else None
    try:
        pa.envanter_yukle = lambda *a, **k: yazildi.append("postgis")
        ec.yaz = lambda *a, **k: yazildi.append("excel")
        kapi.kaydet = lambda *a, **k: yazildi.append("gecmis")

        def _yaz(yol, veri, _asil=asil[4]):            # atm_noktalari.json'u gerçek dosyaya yazma
            if os.path.basename(yol) == "atm_noktalari.json":
                return yazildi.append("atm")
            return _asil(yol, veri)
        d._yaz_json = _yaz
        sys.argv = ["envanter_cikti.py", "--dosya"]
        dk, kv, at = gercek_kayitlar()
        acik, _ = kapi.denetle(dk, kv)
        bak("bugünkü hat kapıdan geçer (calisma_gecmisi tabanı)", acik)        # (b) MERCAN SIGORTA kaybolursa (ortak kırpıntı ezilmesi) test 16 kalır -> kapı kapalı, hiçbir şey yazılmaz
        bozuk = [r for r in dk if d._norm(r["ad"]) != d._norm("MERCAN SIGORTA")]
        ec.kayitlar = lambda: (bozuk, kv, at)
        yazildi.clear()
        try:
            ec.main()
            bak("bozuk regresyon -> çıkış 2, yazım yok", False, "SystemExit beklenirdi")
        except SystemExit as e:
            bak("bozuk regresyon -> çıkış 2, yazım yok", e.code == 2 and not yazildi, f"kod {e.code} yazılan {yazildi}")
        # (c) açıklamasız 40 dükkân kaybı (testlerin bakmadığı kayıtlar) -> sayı kapısı
        test_kirp = {t["kirp"] for t in d._oku_json(os.path.join(d.KLASOR, "ad_duzeltme_testi.json"))["testler"]}
        yer, ok = d._oku_json(d.YER_YOL), d._oku_json(d.OKUMA_YOL)
        tp = [yer[ok[k]["yer"]] for k in test_kirp]
        uzak = [r for r in dk if all(d._m((y["lat"], y["lon"]), (r["lat"], r["lon"])) > 100 for y in tp)]
        at_kirp = {r["kirp"] for r in uzak[:40]}
        eksik = [r for r in dk if r["kirp"] not in at_kirp or r not in uzak[:40]]
        ec.kayitlar = lambda: (eksik, kv, at)
        yazildi.clear()
        try:
            ec.main()
            bak("açıklamasız düşüş -> çıkış 2, yazım yok", False, "SystemExit beklenirdi")
        except SystemExit as e:
            r = d._oku_json(os.path.join(d.KLASOR, kapi.RAPOR))
            bak("açıklamasız düşüş -> çıkış 2, yazım yok", e.code == 2 and not yazildi
                and any("dükkân toplam" in x for x in r["engel"]), f"kod {e.code} yazılan {yazildi} {r.get('engel')}")
        # (d) aynı düşüş --kapi-gec ile bilinçli geçilir (yazıcılar çağrılır, geçmişe not düşülür)
        sys.argv = ["envanter_cikti.py", "--dosya", "--kapi-gec=sinama"]
        yazildi.clear()
        ec.main()
        bak("--kapi-gec ile bilinçli geçiş yazar ve geçmişe kaydeder", "excel" in yazildi and "gecmis" in yazildi,
            str(yazildi))
    finally:
        pa.envanter_yukle, ec.yaz, ec.kayitlar, kapi.kaydet, d._yaz_json, sys.argv = asil
        if sy_yedek is not None:
            with open(sy, "wb") as f:
                f.write(sy_yedek)


if __name__ == "__main__":
    karar_deposu_sinama()
    sayi_sinama()
    yan_dukkan_sinama()
    uctan_uca_sinama()
    print(f"KAPI SINAMASI: {sum(SONUC)}/{len(SONUC)} geçti")
    sys.exit(0 if all(SONUC) else 1)
