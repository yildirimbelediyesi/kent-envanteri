# -*- coding: utf-8 -*-
r"""OTOMATİK MOD (2026-12-01, Opus mimari kararı; kullanıcı: "yeni veride Claude göz kararı ve insan denetimi yok").

Hat Claude'suz ve insansız uçtan uca çalışır; HİÇBİR adımda Claude/insan onayı beklemez. Varsayılan KAPALI:
    OTOMATIK_MOD=1 python envanter_cikti.py      ya da     python envanter_cikti.py --otomatik
    python otomatik_mod.py [--kuru] [--kapi-gec="neden"] [--ilce=.. --il=..]   (doğrudan)

KARAR (C, A üzerine): otomatik modda kayıt SİLİNMEZ, birleştirilmez. Tam liste + türetilmiş "Yüksek güven" süzgeci
+ ayrı "Dükkân dışı" katmanı (kuralın dükkân değil dediği tabelalar atılmaz, ayrı katmana gider). Her kayıtta üç güven:
  varlik_guven  : gerçek dükkân mı? basit_puan (açıklanabilir sinyal toplamı; >=0.7 yüksek, <=0.3 düşük). LEGACY-KARAR
                  (2026-12-01): legacy_claude otomatik_suzme modeli (Claude kararlarından damıtılmış) artık kullanılmaz;
                  dosya durur. Yalnız OTOMATIK_MOD_MODEL ile verilen, legacy_claude İŞARETSİZ model p>=0.5 / ret eşiği.
  ad_guven      : ikinci bağımsız okuyucu farklı okudu -> düşük; aynı + bayraksız -> yüksek; aynı + bayrak (kesik,
                  okuma farkı, ayırt edici kelime yok) -> orta; ikinci okuma yoksa orta/düşük.
  tur_guven     : kural -> yüksek; görüntü (30B iki istem uyuştu) -> orta; belirsiz -> düşük.
"Olası mükerrer": birleştirme modeli p>=0.5 olan çift (birleştirilmez; eş kayıt + p yazılır).
UYARI: BU MOD DOĞRULUĞU ÖLÇMEZ, GÜVENİ GÖSTERİR. Bantlar Yıldırım'da Claude listesine göre kalibre; yeni veride
(ek veri kaynağı, başka ilçe) dağılım kayarsa hatalar SESSİZ kalır. Sayı = üst sınır (sahte + mükerrer içerir).

GÜVENLİK: kaynak çalışma klasörüne (ör. _canli\yildirim_v2) YAZILMAZ. Claude'suz girdiler <kaynak>_otomatik\ klasörüne
kopyalanır (Claude dosyaları kopyalanmaz, dukkan_okuma.json'daki claude_ek okumaları çıkarılır), hat orada çalışır.
Kırpıntı görüntüleri kopyalanmaz: yalnız görüntü dosyası okumaları kaynaktan okunur (salt okuma). Ollama/sunucuya
istek atılmaz (yalnız diskteki okumalar). PostGIS'e yazılmaz. karar_deposu'na dokunulmaz (karar yazılmaz).
KAPI (otomatik): yalnız BÜTÜNLÜK engeller (korunum: tam + dışı = teyit kaydı; geçerli bant; tekil kimlik; ilçe dışı
nokta yok; AYNI girdi imzasıyla sayı eşikten fazla değiştiyse = kod gerilemesi). Girdi değiştiyse sayı değişimi,
envanter_kontrol FAIL/WARN ve Claude'lu regresyon seti yalnız UYARI'dır (rapora + Denetim sayfasına yazılır).
"""
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections import Counter

KOK = os.path.dirname(os.path.abspath(__file__))
if KOK not in sys.path:
    sys.path.insert(0, KOK)

SURUM = 1
EK = "_otomatik"
# Claude/insan kararı taşıyan dosyalar: otomatik moda HİÇ girmez (ön ek kuralı yeni dosyaları da yakalar)
CLAUDE_DOSYA = {"claude_karar.json", "claude_tur.json", "kova_karar.json", "kanit_kirp.json", "karar_gunluk.jsonl",
                "karar_ozet.json",
                # 2026-12-02: Haiku (harici API, Anthropic Claude) sinyalleri: otomatik moda HİÇ kopyalanmaz
                "dukkan_tur_haiku.json", "kova_haiku.json", "haiku_sayac.json", "haiku_tur.json"}
CLAUDE_ONEK = ("claude_", "karar_", "kova_karar", "haiku_")
# Adı Claude'u anmayan ama Claude kararından TÜRETİLMİŞ (Claude etiketiyle eğitilmiş modelin çıktısı) dosyalar:
# otomatik moda girmez (2026-12-01, Aşama A bulgusu A4-1). dukkan_ad_puan.json = dukkan_model.py puanla çıktısı;
# model claude_karar.json etiketleriyle eğitilir (etiket kaynağı "claude_offline", legacy_claude). Otomatik modda
# dukkan_teyit bu dosyayı bulamaz -> model_puan None (modelsiz yol; ad puanıyla "şüpheli" işaretlemesi yapılmaz).
CLAUDE_SIZAN_DOSYALAR = {"dukkan_ad_puan.json"}
# CLAUDE BAĞIMLILIĞI (K2, 2026-12-01; yalnız işaret, davranış DEĞİŞMEDİ, karar kullanıcıda): dukkan_tur.json ve
# dukkan_tur_cephe.json KOPYALANIR ve envanter_cikti tür yolunda kullanılır. Yanıtlar Qwen 30B'dir, ama aday kümesi
# Claude'lu dukkanlar_teyit'ten (claude_karar/claude_tur süzgeci) kurulmuştur -> kapsam Claude seçimine bağlı.
# K7 (2026-12-01, kullanıcı kararı): kopya sürer, ama otomatik çıktıda bu yoldan gelen türün kaynağı
# "görüntü tahmini" değil KAYNAK_CLAUDE_ADAY yazılır (Yıldırım'da 76 kayıt). Tür güveni bandı DEĞİŞMEDİ (orta).
# Claude'lu hat (envanter_cikti) etiketi aynı kalır. Tam kesme (aday kümesini kuraldan/insan altın setinden kurmak)
# AYRI iştir.
# okuma_v2.json da kopyalanır ama otomatik modda okuyan aşama yok (tek tüketici dukkan_model._v2_ozellik). README.
# kaynağın ürettiği çıktılar / ara ürünler / yedekler: kopyalanmaz (otomatik hat kendisi üretir)
CIKTI_DOSYA = {"nesneler_zengin.geojson", "kapi_rapor.json", "denetim.json", "calisma_gecmisi.json",
               "atm_noktalari.json", "dukkan_supheli.json", "kapsama.json", "dukkanlar.geojson",
               "dukkanlar_teyit.geojson", "kovalar.geojson", "oto_suzme.json", "SAM3_KALDIGI_YER.json"}
