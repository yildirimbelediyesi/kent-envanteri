# -*- coding: utf-8 -*-
"""Otomatik mod testleri (2026-12-01): güven bandı sınırları, mod kapalıyken sıfır fark, otomatik modda kayıt
silinmemesi, kapı davranışı (bütünlük engeller, yeni veride sayı değişimi yalnız uyarı). Fikstür (tests/veri/mini)
geçici klasöre kopyalanır; canlı veriye, ağa, Ollama'ya, PostgreSQL'e dokunmaz.
  python tests/otomatik_mod_test.py      (0 geçti / 1 düştü)"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

TESTLER = os.path.dirname(os.path.abspath(__file__))
KOK = os.path.dirname(TESTLER)
sys.path.insert(0, KOK)
sys.path.insert(0, TESTLER)
import otomatik_mod as om  # noqa: E402

HATA = []


def bak(kosul, ad):
    print(("  GEÇTİ " if kosul else "  KALDI ") + ad)
    if not kosul:
        HATA.append(ad)


def birim():
    print("== bant sınırları")
    bak(om.varlik_bant(0.5, 0.05) == "yuksek" and om.varlik_bant(0.4999, 0.05) == "orta", "model: 0.5 yüksek sınırı")
    bak(om.varlik_bant(0.05, 0.05) == "dusuk" and om.varlik_bant(0.0501, 0.05) == "orta", "model: ret eşiği düşük sınırı")
    bak(om.varlik_bant(0.7) == "yuksek" and om.varlik_bant(0.6999) == "orta" and om.varlik_bant(0.3) == "dusuk"
        and om.varlik_bant(0.3001) == "orta", "basit puan: 0.7 / 0.3 sınırları")
    bak(om.ad_bant({"sunucu_var": 1, "sunucu_ayni": 0.0}) == "dusuk", "ad: ikinci okuyucu farklı -> düşük")
    bak(om.ad_bant({"sunucu_var": 1, "sunucu_ayni": 1.0}) == "yuksek", "ad: okuyucular aynı, bayrak yok -> yüksek")
    bak(om.ad_bant({"sunucu_var": 1, "sunucu_ayni": 1.0}, ["okuma_farki"]) == "orta"
        and om.ad_bant({"sunucu_var": 1, "sunucu_ayni": 1.0}, kesik=True) == "orta", "ad: aynı + bayrak -> orta")
    bak(om.ad_bant({}) == "orta" and om.ad_bant({"ayirt_yok": 1.0}) == "dusuk", "ad: ikinci okuma yok -> orta/düşük")
    import envanter_cikti as ec
    bak(om.tur_bant(ec.KAYNAK_KURAL) == "yuksek" and om.tur_bant(ec.KAYNAK_GORUNTU) == "orta"
        and om.tur_bant(ec.KAYNAK_YOK) == "dusuk", "tür: kural / görüntü / belirsiz")
    print("== K7: tür kaynağı etiketi (otomatik çıktı)")
    bak(om.KAYNAK_CLAUDE_ADAY == "claude_aday_kumesi", "etiket adı claude_aday_kumesi")
    bak(om.tur_kaynak_otomatik(ec.KAYNAK_GORUNTU) == om.KAYNAK_CLAUDE_ADAY, "görüntü tahmini -> claude_aday_kumesi")
    bak(all(om.tur_kaynak_otomatik(k) == k for k in (ec.KAYNAK_KURAL, ec.KAYNAK_YOK, ec.KAYNAK_GOZ, "kural kararı", None)),
        "kural / belirsiz / göz / None etiketi değişmez")
    bak(om.tur_bant(om.KAYNAK_CLAUDE_ADAY) == om.tur_bant(ec.KAYNAK_GORUNTU) == "orta", "tür güveni bandı değişmedi (orta)")
    p, n = om.basit_puan({})
    bak(p == 0.5 and n == [], "basit puan: sinyal yoksa 0.5")
    p, _ = om.basit_puan({"ilan": 1, "ayirt_yok": 1, "kesik_oran": 1, "sunucu_var": 1, "sunucu_bos": 1, "f_okuma_farki": 1})
    bak(p == 0.0, "basit puan: alt sınır 0'da kırpılır")
    print("== kova bandı (üçlü varsayılan AÇIK; ikili ile kapatılır)")
    bak(om.kova_uclu({}) and not om.kova_uclu({"OTOMATIK_KOVA_BANT": "ikili"}) and om.kova_uclu({"OTOMATIK_KOVA_BANT": "UCLU"}),
        "kova üçlü bant varsayılan açık; OTOMATIK_KOVA_BANT=ikili ile kapanır")
    bak([om.kova_bant(t, e) for t in ("qwen_kova", "supheli", "sorulmadi") for e in (True, False)]
        == ["yuksek", "yuksek", "dusuk", "dusuk", "dusuk", "dusuk"], "ikili: eşleşme yok sayılır (eski davranış)")
    bak([om.kova_bant(t, e, True) for t in ("qwen_kova", "supheli", "sorulmadi") for e in (True, False)]
        == ["yuksek", "orta", "orta", "dusuk", "orta", "dusuk"], "üçlü: Qwen kova × Mapillary eşleşmesi")
    print("== kova Haiku bandı (varsayılan AÇIK; yalnız qwen_kova x eşleşmedi yükselir)")
    ok = {"durum": "tamam", "sonuc": "cop_kovasi", "guven": 0.6}
    bak(om.kova_haiku_acik({}) and not om.kova_haiku_acik({"OTOMATIK_KOVA_HAIKU": "0"})
        and not om.kova_haiku_acik({"OTOMATIK_KOVA_BANT": "ikili"}) and om.kova_haiku_acik({"OTOMATIK_KOVA_BANT": "uclu", "OTOMATIK_KOVA_HAIKU": "1"}),
        "Haiku bandı varsayılan açık (üçlü bantta); HAIKU=0 ya da ikili ile kapanır")
    bak(om.haiku_pozitif(ok) and not om.haiku_pozitif(dict(ok, guven=0.59)) and not om.haiku_pozitif(dict(ok, sonuc="baska_nesne"))
        and not om.haiku_pozitif(dict(ok, sonuc="goremiyorum")) and not om.haiku_pozitif(dict(ok, durum="hata"))
        and not om.haiku_pozitif(dict(ok, guven=None)) and not om.haiku_pozitif(None) and not om.haiku_pozitif({}),
        "haiku_pozitif: yalnız tamam + cop_kovasi + güven>=0.6")
    bak(om.kova_bant("qwen_kova", False, True, ok) == "yuksek", "qwen_kova x eşleşmedi + Haiku olumlu -> yüksek")
    bak(all(om.kova_bant("qwen_kova", False, True, h) == "orta" for h in (None, {}, dict(ok, sonuc="baska_nesne"), dict(ok, guven=0.5))),
        "Haiku olumsuz/belirsiz/yok -> orta kalır (düşürmez)")
    bak(all(om.kova_bant(t, e, True, ok) == om.kova_bant(t, e, True) for t in ("supheli", "sorulmadi") for e in (True, False))
        and om.kova_bant("qwen_kova", True, True, ok) == "yuksek", "şüpheli/sorulmadı'ya ve eşleşmişe Haiku etki etmez")
    bak(all(om.kova_bant(t, e, False, ok) == om.kova_bant(t, e) for t in ("qwen_kova", "supheli", "sorulmadi") for e in (True, False)),
        "ikili bantta Haiku etkisiz (eski davranış bayt bayt aynı)")
    bak([om.kova_bant(t, e, True) == om.kova_bant(t, e, True, None) for t in ("qwen_kova", "supheli", "sorulmadi") for e in (True, False)]
        == [True] * 6, "haiku=None: üçlü tablo değişmedi")
    bak(om.KOVA_HAIKU_DOSYA.startswith(om.CLAUDE_ONEK) and not om.kopyalanir(om.KOVA_HAIKU_DOSYA),
        "Haiku bant dosyası otomatik moda KOPYALANMAZ (salt okuma, kaynaktan)")
    with tempfile.TemporaryDirectory() as tmp:
        def yaz_(ad, ozl):
            with open(os.path.join(tmp, ad), "w", encoding="utf-8") as f:
                json.dump({"type": "FeatureCollection", "features": [{"properties": p} for p in ozl]}, f)
        yaz_("nesneler.geojson", [{"sinif": "kova", "kirp": "k2", "envanter": "eslesti"},
                                  {"sinif": "kova", "kirp": "k3", "envanter": "yeni_aday"},
                                  {"sinif": "tabela", "kirp": "k4", "envanter": "eslesti"}])
        yaz_("kovalar.geojson", [{"kanit": ["k1", "k2"]}, {"kanit": ["k3"]}, {"kanit": ["k4"]}])
        bak(om.kova_eslesme(tmp) == {"k1": True, "k3": False, "k4": False}, "eşleşme: kanıtlardan biri yeter; tabela sayılmaz")
    print("== bayrak varsayılan KAPALI")
    bak(not om.acik([], {}), "bayrak/env yok -> kapalı")
    bak(not om.acik(["--otomatik-suzme"], {"OTOMATIK_MOD": "0"}), "--otomatik-suzme ve OTOMATIK_MOD=0 açmaz")
    bak(om.acik(["--otomatik"], {}) and om.acik([], {"OTOMATIK_MOD": "1"}), "--otomatik / OTOMATIK_MOD=1 açar")
    print("== kopyalama süzgeci")
    bak(not any(om.kopyalanir(a) for a in ("claude_karar.json", "claude_tur.json", "kova_karar.json", "kanit_kirp.json",
                                          "karar_gunluk.jsonl", "claude_yeni.json", "nesneler_zengin.geojson",
                                          "x.json.yedek_1", "a_envanter.gpkg")), "Claude dosyaları ve çıktılar kopyalanmaz")
    bak(om.kopyalanir("dukkan_okuma.json") and om.kopyalanir("nesneler.geojson"), "hat girdileri kopyalanır")
    bak("dukkan_ad_puan.json" in om.CLAUDE_SIZAN_DOSYALAR and not om.kopyalanir("dukkan_ad_puan.json"),
        "Claude etiketli ad puanı (dukkan_ad_puan.json, claude_offline) kopyalanmaz")
    with open(os.path.join(KOK, "dukkan_model.py"), encoding="utf-8") as f:   # içe aktarmadan (dukkan_oku yüklenmesin)
        kaynak = f.read()
    bak('ETIKET_KAYNAK = "claude_offline"' in kaynak and "LEGACY_CLAUDE = True" in kaynak,
        "dukkan_model etiket kaynağı claude_offline / legacy_claude")
    print("== sayı tahmini")
    bak(om.sayi_tahmini({"a": 0.9, "b": 0.8, "c": 0.5}, [("a", "b", 0.6), ("b", "c", 0.9)]) == round(2.2 - 0.9 * 0.5, 1),
        "E = Σp − açgözlü eşleşen çift")
    print("== kapı: bütünlük engeller")
    r = [{"kayit_id": f"o{i}", "ad": f"d{i}", "lat": 40.0, "lon": 29.0, "varlik_guven": "yuksek", "varlik_puan": 0.9,
          "ad_guven": "orta", "tur_guven": "dusuk"} for i in range(4)]
    icinde = lambda lon, lat: lon < 30  # noqa: E731
    teyit = [{}] * 4
    bak(om.butunluk(teyit, r[:3], r[3:], [], icinde) == [], "tam + dışı = teyit -> engel yok")
    bak(any("korunum" in e for e in om.butunluk(teyit, r[:2], r[3:], [], icinde)), "kayıt kaybı -> engel (korunum)")
    kotu = [dict(r[0], varlik_guven="kabul")] + r[1:3]
    bak(any("bandı" in e for e in om.butunluk(teyit, kotu, r[3:], [], icinde)), "geçersiz bant -> engel")
    sifir = [dict(r[0], varlik_puan=0.0)] + r[1:3]
    bak(om.butunluk(teyit, sifir, r[3:], [], icinde) == [], "puan 0.0 geçerlidir")
    dis = [dict(r[0], lon=31.0)] + r[1:3]
    bak(any("ilçe dışı" in e for e in om.butunluk(teyit, dis, r[3:], [], icinde)), "ilçe dışı nokta -> engel")
    print("== kapı: sayı (yanlış alarm yok, gerçek alarm kalır)")
    once = {"tam": 1000, "disi": 10, "kova": 100, "yuksek": 400, "girdi_imza": "A", "zaman": "t0"}
    dus = dict(once, tam=900)
    e, u, _ = om.sayi_karsilastir(dict(dus, girdi_imza="A"), once)
    bak(e and not u, "aynı girdi + büyük düşüş -> ENGEL (gerileme)")
    e, u, _ = om.sayi_karsilastir(dict(dus, girdi_imza="B"), once)
    bak(not e and u, "girdi değişti + büyük düşüş -> yalnız UYARI")
    e, _, b = om.sayi_karsilastir(dict(dus, girdi_imza="A"), once, gec="bilinçli kural değişikliği")
    bak(not e and any("ELLE GEÇİLDİ" in x for x in b), "--kapi-gec aynı girdideki engeli geçer")
    e, u, _ = om.sayi_karsilastir(dict(once, tam=1005), once)
    bak(not e and not u, "eşik altı değişim -> engel/uyarı yok")
    e, u, _ = om.sayi_karsilastir(dict(once, yuksek=100), once)
    bak(not e and not u, "yüksek bant sayısı (model/puan) engellemez")
    e, u, b = om.sayi_karsilastir(once, None)
    bak(not e and not u, "ilk çalıştırma -> taban")


def _sha_klasor(k):
    out = {}
    for kok, _, adlar in os.walk(k):
        for a in adlar:
            y = os.path.join(kok, a)
            with open(y, "rb") as f:
                out[os.path.relpath(y, k)] = hashlib.sha256(f.read()).hexdigest()
    return out


def _calistir(betik, klasor, onb, ek_env=None, arg=()):
    env = {**os.environ, "ENVANTER_KLASOR": klasor, "ENVANTER_ONBELLEK": onb, "PYTHONIOENCODING": "utf-8",
           "PGHOST": "127.0.0.1", "PGPORT": "1", "PGCONNECT_TIMEOUT": "1"}
    for k in ("ENVANTER_IL", "ENVANTER_ILCE", "ENVANTER_MAHALLE", "OTOMATIK_MOD", "OTOMATIK_SUZME", "OTOMATIK_HEDEF",
              "OTOMATIK_MOD_MODEL"):
        env.pop(k, None)
    env.update(ek_env or {})
    r = subprocess.run([sys.executable, os.path.join(KOK, betik), *arg], cwd=KOK, env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=600)
    return r.returncode, r.stdout + r.stderr


def claude_kaynak_say(teyit, ozet):
    """Kayıt kararlarında Claude kaynağı: gözle teyit (claude_karar), Claude etiketli ad puanı (dukkan_ad_puan ->
    model_puan), puan kaynağı claude_offline. -> {kaynak: sayı}"""
    p = [f["properties"] for f in teyit]
    return {"claude_gozle": sum(x.get("teyit") == "claude_gozle" for x in p),
            "claude_offline_ad_puan": sum(x.get("model_puan") is not None for x in p),
            "puan_kaynak_claude_offline": sum(v for k, v in (ozet.get("puan_kaynak") or {}).items()
                                              if "claude" in str(k))}


def _oku(y):
    with open(y, encoding="utf-8") as f:
        return json.load(f)


def uctan_uca():
    import uctan_uca_test as uu
    with tempfile.TemporaryDirectory(prefix="otomatik_mod_") as tmp:
        kl, onb = os.path.join(tmp, "mini"), os.path.join(tmp, "onbellek")
        shutil.copytree(uu.MINI, kl)
        shutil.copytree(uu.ONB, onb)
        hedef = kl + om.EK
        print("== mod KAPALI: Claude'lu hat sıfır fark")
        for adim in uu.ADIMLAR:
            kod, cikti = _calistir(adim[0], kl, onb, arg=adim[1:])
            if kod != 0:
                print(cikti[-1500:])
        bak(json.loads(json.dumps(uu.ozet(kl))) == _oku(uu.BEKLENEN), "kapalıyken çıktı beklenen.json ile aynı")
        bak(not os.path.exists(hedef), "kapalıyken otomatik klasör oluşmadı")
        once = _sha_klasor(kl)
        print("== mod AÇIK (envanter_cikti --otomatik, model YOK -> basit puan)")
        kod, cikti = _calistir("envanter_cikti.py", kl, onb, {"OTOMATIK_MOD_MODEL": os.path.join(tmp, "yok.json")},
                               arg=["--otomatik"])
        bak(kod == 0 and "Traceback" not in cikti, f"çıkış 0, Traceback yok (kod {kod})")
        if kod != 0 or "Traceback" in cikti:
            print(cikti[-2500:])
            return
        bak(_sha_klasor(kl) == once, "kaynak klasör bayt bayt aynı (sha256)")
        bak(not any(om.kopyalanir(a) is False and (a in om.CLAUDE_DOSYA or a.startswith(om.CLAUDE_ONEK))
                    for a in os.listdir(hedef)), "hedefte Claude dosyası yok")
        ok = _oku(os.path.join(hedef, "dukkan_okuma.json"))
        bak(not any(x.get("claude_ek") for v in ok.values() for x in v.get("dukkanlar", [])), "claude_ek okumaları çıkarıldı")
        oz = _oku(os.path.join(hedef, "otomatik_ozet.json"))["simdi"]
        teyit = _oku(os.path.join(hedef, "dukkanlar_teyit.geojson"))["features"]
        bak(oz["tam"] + oz["disi"] == len(teyit) == oz["tekil"], f"korunum: tam {oz['tam']} + dışı {oz['disi']} = "
            f"teyit {len(teyit)} = tekil {oz['tekil']}")
        bak(oz["puan_kaynak"] == {"basit_puan": oz["tam"]}, "model yokken basit puan kullanıldı (kapanmadı)")
        print("== K7: görüntü/model türü otomatik çıktıda claude_aday_kumesi; Claude'lu hatta etiket aynı")
        import envanter_cikti as ec
        oto_k = [f["properties"].get("tur_kaynak") for f in _oku(os.path.join(hedef, "nesneler_zengin.geojson"))["features"]
                 if f["properties"].get("sinif") == "tabela"]
        cl_s = _tur_kaynak_say(kl)          # Claude'lu hat (--kuru dosya yazmaz): envanter_cikti.kayitlar() etiketleri
        print(f"  otomatik: claude_aday {oto_k.count(om.KAYNAK_CLAUDE_ADAY)}, görüntü {oto_k.count(ec.KAYNAK_GORUNTU)}"
              f" · Claude'lu kayitlar(): {cl_s and cl_s['once']}")
        bak(ec.KAYNAK_GORUNTU not in oto_k, "otomatik çıktıda 'görüntü tahmini' etiketi kalmadı")
        bak(cl_s is not None and om.KAYNAK_CLAUDE_ADAY not in cl_s["once"],
            "Claude'lu hat kayitlar() çıktısında claude_aday_kumesi yok (etiket değişmedi)")
        bak(oto_k.count(om.KAYNAK_CLAUDE_ADAY) > 0, "fikstürde etiket gerçekten uygulandı (>0 kayıt; ölçü duyarlı)")
        print("== Claude sızıntısı (A4-1): otomatik çıktıda Claude kaynaklı karar 0")
        bak(not os.path.exists(os.path.join(hedef, "dukkan_ad_puan.json")), "hedefte dukkan_ad_puan.json yok")
        oto_say = claude_kaynak_say(teyit, oz)
        cl_say = claude_kaynak_say(_oku(os.path.join(kl, "dukkanlar_teyit.geojson"))["features"], {})
        print(f"  kaynak dağılımı otomatik {oto_say} · Claude'lu (negatif kontrol) {cl_say}")
        bak(sum(oto_say.values()) == 0, f"otomatik modda Claude kaynaklı karar 0 ({oto_say})")
        bak(cl_say["claude_offline_ad_puan"] > 0, "negatif kontrol: Claude'lu hatta ad puanı var (ölçü duyarlı)")
        kod, cikti = _calistir("dukkan_model.py", hedef, onb, arg=["puanla"])
        bak(kod != 0 and "claude_offline" in cikti and not os.path.exists(os.path.join(hedef, "dukkan_ad_puan.json")),
            "dukkan_model puanla otomatik klasörü reddeder")
        with open(os.path.join(hedef, "dukkan_ad_puan.json"), "w", encoding="utf-8") as f:   # eski çalıştırma kalıntısı
            json.dump({"puan": {}}, f)
        for a in (f"{os.path.basename(hedef)}_envanter.xlsx", f"{os.path.basename(hedef)}_envanter.gpkg",
                  "nesneler_zengin.geojson", "otomatik_kayit.json", "calisma_gecmisi.json"):
            bak(os.path.exists(os.path.join(hedef, a)), f"çıktı var: {a}")
        import openpyxl
        wb = openpyxl.load_workbook(os.path.join(hedef, f"{os.path.basename(hedef)}_envanter.xlsx"), read_only=True)
        bak({"Dükkânlar (tam)", "Yüksek güven", "Dükkân dışı", "Kovalar", "Sayı özeti", "Denetim"} <= set(wb.sheetnames)
            and "doğruluğu ölçmez" in str(next(wb["Sayı özeti"].iter_rows(values_only=True))[0]),
            "Excel sayfaları + 'doğruluğu ölçmez' uyarısı")
        wb.close()
        print("== mod AÇIK, her kaydı RET'e iten model + OTOMATIK_SUZME=1: yine silme yok")
        sahte = {"surum": 1, "legacy_claude": False, "dukkan_mi": {"secim": ["tam"], "tam": {"ozellik": [], "ort": [], "olcek": [],
                                                                      "katsayi": [], "sabit": -30.0,
                                                                      "esik": {"ret": 0.05, "kabul": 0.99}}},
                 "birlestir": {"ozellik": [], "ort": [], "olcek": [], "katsayi": [], "sabit": 30.0, "esik": 0.99}}
        my = os.path.join(tmp, "sahte_model.json")
        with open(my, "w", encoding="utf-8") as f:
            json.dump(sahte, f)
        kod, cikti = _calistir("otomatik_mod.py", kl, onb, {"OTOMATIK_MOD_MODEL": my, "OTOMATIK_SUZME": "1"})
        bak(kod == 0, f"çıkış 0 (kod {kod}; model değişti = girdi imzası değişti, sayı kapısı engellemez)")
        if kod != 0:
            print(cikti[-2500:])
        oz2 = _oku(os.path.join(hedef, "otomatik_ozet.json"))["simdi"]
        bak(oz2["tam"] == oz["tam"] and oz2["disi"] == oz["disi"], "p≈0 modelde de kayıt sayısı aynı (silme yok)")
        bak(oz2["bant"]["varlik_guven"] == {"dusuk": oz2["tam"]}, "hepsi düşük bantta işaretli")
        bak(oz2["olasi_mukerrer_cift"] > 0 and oz2["tam"] == oz["tam"], "olası mükerrer işaretlendi, birleştirilmedi")
        bak(os.path.isdir(os.path.join(hedef, "_onceki")), "önceki çıktılar _onceki/ altına taşındı (silinmedi)")
        bak(_sha_klasor(kl) == once, "kaynak klasör hâlâ aynı")
        bak(not os.path.exists(os.path.join(hedef, "dukkan_ad_puan.json")), "hedefteki eski ad puanı kalıntısı silindi")
        print("== aynı girdiyle tekrar: kapı açık, sayı aynı")
        kod, cikti = _calistir("otomatik_mod.py", kl, onb, {"OTOMATIK_MOD_MODEL": my}, arg=["--kuru"])
        bak(kod == 0 and "girdi imzası AYNI" in cikti, "aynı imza tanındı, engel yok")
        print("== LEGACY-KARAR: legacy_claude işaretli model açıkça verilse de REDDEDİLİR -> basit puan")
        ml = os.path.join(tmp, "legacy_model.json")
        with open(ml, "w", encoding="utf-8") as f:
            json.dump({**sahte, "legacy_claude": True, "etiket_kaynak": "claude_offline"}, f)
        kod, cikti = _calistir("otomatik_mod.py", kl, onb, {"OTOMATIK_MOD_MODEL": ml})
        bak(kod == 0 and "REDDEDİLDİ" in cikti, f"legacy model reddedildi, çıkış 0 (kod {kod})")
        oz3 = _oku(os.path.join(hedef, "otomatik_ozet.json"))["simdi"]
        bak(oz3["puan_kaynak"] == {"basit_puan": oz3["tam"]} and oz3["tam"] == oz["tam"],
            f"legacy model verilince puan kaynağı tamamen basit_puan ({oz3['puan_kaynak']})")
        bak(oz3["tahmin_E"] is None and oz3["olasi_mukerrer_cift"] == 0, "legacy reddinde model tahmini/çift yok")


def legacy_karar():
    """LEGACY-KARAR (2026-12-01): varsayılan model YOK; gerçek model.json duruyor ve verilse de reddedilir."""
    print("== LEGACY-KARAR birim")
    import otomatik_suzme as oto
    eski = os.environ.pop("OTOMATIK_MOD_MODEL", None)
    try:
        bak(om.model_yol() is None and om.model_al() is None and not om.LEGACY_RED,
            "ortam değişkeni yokken model yolu None, model yüklenmez")
        if os.path.exists(oto.MODEL_YOL):
            sha0 = hashlib.sha256(open(oto.MODEL_YOL, "rb").read()).hexdigest()
            os.environ["OTOMATIK_MOD_MODEL"] = oto.MODEL_YOL
            bak(om.model_al() is None and om.LEGACY_RED.get("legacy_claude") is True,
                "gerçek _modeller/otomatik_suzme/model.json verilince reddedildi (legacy_claude)")
            bak(hashlib.sha256(open(oto.MODEL_YOL, "rb").read()).hexdigest() == sha0, "model.json duruyor, baytları aynı")
        else:
            bak(False, "model.json duruyor (silinmedi)")
    finally:
        os.environ.pop("OTOMATIK_MOD_MODEL", None)
        if eski is not None:
            os.environ["OTOMATIK_MOD_MODEL"] = eski
    oz = os.path.join(CANLI_OTO, "otomatik_ozet.json")
    if os.path.exists(oz):
        pk = _oku(oz)["simdi"].get("puan_kaynak") or {}
        print(f"  canlı otomatik puan_kaynak {pk}")
        bak(sum(v for k, v in pk.items() if k != "basit_puan") == 0 and "legacy_claude" not in json.dumps(pk),
            "canlı otomatik çıktıda varlık bandı kaynağı legacy_claude/model sayısı 0")
        bak(pk.get("basit_puan", 0) > 0, f"canlı otomatik çıktıda basit puan yolu > 0 ({pk.get('basit_puan', 0)})")


CANLI_OTO = os.path.join(KOK, "_canli", "yildirim_v2_otomatik")
CANLI_BEKLENEN = 76     # K7: Yıldırım otomatik çıktısında dukkan_tur*.json yolundan tür alan kayıt (2026-12-01 sayımı)


def _tur_kaynak_say(klasor):
    """Ayrı süreçte (ENVANTER_KLASOR=klasor) envanter_cikti.kayitlar() -> {'once': etiket sayısı, 'sonra': otomatik
    etiketle sayı}. Hata -> None (çıktı yazdırılır)."""
    kod = ("import collections, json, otomatik_mod as om, envanter_cikti as ec\n"
           "dk, _, _ = ec.kayitlar()\n"
           "print('K7SAY ' + json.dumps({'once': collections.Counter(r['tur_kaynak'] for r in dk),"
           " 'sonra': collections.Counter(om.tur_kaynak_otomatik(r['tur_kaynak']) for r in dk)}, ensure_ascii=False))\n")
    env = {**os.environ, "ENVANTER_KLASOR": klasor, "PYTHONIOENCODING": "utf-8"}
    for k in ("ENVANTER_IL", "ENVANTER_ILCE", "ENVANTER_MAHALLE", "OTOMATIK_MOD", "OTOMATIK_SUZME"):
        env.pop(k, None)
    r = subprocess.run([sys.executable, "-c", kod], cwd=KOK, env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=300)
    satir = [s for s in r.stdout.splitlines() if s.startswith("K7SAY ")]
    if r.returncode != 0 or not satir:
        print(f"  sayım çalışmadı (kod {r.returncode}): {r.stderr[-800:]}")
        return None
    return json.loads(satir[-1][6:])


def canli_k7():
    """Yıldırım otomatik klasörü (salt okuma): envanter_cikti.kayitlar() + otomatik etiket -> 76 kayıt claude_aday."""
    print("== K7 canlı (yildirim_v2_otomatik, salt okuma)")
    if not os.path.isdir(CANLI_OTO):
        print("  ATLANDI: klasör yok")
        return
    once = _sha_klasor(CANLI_OTO)
    s = _tur_kaynak_say(CANLI_OTO)
    if s is None:
        bak(False, "canlı sayım çalıştı")
        return
    import envanter_cikti as ec
    print(f"  önce {s['once']}\n  sonra {s['sonra']}")
    bak(s["once"].get(ec.KAYNAK_GORUNTU, 0) == CANLI_BEKLENEN, f"önce görüntü tahmini {CANLI_BEKLENEN} kayıt")
    bak(s["sonra"].get(om.KAYNAK_CLAUDE_ADAY, 0) == CANLI_BEKLENEN and ec.KAYNAK_GORUNTU not in s["sonra"],
        f"sonra {CANLI_BEKLENEN} kayıt claude_aday_kumesi, görüntü tahmini 0")
    bak({k: v for k, v in s["once"].items() if k != ec.KAYNAK_GORUNTU}
        == {k: v for k, v in s["sonra"].items() if k != om.KAYNAK_CLAUDE_ADAY}, "diğer etiketlerin sayısı aynı")
    bak(_sha_klasor(CANLI_OTO) == once, "otomatik klasör bayt bayt aynı (salt okuma)")


CANLI_CLAUDE = os.path.join(KOK, "_canli", "yildirim_v2")


def _gpkg_tur_kaynak(yol, tablo):
    import sqlite3
    from collections import Counter
    con = sqlite3.connect(f"file:{yol}?mode=ro", uri=True)
    try:
        return Counter(dict(con.execute(f'SELECT tur_kaynak, count(*) FROM "{tablo}" GROUP BY 1').fetchall()))
    finally:
        con.close()


def canli_cikti_k7():
    """2026-12-01 (kapanış D): yeniden üretilmiş otomatik ÇIKTI DOSYALARINDA claude_aday_kumesi sayısı (salt okuma);
    Claude'lu canlı hat (yildirim_v2) etkilenmedi: etiket orada yok, görüntü etiketi duruyor, klasör bayt bayt aynı."""
    from collections import Counter
    print("== K7 canlı çıktı dosyaları (salt okuma)")
    gj = os.path.join(CANLI_OTO, "nesneler_zengin.geojson")
    gp = os.path.join(CANLI_OTO, "yildirim_v2_otomatik_envanter.gpkg")
    if not (os.path.exists(gj) and os.path.exists(gp)):
        print("  ATLANDI: otomatik çıktı yok")
        return
    import envanter_cikti as ec
    def _ust(k):                      # canlı klasörün yalnız üst düzey dosyaları (çıktılar burada; 14 bin kırpıntı değil)
        out = {}
        for a in sorted(os.listdir(k)):
            y = os.path.join(k, a)
            if os.path.isfile(y):
                with open(y, "rb") as f:
                    out[a] = hashlib.sha256(f.read()).hexdigest()
        return out
    once_oto, once_cl = _sha_klasor(CANLI_OTO), _ust(CANLI_CLAUDE)
    with open(gj, encoding="utf-8") as f:
        pr = [x["properties"] for x in json.load(f)["features"]]
    c = Counter(p.get("tur_kaynak") for p in pr)
    print(f"  geojson tur_kaynak {dict(c)}")
    bak(c.get(om.KAYNAK_CLAUDE_ADAY, 0) == CANLI_BEKLENEN, f"nesneler_zengin.geojson: {CANLI_BEKLENEN} kayıt "
        f"claude_aday_kumesi (ölçülen {c.get(om.KAYNAK_CLAUDE_ADAY, 0)})")
    bak(ec.KAYNAK_GORUNTU not in c and ec.KAYNAK_GOZ not in c, "otomatik çıktıda görüntü/göz (Claude) etiketi 0")
    bak(all(p.get("tur_guven") == "orta" for p in pr if p.get("tur_kaynak") == om.KAYNAK_CLAUDE_ADAY),
        "claude_aday_kumesi kayıtlarının tür güveni 'orta'")
    g = _gpkg_tur_kaynak(gp, "dukkanlar")
    bak(g.get(om.KAYNAK_CLAUDE_ADAY, 0) == CANLI_BEKLENEN and ec.KAYNAK_GORUNTU not in g,
        f"gpkg dukkanlar: {CANLI_BEKLENEN} claude_aday_kumesi, görüntü 0 ({dict(g)})")
    cg = os.path.join(CANLI_CLAUDE, "nesneler_zengin.geojson")
    if os.path.exists(cg):
        with open(cg, encoding="utf-8") as f:
            cc = Counter(x["properties"].get("tur_kaynak") for x in json.load(f)["features"])
        bak(om.KAYNAK_CLAUDE_ADAY not in cc and cc.get(ec.KAYNAK_GORUNTU, 0) > 0,
            f"canlı Claude'lu hat etiketi değişmedi (claude_aday 0, görüntü {cc.get(ec.KAYNAK_GORUNTU, 0)})")
    bak(_sha_klasor(CANLI_OTO) == once_oto and _ust(CANLI_CLAUDE) == once_cl,
        "otomatik ve canlı klasörler bayt bayt aynı (salt okuma)")


def main():
    birim()
    canli_k7()
    canli_cikti_k7()
    legacy_karar()
    uctan_uca()
    print(f"\n{'HEPSİ GEÇTİ' if not HATA else f'{len(HATA)} KALDI: ' + '; '.join(HATA)}")
    return 1 if HATA else 0


if __name__ == "__main__":
    sys.exit(main())