UZANTI = (".json", ".geojson", ".npz")
ALT_KLASOR = ("diziler",)                    # teyit için (Mapillary foto kimlikleri)
GORUNTU = (".jpg", ".jpeg", ".png", ".webp")
BANT = ("yuksek", "orta", "dusuk")
BANT_AD = {"yuksek": "Yüksek", "orta": "Orta", "dusuk": "Düşük"}
MUKERRER_P = 0.5
BASIT_YUKSEK, BASIT_DUSUK = 0.7, 0.3
UYARI = ("Bu mod doğruluğu ölçmez, güveni gösterir. Claude ve insan kontrolü yok; sayı üst sınırdır (sahte ve "
         "mükerrer kayıt içerir). Güven bantları Yıldırım'da Claude kararlarına göre kalibre edildi; yeni veride "
         "(ek veri kaynağı, başka ilçe) hatalar sessiz kalabilir.")
CIKTILAR = ("_envanter.xlsx", "_envanter.gpkg")
SABIT_CIKTI = ("nesneler_zengin.geojson", "otomatik_ozet.json", "otomatik_kayit.json")
ONCEKI_TUT = 10


def acik(argv=None, env=None):
    """Otomatik mod açık mı? Yalnız açık istekle (varsayılan KAPALI)."""
    argv = sys.argv if argv is None else argv
    env = os.environ if env is None else env
    return env.get("OTOMATIK_MOD", "").strip().lower() in ("1", "evet", "true", "acik") or "--otomatik" in argv


def alt_surec(argv=None):
    """envanter_cikti.py içinden: otomatik modu AYRI süreçte çalıştır (dukkan_oku orada hedef klasörle yüklenir)."""
    argv = [a for a in (sys.argv[1:] if argv is None else argv) if a != "--otomatik"]
    return subprocess.call([sys.executable, os.path.abspath(__file__), *argv])


# ---------------------------------------------------------------- güven bantları (saf fonksiyonlar; test edilir)
def varlik_bant(p, ret_esik=None):
    """Model puanı (ret_esik verilir) ya da basit puan (ret_esik None) -> bant."""
    if ret_esik is not None:
        return "yuksek" if p >= 0.5 else "dusuk" if p <= ret_esik else "orta"
    return "yuksek" if p >= BASIT_YUKSEK else "dusuk" if p <= BASIT_DUSUK else "orta"


def basit_puan(oz):
    """Model yoksa: açıklanabilir sinyal toplamı (0..1) ve gerekçe. oz: otomatik_suzme.kayit_ozellik çıktısı."""
    import math
    p, neden = 0.5, []

    def ek(kosul, d, ad):
        nonlocal p
        if kosul:
            p += d
            neden.append(f"{ad}{'+' if d > 0 else '-'}")
    ek(oz.get("sunucu_ayni", 0) > 0, 0.15, "ikinci_okuyucu_ayni")
    ek(oz.get("sunucu_var", 0) and (oz.get("sunucu_bos", 0) > 0 or oz.get("sunucu_elenen", 0) > 0), -0.15,
       "ikinci_okuyucu_bos_ya_da_eledi")
    ek(oz.get("n_kanit", 0) >= math.log1p(2) - 1e-9, 0.10, "coklu_kanit")
    ek(oz.get("tespit_gozlem", 0) >= math.log1p(3) - 1e-9, 0.10, "coklu_gozlem")
    ek(oz.get("tur_kesin", 0) and not oz.get("tur_dukkan_degil", 0), 0.10, "kural_turu")
    ek(oz.get("ayirt_yok", 0) > 0, -0.15, "ayirt_edici_kelime_yok")
    ek(oz.get("kesik_oran", 0) > 0, -0.10, "kesik")
    ek(oz.get("ilan", 0) or oz.get("konut", 0) or oz.get("fiyat", 0), -0.20, "ilan_konut_fiyat")
    ek(any(oz.get(k, 0) for k in ("f_okuma_farki", "f_kismi_okuma", "f_kucuk_kirpinti", "f_ayni_tabela",
                                  "f_mukerrer_aday")), -0.10, "tekil_bayragi")
    return max(0.0, min(1.0, round(p, 4))), neden


def ad_bant(oz, supheli=(), kesik=False):
    """Ad güveni. İkinci bağımsız okuyucu (sunucu modeli) farklı okuduysa -> düşük (altın set geliştirme yarısı: bu
    durumda 18 kaydın 0'ı tam doğru; kural geliştirme yarısında seçildi, test yarısında raporlandı). Okuyucu aynı +
    bayrak yok -> yüksek; okuyucu aynı + bayrak (kesik / okuma farkı / ayırt edici kelime yok) -> orta.
    İkinci okuma yoksa (ör. sunucu okuması yapılmamış yeni veri): bayrak yoksa orta, varsa düşük."""
    bayrak = bool(kesik or oz.get("kesik_oran", 0) > 0 or oz.get("ayirt_yok", 0) > 0 or
                  set(supheli or ()) & {"okuma_farki", "kismi_okuma", "ayni_tabela"})
    if oz.get("sunucu_var", 0):
        if oz.get("sunucu_ayni", 0) <= 0:
            return "dusuk"
        return "orta" if bayrak else "yuksek"
    return "dusuk" if bayrak else "orta"


KAYNAK_CLAUDE_ADAY = "claude_aday_kumesi"   # K7: aday kümesi Claude seçimine bağlı görüntü/model türü


def tur_bant(tur_kaynak):
    import envanter_cikti as ec
    return {ec.KAYNAK_KURAL: "yuksek", ec.KAYNAK_GORUNTU: "orta", KAYNAK_CLAUDE_ADAY: "orta"}.get(tur_kaynak, "dusuk")


def tur_kaynak_otomatik(tur_kaynak):
    """K7: otomatik çıktıda tür kaynağı etiketi. Görüntü/model tahmini (dukkan_tur*.json; aday kümesi Claude'lu
    teyitten kuruldu) -> KAYNAK_CLAUDE_ADAY; diğerleri aynen."""
    import envanter_cikti as ec
    return KAYNAK_CLAUDE_ADAY if tur_kaynak == ec.KAYNAK_GORUNTU else tur_kaynak


KOVA_BANT_ENV = "OTOMATIK_KOVA_BANT"     # varsayılan "uclu" (2026-12-02, kullanıcı kararı); "ikili" -> eski iki bant


def kova_uclu(env=None):
    env = os.environ if env is None else env
    return env.get(KOVA_BANT_ENV, "uclu").strip().lower() == "uclu"


KOVA_HAIKU_ENV = "OTOMATIK_KOVA_HAIKU"   # varsayılan "1" (2026-12-02, kullanıcı kararı; yalnız üçlü bantta); "0" -> kapalı
KOVA_HAIKU_DOSYA = "haiku_kova_bant_20261202.json"   # kaynak klasörden SALT OKUNUR (ön ek 'haiku_': otomatik moda kopyalanmaz)
KOVA_HAIKU_GUVEN = 0.6


def kova_haiku_acik(env=None):
    env = os.environ if env is None else env
    return kova_uclu(env) and env.get(KOVA_HAIKU_ENV, "1").strip() == "1"


def haiku_pozitif(h):
    """Haiku kova teyidi olumlu mu: durum=tamam, sonuç 'cop_kovasi', güven >= 0.6. Başka nesne/göremiyorum/hata/yok -> False."""
    return bool(h) and h.get("durum") == "tamam" and h.get("sonuc") == "cop_kovasi"         and (h.get("guven") or 0) >= KOVA_HAIKU_GUVEN


def kova_bant(teyit, mapillary_eslesti, uclu=False, haiku=None):
    """Kova güveni. İkili (varsayılan): Qwen 'kova' -> yüksek, göremiyorum/sorulmadı -> düşük.
    Üçlü (OTOMATIK_KOVA_BANT=uclu; ölçüm _egitim/kova_otomatik_olcum_20261201.md): ikinci, bağımsız dedektör =
    Mapillary'nin kendi kova tespiti 8 m içinde eşleşti mi (nesneler.geojson 'envanter', canli_ilce; Claude'suz).
    Qwen kova + eşleşti -> yüksek; ikisi de yok -> düşük; biri -> orta. Silme/birleştirme yok, yalnız işaret.
    haiku (yalnız üçlü + OTOMATIK_KOVA_HAIKU≠0; varsayılan AÇIK, 2026-12-02 kullanıcı kararı): Qwen kova + Mapillary eşleşmedi (orta) ve Haiku
    olumlu -> yüksek. Haiku olumsuz/belirsiz/yok -> bant DEĞİŞMEZ (asla düşürmez); şüpheli/sorulmadı'ya bakılmaz."""
    qk = teyit not in ("supheli", "sorulmadi")
    if not uclu:
        return "yuksek" if qk else "dusuk"
    if qk and not mapillary_eslesti and haiku_pozitif(haiku):
        return "yuksek"
    return "yuksek" if qk and mapillary_eslesti else "dusuk" if not qk and not mapillary_eslesti else "orta"


def kova_haiku_yukle(kaynak):
    """-> ({kırpıntı: {durum, sonuc, guven, ...}}, sha) ; dosya yoksa ({}, None). Kaynağa yazmaz."""
    y = os.path.join(kaynak, KOVA_HAIKU_DOSYA)
    if not os.path.exists(y):
        return {}, None
    with open(y, encoding="utf-8") as f:
        return json.load(f).get("kayit", {}), _sha(y)


def kova_eslesme(klasor):
    """{kovalar.geojson kaydının ilk kanıt kırpıntısı: kanıtlarından biri Mapillary tespitiyle eşleşti mi}."""
    def oku(ad):
        y = os.path.join(klasor, ad)
        if not os.path.exists(y):
            return []
        with open(y, encoding="utf-8") as f:
            return json.load(f).get("features", [])
    es = {f["properties"].get("kirp") for f in oku("nesneler.geojson")
          if f["properties"].get("sinif") == "kova" and f["properties"].get("envanter") == "eslesti"}
    return {f["properties"]["kanit"][0]: any(k in es for k in f["properties"]["kanit"])
            for f in oku("kovalar.geojson") if f["properties"].get("kanit")}


def sayi_tahmini(p_listesi, ciftler):
    """Model tahmini E = Σp − Σ(eşleşen olası mükerrer çiftte p_çift·min(p_i, p_j)); açgözlü eşleşme (her kayıt bir
    kez). p_listesi: {id: p}; ciftler: [(id_a, id_b, p_cift)]. Kalibrasyon Claude listesine göredir (doğruluk değil)."""
    e = sum(p_listesi.values())
    kul = set()
    for a, b, pc in sorted(ciftler, key=lambda t: -t[2]):
        if pc < MUKERRER_P or a in kul or b in kul or a not in p_listesi or b not in p_listesi:
            continue
        kul |= {a, b}
        e -= pc * min(p_listesi[a], p_listesi[b])
    return round(e, 1)


# ---------------------------------------------------------------- hazırlık: Claude'suz girdi kopyası
def _sha(yol):
    h = hashlib.sha256()
    with open(yol, "rb") as f:
        for parca in iter(lambda: f.read(1 << 20), b""):
            h.update(parca)
    return h.hexdigest()


def kopyalanir(ad):
    if ad in CLAUDE_DOSYA or ad.startswith(CLAUDE_ONEK) or ad in CLAUDE_SIZAN_DOSYALAR or ad in CIKTI_DOSYA:
        return False
    if any(x in ad for x in (".yedek", ".once_", ".yeni.", ".tmp")) or ad.endswith(CIKTILAR):
        return False
    return ad.endswith(UZANTI)


def hazirla(kaynak, hedef):
    """Kaynaktan Claude'suz girdileri hedefe kopyala. -> {dosya: sha} (girdi imzası için). Kaynağa yazmaz."""
    os.makedirs(hedef, exist_ok=True)
    imza = {}
    for ad in sorted(os.listdir(kaynak)):
        y = os.path.join(kaynak, ad)
        if not os.path.isfile(y) or not kopyalanir(ad):
            continue
        if ad == "dukkan_okuma.json":          # Claude'un eklediği okumalar (claude_ek) çıkarılır
            with open(y, encoding="utf-8") as f:
                ok = json.load(f)
            for v in ok.values():
                if isinstance(v, dict) and isinstance(v.get("dukkanlar"), list):
                    v["dukkanlar"] = [x for x in v["dukkanlar"] if not x.get("claude_ek")]
            with open(os.path.join(hedef, ad + ".tmp"), "w", encoding="utf-8") as f:
                json.dump(ok, f, ensure_ascii=False)
            os.replace(os.path.join(hedef, ad + ".tmp"), os.path.join(hedef, ad))
        else:
            shutil.copyfile(y, os.path.join(hedef, ad))
        imza[ad] = _sha(os.path.join(hedef, ad))
    for alt in ALT_KLASOR:
        ky, hy = os.path.join(kaynak, alt), os.path.join(hedef, alt)
        if os.path.isdir(hy):
            shutil.rmtree(hy)
        if os.path.isdir(ky):
            shutil.copytree(ky, hy)
            for kok, _, adlar in os.walk(hy):
                for a in sorted(adlar):
                    imza[os.path.relpath(os.path.join(kok, a), hedef).replace("\\", "/")] = _sha(os.path.join(kok, a))
    # önceki çalıştırmanın Claude dosyası kalmışsa (olmamalı) sil: hedef klasör otomatik moda aittir
    for ad in os.listdir(hedef):
        if ad in CLAUDE_DOSYA or ad.startswith(CLAUDE_ONEK) or ad in CLAUDE_SIZAN_DOSYALAR:
            os.remove(os.path.join(hedef, ad))
    return imza


def _durum(kaynak):
    """Kaynak klasörün üst düzey + diziler dosyalarının (boyut, mtime) özeti: çalışma sonunda değişmediği denetlenir."""
    out = {}
    for kok, alt, adlar in os.walk(kaynak):
        if kok == kaynak:
            alt[:] = [a for a in alt if a in ALT_KLASOR]
        for a in adlar:
            st = os.stat(os.path.join(kok, a))
            out[os.path.relpath(os.path.join(kok, a), kaynak)] = (st.st_size, st.st_mtime_ns)
    return out


class GoruntuKaynak:
    """Hedef klasörde olmayan GÖRÜNTÜ dosyası okumalarını kaynaktan (salt okuma) karşıla (tekil küçük kırpıntı bayrağı)."""
    def __init__(self, kaynak, hedef):
        self.k, self.h = os.path.normcase(os.path.abspath(kaynak)), os.path.normcase(os.path.abspath(hedef))

    def esle(self, yol):
        try:
            y = os.path.normcase(os.path.abspath(os.fspath(yol)))
        except TypeError:
            return yol
        if y.endswith(GORUNTU) and y.startswith(self.h + os.sep) and not self._var(y):
            return self.k + y[len(self.h):]
        return yol

    def __enter__(self):
        from PIL import Image
        self._var, self._ac = os.path.exists, Image.open
        os.path.exists = lambda p: self._var(self.esle(p))
        Image.open = lambda fp, *a, **k: self._ac(self.esle(fp) if isinstance(fp, (str, os.PathLike)) else fp, *a, **k)
        return self

    def __exit__(self, *a):
        from PIL import Image
        os.path.exists, Image.open = self._var, self._ac


# ---------------------------------------------------------------- puanlama kancası (tekil içinde; liste DEĞİŞMEZ)
PUAN, CIFT, TEKIL = {}, [], {}


def model_yol():
    """LEGACY-KARAR (2026-12-01, kullanıcı): varsayılan model YOK -> varlık bandı basit puandan. _modeller/otomatik_suzme/
    model.json (legacy_claude) SİLİNMEDİ ama otomatik modda okunmaz. Yalnız OTOMATIK_MOD_MODEL açıkça verilirse o dosya
    denenir; o da legacy_claude işaretliyse reddedilir (kanca)."""
    return os.environ.get("OTOMATIK_MOD_MODEL") or None


LEGACY_RED = {}      # reddedilen modelin meta'sı (rapora); boşsa model hiç istenmedi


def model_al():
    """-> izinli model dict ya da None. legacy_claude=True (Claude etiketinden damıtılmış) model canlı karara GİRMEZ."""
    import otomatik_suzme as os_
    LEGACY_RED.clear()
    yol = model_yol()
    model = os_.model_yukle(yol) if yol else None
    if model and model.get("legacy_claude"):
        LEGACY_RED.update({"yol": yol, **{k: model.get(k) for k in ("tarih", "etiket_kaynak", "legacy_claude")}})
        print(f"otomatik mod: legacy_claude modeli REDDEDİLDİ ({yol}); varlık bandı basit puandan")
        return None
    return model


def kanca(birlesik, kayit, karar, goz):
    """otomatik_suzme.tekil_kancasi yerine geçer: her kayda oto_id + puan; HİÇBİR kayıt çıkarılmaz/birleştirilmez."""
    import dukkan_oku as d
    import otomatik_suzme as os_
    PUAN.clear()
    CIFT.clear()
    model = model_al()
    baglam = os_.baglam_yukle(d.KLASOR)
    kd = {}
    for r in kayit:
        kd.setdefault(r["kirp"], []).append(r)
    baglam["_kirp_okuma"] = kd
    mah = {" ".join(t for t in os_._da()._norm(a) if t not in ("mahallesi", "mahellesi", "mehallesi"))
           for a, _ in d.ilce_ayar.sinir()[1]}
    mb = (model or {}).get("dukkan_mi") or {}
    dino = os_.dino_yukle() if any(isinstance(v, dict) and v.get("pca") for v in mb.values()) else None
    hucre = {}
    for i, b in enumerate(birlesik):
        b.setdefault("anahtar", " ".join(os_._da()._norm(b["ad"])))
        b["_yer"] = {r.get("yer") for r in os_.okumalar(b, kd)}
        b["oto_id"] = f"o{i + 1:05d}"
        hucre.setdefault((int(b["lat"] / 0.0006), int(b["lon"] / 0.0008)), []).append(i)
    for i, b in enumerate(birlesik):
        hx, hy = int(b["lat"] / 0.0006), int(b["lon"] / 0.0008)
        komsu = sum(1 for dx in (-1, 0, 1) for dy in (-1, 0, 1) for j in hucre.get((hx + dx, hy + dy), ())
                    if j != i and os_._m((b["lat"], b["lon"]), (birlesik[j]["lat"], birlesik[j]["lon"])) <= 30)
        oz = os_.kayit_ozellik(b, os_.okumalar(b, kd), baglam, komsu, mah)
        ad_m, alt = os_.alt_model_sec(mb, oz, os_.dino_vektor(b, dino) is not None) if mb else (None, None)
        if alt is not None:
            if alt.get("pca"):
                oz.update(os_.dino_oz(os_.dino_vektor(b, dino), alt["pca"]))
            p, katki = os_.lojistik(alt, oz)
            ret = alt["esik"]["ret"]
            neden = [f"{n}{'+' if c > 0 else '-'}" for n, c in katki[:3]]
            kaynak = f"model:{ad_m}"
        else:
            p, neden = basit_puan(oz)
            ret, kaynak = None, "basit_puan"
        PUAN[b["oto_id"]] = {"p": round(p, 4), "ret_esik": ret, "kaynak": kaynak, "neden": neden,
                             "varlik": varlik_bant(p, ret),
                             "ad": ad_bant(oz, b.get("supheli"), b.get("kesik")),
                             "sunucu_ayni": round(oz.get("sunucu_ayni", 0.0), 3), "sunucu_var": oz.get("sunucu_var", 0.0),
                             "sunucu_bos": round(oz.get("sunucu_bos", 0.0), 3), "kesik_oran": round(oz.get("kesik_oran", 0.0), 3),
                             "ayirt_yok": oz.get("ayirt_yok", 0.0), "tekil_bayrak": sorted(b.get("supheli") or []),
                             "kanit": list(b["kanit"]), "ad_okunan": b["ad"]}
    if model and model.get("birlestir"):
        da = os_._da()
        tur = [os_._kural_tur(b) for b in birlesik]
        for i, b in enumerate(birlesik):
            hx, hy = int(b["lat"] / 0.0006), int(b["lon"] / 0.0008)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for j in hucre.get((hx + dx, hy + dy), ()):
                        if j <= i:
                            continue
                        c = birlesik[j]
                        m = os_._m((b["lat"], b["lon"]), (c["lat"], c["lon"]))
                        if m > os_.KOMSU_M or len(b["anahtar"]) < 2 or len(c["anahtar"]) < 2 or \
                                da._ayri_mi(b.get("ayri", ()), c.get("ayri", ())):
                            continue
                        pc = os_.lojistik(model["birlestir"], os_.cift_ozellik(b, c, m, tur[i], tur[j]))[0]
                        if pc >= MUKERRER_P:
                            CIFT.append((b["oto_id"], c["oto_id"], round(pc, 4)))
    for b in birlesik:
        b.pop("_yer", None)
    TEKIL.update({"okuma": len(kayit), "tekil": len(birlesik),
                  "model": {k: model.get(k) for k in ("surum", "tarih", "veri_sha256", "etiket_kaynak",
                                                       "legacy_claude")} if model else None,
                  "legacy_red": dict(LEGACY_RED) or None})
    print(f"otomatik mod puanlama: {len(birlesik)} kayıt (silinen 0), olası mükerrer çift {len(CIFT)}, "
          f"{'model' if model else 'MODEL YOK -> basit puan (legacy_claude canlı karardan çıkarıldı)'}")
    return birlesik


# ---------------------------------------------------------------- birleştirme + kapı
def _okuma_metni(okuma, p):
    import dukkan_oku as d
    a = " ".join(d._norm(p["ad"]))
    return " ".join(x["metin"] for k in p["kanit"] for x in okuma.get(k, {}).get("dukkanlar", [])
                    if d._ayni(a, " ".join(d._norm(x["ad"] or x["metin"]))))


def satirlar(teyit, dukkan, atilan):
    """kayitlar() çıktısını teyit kayıtlarıyla (oto_id) eşle; dükkân dışı katmanı çıkar. -> (tam, disi, sorun)"""
    import dukkan_oku as d
    import isletme_hat as h
    import envanter_kontrol as ek
    sira = {}
    for f in teyit:
        p = f["properties"]
        lon, lat = f["geometry"]["coordinates"]
        sira.setdefault((p["kanit"][0], p["ad"], round(lat, 6), round(lon, 6)), []).append(f)
    sorun, kullanilan = [], set()
    pc = {}
    for a, b, p in CIFT:
        pc.setdefault(a, []).append((b, p))
        pc.setdefault(b, []).append((a, p))

    def zengin(r, p):
        oid = p.get("oto_id")
        s = PUAN.get(oid) or {}
        bay = sorted(p.get("supheli") or [])
        ad = r["ad"]
        if ek.TELEFON.search(ad):                     # kişisel veri: engellemek yerine maskele + bayrak
            ad = ek.TELEFON.sub("[tel]", ad)
            bay.append("ad_telefon_maskeli")
        ortak = sorted(pc.get(oid, []), key=lambda t: -t[1])
        r = dict(r, ad=ad, kayit_id=oid, varlik_puan=s.get("p"), varlik_guven=s.get("varlik"),
                 ad_guven=s.get("ad"), tur_guven=tur_bant(r.get("tur_kaynak")),
                 tur_kaynak=tur_kaynak_otomatik(r.get("tur_kaynak")),
                 puan_kaynak=s.get("kaynak"), guven_neden=", ".join(s.get("neden") or []),
                 olasi_mukerrer="; ".join(f"{b} (p={x:.2f})" for b, x in ortak[:3]), bayrak=", ".join(bay))
        r.pop("tur_gerekce", None)
        return r
    tam = []
    for r in dukkan:
        k = (r["kirp"], r["ad"], r["lat"], r["lon"])
        if not sira.get(k):
            sorun.append(f"kayitlar() satırı teyit kaydıyla eşleşmedi: {r['ad']}")
            continue
        f = sira[k].pop(0)
        kullanilan.add(id(f))
        tam.append(zengin(r, f["properties"]))
    okuma = d._oku_json(d.OKUMA_YOL)
    disi, say = [], Counter()
    for f in teyit:
        if id(f) in kullanilan:
            continue
        p = f["properties"]
        lon, lat = f["geometry"]["coordinates"]
        kk = h.tur_karar(_okuma_metni(okuma, p) or p["ad"], p["ad"])
        if kk["durum"] != "kesin" or kk["tur"] not in h.DUKKAN_DEGIL or kk["tur"] == "kamu":
            sorun.append(f"teyit kaydı ne tam listede ne dükkân dışında: {p['ad']} ({kk['durum']} {kk['tur']})")
            continue
        say[kk["tur"]] += 1
        r = {"ad": p["ad"], "tur": kk["tur"], "tur_ad": h.TURLER.get(kk["tur"], kk["tur"]), "tur_kaynak": "kural kararı",
             "mahalle": d.ilce_ayar.mahalle(lon, lat) or "", "lat": round(lat, 6), "lon": round(lon, 6),
             "teyit": p.get("teyit"), "harita_adi": ", ".join(p.get("teyit_ad") or []), "kesik_ad": bool(p.get("kesik")),
             "foto_sayisi": p.get("mapillary_foto_sayisi"), "google_maps": p.get("google_maps"),
             "mapillary": (p.get("mapillary") or [""])[0], "kirp": p["kanit"][0]}
        disi.append(zengin(r, p))
    if dict(say) != {k: v for k, v in dict(atilan).items() if v}:
        sorun.append(f"dükkân dışı sayımı kayitlar() ile tutmuyor: {dict(say)} != {dict(atilan)}")
    return tam, disi, sorun


def butunluk(teyit, tam, disi, sorun, icinde):
    """Engelleyen denetimler (bütünlük). -> engel listesi."""
    engel = list(sorun)
    if len(tam) + len(disi) != len(teyit):
        engel.append(f"korunum bozuk: tam {len(tam)} + dışı {len(disi)} != teyit {len(teyit)} (kayıt kayboldu)")
    ids = [r.get("kayit_id") for r in tam + disi]
    if None in ids or len(set(ids)) != len(ids):
        engel.append("kayıt kimliği eksik ya da tekrarlı")
    kotu = [r["ad"] for r in tam + disi if r.get("varlik_guven") not in BANT or r.get("ad_guven") not in BANT
            or r.get("tur_guven") not in BANT or r.get("varlik_puan") is None
            or not 0.0 <= float(r["varlik_puan"]) <= 1.0]
    if kotu:
        engel.append(f"geçersiz güven bandı/puanı {len(kotu)}: " + "; ".join(kotu[:5]))
    dis = [r["ad"] for r in tam + disi if not icinde(r["lon"], r["lat"])]
    if dis:
        engel.append(f"ilçe dışı nokta {len(dis)}: " + "; ".join(dis[:5]))
    return engel


def esik(n):
    import cikti_kapisi as kapi
    return kapi.esik(n)


def sayi_karsilastir(simdi, onceki, gec=None):
    """-> (engel, uyari, bilgi). Aynı girdi imzası + eşikten büyük değişim = gerileme (engel; --kapi-gec geçer).
    Girdi değiştiyse (yeni veri) değişim beklenir: düşüş yalnız uyarı (yanlış alarm yok)."""
    if not onceki:
        return [], [], ["geçmiş yok: bu çalıştırma taban olur"]
    ayni = onceki.get("girdi_imza") == simdi["girdi_imza"]
    engel, uyari, bilgi = [], [], [f"girdi imzası {'AYNI' if ayni else 'değişti'} (önceki {onceki.get('zaman')})"]
    for ad in ("tam", "disi", "kova", "yuksek"):
        o, s = onceki.get(ad, 0), simdi.get(ad, 0)
        if o == s:
            continue
        m = f"{ad}: {o} -> {s} (eşik {esik(o)})"
        if abs(s - o) > esik(o) and ayni and ad != "yuksek":
            engel.append("aynı girdiyle sayı değişti (kod/kural gerilemesi?) " + m)
        elif abs(s - o) > esik(o) and ad != "yuksek":
            (uyari if s < o else bilgi).append("girdi değişti; " + m)
        else:
            bilgi.append(m)
    if engel and gec:
        bilgi.append(f"SAYI KAPISI ELLE GEÇİLDİ: {gec}")
        engel = []
    return engel, uyari, bilgi


# ---------------------------------------------------------------- yazıcılar
def _dondur(hedef, ad):
    """Önceki çıktıları _onceki/<zaman>/ altına taşı (silinmez; son ONCEKI_TUT tutulur)."""
    adlar = [a for a in os.listdir(hedef) if a in SABIT_CIKTI or a in (ad + c for c in CIKTILAR)]
    if not adlar:
        return
    kl = os.path.join(hedef, "_onceki", datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
    os.makedirs(kl, exist_ok=True)
    for a in adlar:
        os.replace(os.path.join(hedef, a), os.path.join(kl, a))
    eski = sorted(os.listdir(os.path.join(hedef, "_onceki")))
    for a in eski[:-ONCEKI_TUT]:
        shutil.rmtree(os.path.join(hedef, "_onceki", a), ignore_errors=True)


ALAN_DK = [("kayit_id", "Kayıt", "TEXT"), ("ad", "Dükkân adı", "TEXT"), ("tur_ad", "Tür", "TEXT"),
           ("tur_kaynak", "Tür kaynağı", "TEXT"), ("mahalle", "Mahalle", "TEXT"),
           ("varlik_guven_ad", "Varlık güveni", "TEXT"), ("varlik_puan", "Varlık puanı", "REAL"),
           ("ad_guven_ad", "Ad güveni", "TEXT"), ("tur_guven_ad", "Tür güveni", "TEXT"),
           ("puan_kaynak", "Puan kaynağı", "TEXT"), ("guven_neden", "Puan gerekçesi (ilk 3)", "TEXT"),
           ("olasi_mukerrer", "Olası mükerrer (eş kayıt, p)", "TEXT"), ("bayrak", "Bayrak", "TEXT"),
           ("lat", "Enlem", "REAL"), ("lon", "Boylam", "REAL"), ("teyit", "Teyit (foto)", "TEXT"),
           ("harita_adi", "Haritadaki ad (Overture/OSM, bilgi)", "TEXT"), ("kesik_ad", "Ad kesik?", "INTEGER"),
           ("foto_sayisi", "Foto sayısı", "INTEGER"), ("google_maps", "Google Maps", "TEXT"),
           ("mapillary", "Mapillary", "TEXT")]
ALAN_KV = [("bicim", "Biçim", "TEXT"), ("kategori", "Atık türü", "TEXT"), ("mahalle", "Mahalle", "TEXT"),
           ("guven", "Güven", "TEXT"), ("lat", "Enlem", "REAL"), ("lon", "Boylam", "REAL"), ("teyit", "Teyit", "TEXT"),
           ("gozlem", "Görüldüğü kare", "INTEGER"), ("google_maps", "Google Maps", "TEXT"),
           ("mapillary", "Mapillary", "TEXT")]


def yaz(hedef, tam, disi, kova, ozet, denetim):
    import dukkan_oku as d
    import envanter_cikti as ec
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    for r in tam + disi:
        r["varlik_guven_ad"] = BANT_AD[r["varlik_guven"]]
        r["ad_guven_ad"] = BANT_AD[r["ad_guven"]]
        r["tur_guven_ad"] = BANT_AD[r["tur_guven"]]
    ad = os.path.basename(hedef)
    _dondur(hedef, ad)
    yuksek = [r for r in tam if r["varlik_guven"] == "yuksek"]
    sirala = sorted(tam, key=lambda r: (r["mahalle"], r["tur_ad"], r["ad"]))
    wb = Workbook()
    kalin, sari = Font(bold=True), PatternFill("solid", fgColor="FFF4CC")

    def sayfa(ws, satir, alanlar):
        ws.append([UYARI])
        ws["A1"].font = kalin
        ws.append([b for _, b, _ in alanlar])
        for c in ws[2]:
            c.font = kalin
        for r in satir:
            ws.append([r.get(a) for a, _, _ in alanlar])
            if r.get("varlik_guven") == "dusuk":
                for c in ws[ws.max_row]:
                    c.fill = sari
        ws.freeze_panes = "A3"
        ws.auto_filter.ref = f"A2:{ws.cell(2, len(alanlar)).column_letter}{ws.max_row}"
        for i, (_, b, _) in enumerate(alanlar, 1):
            ws.column_dimensions[ws.cell(2, i).column_letter].width = max(10, min(40, len(b) + 4))
    ws = wb.active
    ws.title = "Dükkânlar (tam)"
    sayfa(ws, sirala, ALAN_DK)
    sayfa(wb.create_sheet("Yüksek güven"), [r for r in sirala if r["varlik_guven"] == "yuksek"], ALAN_DK)
    sayfa(wb.create_sheet("Dükkân dışı"), sorted(disi, key=lambda r: (r["tur_ad"], r["ad"])), ALAN_DK)
    sayfa(wb.create_sheet("Kovalar"), sorted(kova, key=lambda r: (r["mahalle"], r["bicim"])), ALAN_KV)
    ws = wb.create_sheet("Sayı özeti")
    ws.append([UYARI])
    for k, v in ozet["sayi_satir"]:
        ws.append([k, v])
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 60, 40
    ws = wb.create_sheet("Denetim")
    ws.append(["Denetim", "Durum", "Açıklama"])
    for s in denetim:
        ws.append(list(s))
    ws.column_dimensions["A"].width, ws.column_dimensions["C"].width = 24, 110
    xlsx = os.path.join(hedef, f"{ad}_envanter.xlsx")
    wb.save(xlsx + ".tmp")
    os.replace(xlsx + ".tmp", xlsx)
    gpkg = os.path.join(hedef, f"{ad}_envanter.gpkg")
    alan_dk = [(a, t) for a, _, t in ALAN_DK]
    ec.gpkg_yaz(gpkg + ".tmp", {"dukkanlar": (tam, alan_dk), "dukkanlar_yuksek": (yuksek, alan_dk),
                                "dukkan_disi": (disi, alan_dk), "kovalar": (kova, [(a, t) for a, _, t in ALAN_KV])})
    os.replace(gpkg + ".tmp", gpkg)
    simdi = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    ozl = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
            "properties": {"sinif": "tabela", "ad": r["ad"], "tur": r["tur"], "tur_ad": r["tur_ad"],
                           "tur_kaynak": r["tur_kaynak"], "teyit": r["teyit"], "guven": r["varlik_guven_ad"],
                           "guven_neden": f"otomatik mod: varlık {r['varlik_guven_ad']} (p={r['varlik_puan']}), "
                                          f"ad {r['ad_guven_ad']}, tür {r['tur_guven_ad']}",
                           "varlik_guven": r["varlik_guven"], "varlik_puan": r["varlik_puan"],
                           "ad_guven": r["ad_guven"], "tur_guven": r["tur_guven"], "kayit_id": r["kayit_id"],
                           "olasi_mukerrer": r["olasi_mukerrer"], "mahalle": r["mahalle"],
                           "tam_adres": f"{r['mahalle']}, {d.ilce_ayar.ILCE}", "gozlem": r["foto_sayisi"],
                           "kirp": r["kirp"], "google_url": r["google_maps"], "mapillary_url": r["mapillary"]}}
           for r in tam]
    ozl += [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
             "properties": {"sinif": "kova", "kova_mi": "evet", "kova_bicim": r["bicim"], "teyit": r["teyit"],
                            "guven": r["guven"], "mahalle": r["mahalle"],
                            "tam_adres": f"{r['mahalle']}, {d.ilce_ayar.ILCE}", "gozlem": r["gozlem"], "kirp": r["kirp"],
                            "google_url": r["google_maps"], "mapillary_url": r["mapillary"]}} for r in kova]
    d._yaz_json(os.path.join(hedef, "nesneler_zengin.geojson"), {
        "type": "FeatureCollection", "meta": {"kaynak": "otomatik_mod", "uretim": simdi, "uyari": UYARI},
        "features": ozl})
    print(f"-> {xlsx}\n-> {gpkg}")


# ---------------------------------------------------------------- ana akış
def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "dukkan_oku" in sys.modules:
        raise RuntimeError("otomatik_mod.main ayrı süreçte çalışmalı (alt_surec); dukkan_oku zaten yüklü")
    import ilce_ayar
    kaynak = os.path.abspath(ilce_ayar.KLASOR)
    hedef = os.path.abspath(os.environ.get("OTOMATIK_HEDEF") or kaynak.rstrip("\\/") + EK)
    if kaynak.endswith(EK) or os.path.normcase(hedef) == os.path.normcase(kaynak) or \
            os.path.normcase(hedef).startswith(os.path.normcase(kaynak) + os.sep):
        print(f"HATA: hedef klasör kaynakla aynı/içinde olamaz: {kaynak} -> {hedef}")
        return 3
    if not os.path.isdir(kaynak):
        print(f"HATA: kaynak çalışma klasörü yok: {kaynak}")
        return 3
    print(f"OTOMATİK MOD (Claude/insan yok) — kaynak {kaynak} (salt okuma) -> hedef {hedef}\n  {UYARI}")
    once = _durum(kaynak)
    imza = hazirla(kaynak, hedef)
    ilce_ayar.KLASOR = hedef                       # dukkan_oku ve türevleri hedefle yüklenir
    os.environ["ENVANTER_KLASOR"] = hedef
    os.environ.pop("OTOMATIK_SUZME", None)
    import dukkan_oku as d
    assert os.path.normcase(d.KLASOR) == os.path.normcase(hedef), d.KLASOR
    import otomatik_suzme
    otomatik_suzme.tekil_kancasi = kanca           # silmeyen puanlama kancası (OTOMATIK_SUZME açık olsa da)
    import dukkan_tekil
    import dukkan_teyit
    uyari, bilgi = [], []
    with GoruntuKaynak(kaynak, hedef):
        dukkan_tekil.tekil()
    dukkan_teyit.main()
    if os.path.exists(os.path.join(hedef, "nesneler.geojson")):
        import kova_son
        kova_son.main()
    else:
        d._yaz_json(os.path.join(hedef, "kovalar.geojson"), {"type": "FeatureCollection", "features": []})
        uyari.append("nesneler.geojson yok: kova adımı çalışmadı (kova 0)")
    import envanter_cikti as ec
    dukkan, kova, atilan = ec.kayitlar()
    teyit = d._oku_json(os.path.join(hedef, "dukkanlar_teyit.geojson"))["features"]
    tam, disi, sorun = satirlar(teyit, dukkan, atilan)
    engel = butunluk(teyit, tam, disi, sorun, d.ilce_ayar.icinde)
    if kova_uclu():
        esl = kova_eslesme(hedef)
        hk, hsha = kova_haiku_yukle(kaynak) if kova_haiku_acik() else ({}, None)
        for r in kova:
            r["guven_bant"] = kova_bant(r["teyit"], esl.get(r["kirp"], False), uclu=True, haiku=hk.get(r["kirp"]))
            r["guven"] = BANT_AD[r["guven_bant"]]
        bilgi.append("kova güveni ÜÇLÜ (Qwen + Mapillary eşleşmesi; OTOMATIK_KOVA_BANT=uclu)")
        if kova_haiku_acik():
            if not hk:
                bilgi.append(f"{KOVA_HAIKU_DOSYA} yok/boş: Haiku katkısı 0 (üçlü bant Haiku'suz)")
            yuk = sum(kova_bant(r["teyit"], esl.get(r["kirp"], False), True, hk.get(r["kirp"])) == "yuksek"
                      and kova_bant(r["teyit"], esl.get(r["kirp"], False), True) != "yuksek" for r in kova)
            imza[KOVA_HAIKU_DOSYA] = hsha
            bilgi.append(f"kova Haiku teyidi AÇIK (Claude modeli, harici API; 'Claude yok' ifadesi bu çıktı için GEÇERSİZ): "
                         f"{yuk} kayıt orta->yüksek ({KOVA_HAIKU_DOSYA} sha {str(hsha)[:12]}); doğruluğu ölçülmedi")
    else:
        for r in kova:
            r["guven_bant"] = "yuksek" if r["guven"] == ec.GUVEN_AD["yuksek"] else "dusuk"
    # uyarı niteliğindeki (engellemeyen) denetimler
    denetim = []
    try:
        import envanter_kontrol as ek
        genel = ek.main()
        den = d._oku_json(os.path.join(hedef, "denetim.json"))
        for s in den.get("denetimler", []):
            denetim.append((s["kod"], s["durum"], s["mesaj"]))
            if s["durum"] in ("FAIL", "WARN"):
                uyari.append(f"envanter_kontrol {s['kod']} {s['durum']}: {s['mesaj']}")
        bilgi.append(f"envanter_kontrol genel: {genel} (otomatik modda engellemez)")
    except Exception as e:  # noqa: BLE001 — denetim çökmesi çıktıyı durdurmaz, uyarı olur
        uyari.append(f"envanter_kontrol çalışmadı: {e}")
    try:
        if os.path.exists(os.path.join(hedef, "ad_duzeltme_testi.json")):
            import ad_duzeltme_test as adt
            g, t = adt.olc(dukkan)
            bilgi.append(f"Claude'lu ad regresyon seti {g}/{t} (bilgi: otomatik mod Claude adlarını kullanmaz)")
    except Exception as e:  # noqa: BLE001
        bilgi.append(f"ad regresyon seti ölçülemedi: {e}")
    if not TEKIL.get("model"):
        bilgi.append("varlık güveni BASİT PUAN ile (açıklanabilir sinyal toplamı); legacy_claude modeli canlı karardan "
                     "çıkarıldı (LEGACY-KARAR 2026-12-01), dosya duruyor"
                     + (f"; reddedilen: {TEKIL['legacy_red']['yol']}" if TEKIL.get("legacy_red") else ""))
    tel = sum("ad_telefon_maskeli" in r["bayrak"] for r in tam + disi)
    if tel:
        uyari.append(f"adda telefon benzeri dizi maskelendi: {tel} kayıt")
    # sayılar
    p = {r["kayit_id"]: r["varlik_puan"] for r in tam if r.get("varlik_puan") is not None}
    girdi_imza = hashlib.sha256(json.dumps({"surum": SURUM, "girdi": imza, "model": (
        _sha(model_yol()) if TEKIL.get("model") and model_yol() and os.path.exists(model_yol()) else None)}, sort_keys=True).encode()).hexdigest()
    bant = {k: dict(Counter(r[k] for r in tam)) for k in ("varlik_guven", "ad_guven", "tur_guven")}
    simdi = {"tam": len(tam), "disi": len(disi), "kova": len(kova),
             "yuksek": sum(r["varlik_guven"] == "yuksek" for r in tam), "bant": bant,
             "tur": dict(Counter(r["tur"] for r in tam)), "disi_tur": dict(Counter(r["tur"] for r in disi)),
             "kova_bant": dict(Counter(r["guven_bant"] for r in kova)),
             "tahmin_E": sayi_tahmini(p, CIFT) if TEKIL.get("model") else None, "olasi_mukerrer_cift": len(CIFT),
             "okuma": TEKIL.get("okuma"), "tekil": TEKIL.get("tekil"), "girdi_imza": girdi_imza,
             "puan_kaynak": dict(Counter(r["puan_kaynak"] for r in tam))}
    gecmis_yol = os.path.join(hedef, "calisma_gecmisi.json")
    gecmis = d._oku_json(gecmis_yol).get("calismalar", []) if os.path.exists(gecmis_yol) else []
    gec = next((a.split("=", 1)[1] for a in argv if a.startswith("--kapi-gec=")), None)
    e2, u2, b2 = sayi_karsilastir(simdi, gecmis[-1] if gecmis else None, gec)
    engel += e2
    uyari += u2
    bilgi += b2
    zaman = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    sayi_satir = [("Tam liste (üst sınır: sahte + mükerrer içerir)", len(tam)),
                  ("  varlık güveni yüksek / orta / düşük", " / ".join(str(bant["varlik_guven"].get(b, 0)) for b in BANT)),
                  ("  ad güveni yüksek / orta / düşük", " / ".join(str(bant["ad_guven"].get(b, 0)) for b in BANT)),
                  ("  tür güveni yüksek / orta / düşük", " / ".join(str(bant["tur_guven"].get(b, 0)) for b in BANT)),
                  ("Yüksek güven listesi (süzgeç, silme değil)", simdi["yuksek"]),
                  ("Model tahmini E (Σp − olası mükerrer; doğruluk değil)",
                   simdi["tahmin_E"] if simdi["tahmin_E"] is not None else "yok (model kapalı; basit puan olasılık değil)"),
                  ("Olası mükerrer çift (p≥0.5, birleştirilmedi)", len(CIFT)),
                  ("Dükkân dışı katman (kural; atılmadı)", len(disi)), ("Kova", len(kova)),
                  ("Okunan okuma -> tekil kayıt", f"{TEKIL.get('okuma')} -> {TEKIL.get('tekil')}"),
                  ("Puan kaynağı", json.dumps(simdi["puan_kaynak"], ensure_ascii=False)),
                  ("Uyarı", UYARI)]
    rapor = {"zaman": zaman, "kaynak": kaynak, "hedef": hedef, "engel": engel, "uyari": uyari, "bilgi": bilgi,
             "simdi": simdi, "uyari_metni": UYARI, "model": TEKIL.get("model"),
             "sonuc": "ACIK" if not engel else "KAPALI"}
    d._yaz_json(os.path.join(hedef, "otomatik_kapi.json"), rapor)
    for x in bilgi:
        print("   bilgi:", x)
    for x in uyari:
        print("   UYARI:", x)
    sonra = _durum(kaynak)
    if sonra != once:
        degisen = sorted(k for k in set(once) | set(sonra) if once.get(k) != sonra.get(k))
        print("HATA: kaynak klasör değişti (olmamalı):", degisen[:10])
        return 3
    if engel:
        print("OTOMATİK KAPI KAPALI (bütünlük) — çıktı YAZILMADI, önceki çıktılar korundu:")
        for x in engel:
            print("   ✗", x)
        return 2
    print(f"OTOMATİK KAPI AÇIK: tam {len(tam)} · yüksek {simdi['yuksek']} · dışı {len(disi)} · kova {len(kova)} · "
          f"E≈{simdi['tahmin_E']}")
    if "--kuru" in argv:
        print("(--kuru: çıktı ve geçmiş yazılmadı)")
        return 0
    denetim = ([("OTOMATİK MOD", "BİLGİ", UYARI)] + [("uyarı", "WARN", x) for x in uyari]
               + [("bilgi", "INFO", x) for x in bilgi] + denetim)
    ozet = {"zaman": zaman, "uyari_metni": UYARI, "simdi": simdi, "sayi_satir": sayi_satir, "uyari": uyari,
            "bilgi": bilgi, "model": TEKIL.get("model")}
    yaz(hedef, tam, disi, kova, ozet, denetim)
    d._yaz_json(os.path.join(hedef, "otomatik_ozet.json"), {k: v for k, v in ozet.items() if k != "sayi_satir"})
    d._yaz_json(os.path.join(hedef, "otomatik_kayit.json"), {
        "_aciklama": "otomatik mod kayıt puanları (iç kullanım; ham okunan ad + kanıt kırpıntısı içerir: dışarı verilmez)",
        "kayit": {oid: dict(s, katman="tam" if oid in {r["kayit_id"] for r in tam} else "disi")
                  for oid, s in PUAN.items()},
        "cift": CIFT})
    g = d._oku_json(gecmis_yol) or {"_aciklama": "otomatik mod çalıştırmaları (otomatik_mod.py). Son giriş = sayı "
                                                  "karşılaştırma tabanı. Elle silmeyin."}
    g.setdefault("calismalar", []).append(dict({k: v for k, v in simdi.items()}, zaman=zaman, kapi_gec=gec))
    d._yaz_json(gecmis_yol, g)
    return 0


if __name__ == "__main__":
    sys.exit(main())
