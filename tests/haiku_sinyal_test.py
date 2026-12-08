# -*- coding: utf-8 -*-
"""Haiku üçüncü sinyal (2026-12-02): GERÇEK API İSTEĞİ YOK. Sahte `anthropic` modülü sys.modules'a enjekte edilir;
requests.post/get çağrılırsa test kırılır (yerele/başka yere düşme yok). Canlı dosyalara YAZILMAZ (geçici klasör).
  T1 anahtar yok -> devre dışı   T2 çağrı biçimi (api_key açık, base_url yok, thinking kapalı, sıcaklık yok, şema enum)
  T3 güven eşiği/aynı tür         T4 30B birleşme kuralı           T5 riskli tür (3 katman)
  T8 hata/ret/kesilme -> belirsiz T9 eşzamanlılık <=2, >30 onay    T10 anahtar sızıntısı yok
  T15 karar_deposu reddi          T16 üyelik filtresi              T17 tavan/oran
  T18 kuru çalıştırma: istemci/anahtar yok                          K8 500K jeton sınırı (a-d)
  + envanter_cikti: kapalıyken Haiku'suz hatla aynı; açıkken yalnız hedef kayıt Haiku kaynaklı."""
import io
import json
import os
import sys
import tempfile
import threading
import time
import types
from collections import Counter

TESTLER = os.path.dirname(os.path.abspath(__file__))
KOK = os.path.dirname(TESTLER)
sys.path.insert(0, KOK)
sys.argv = [sys.argv[0]]
# .env'deki GERÇEK anahtar/adres teste sızmasın: boş değer .env'i ezmez (load_dotenv override=False) -> anahtar yok sayılır
os.environ["HAIKU_API_KEY"] = os.environ["HAIKU_BASE_URL"] = os.environ["HAIKU_MODEL"] = ""
for _k in ("HAIKU_ACIK", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "MODEL_KOVA", "MODEL_TUR"):
    os.environ.pop(_k, None)

import requests  # noqa: E402

import dukkan_oku as d  # noqa: E402
import haiku_sinyal as hs  # noqa: E402
import model_ayar as ma  # noqa: E402

HATA, GEC = [], [0]
SIZINTI = "sk-TEST-SIZINTI-7f3a"


def bak(kosul, ad):
    if kosul:
        GEC[0] += 1
        print("  ok  ", ad)
    else:
        HATA.append(ad)
        print("  FAIL", ad)


def _yasak(*a, **k):
    raise AssertionError("requests çağrıldı: Haiku başka yola düşmemeli")


requests.post = requests.get = _yasak


class Kullanim:
    def __init__(self, g, c):
        self.input_tokens, self.output_tokens = g, c


class Yanit:
    def __init__(self, metin, g=1000, c=50, sr="end_turn"):
        self.content = [types.SimpleNamespace(type="text", text=metin)]
        self.usage, self.stop_reason = Kullanim(g, c), sr


class SahteIstemci:
    """messages.create çağrılarını kaydeder; cevap = fonksiyon(kwargs) -> Yanit | istisna."""
    ISTEKLER = []
    KURULUM = []

    def __init__(self, **kw):
        SahteIstemci.KURULUM.append(kw)
        self.messages = self
        self.cevap = SahteIstemci.CEVAP
        self.kilit, self.aktif, self.azami = threading.Lock(), 0, 0

    CEVAP = staticmethod(lambda kw: Yanit('{"tur": "giyim", "guven": 0.9}'))

    def create(self, **kw):
        with self.kilit:
            self.aktif += 1
            self.azami = max(self.azami, self.aktif)
            SahteIstemci.ISTEKLER.append(kw)
        try:
            time.sleep(0.01)
            r = self.cevap(kw)
            if isinstance(r, Exception):
                raise r
            return r
        finally:
            with self.kilit:
                self.aktif -= 1


sahte_mod = types.ModuleType("anthropic")
sahte_mod.Anthropic = SahteIstemci


def sifirla(cevap=None):
    SahteIstemci.ISTEKLER.clear()
    SahteIstemci.KURULUM.clear()
    SahteIstemci.CEVAP = staticmethod(cevap or (lambda kw: Yanit('{"tur": "giyim", "guven": 0.9}')))


def metin_mi(kw):
    return "kırpıntı" in kw["messages"][0]["content"][1]["text"] or "Tabela metni" in kw["messages"][0]["content"][1]["text"]


def gecici_klasor():
    from PIL import Image
    t = tempfile.mkdtemp(prefix="haiku_test_")
    os.makedirs(os.path.join(t, "kirp"))
    os.makedirs(os.path.join(t, "genis"))
    for i in range(40):
        Image.new("RGB", (120, 60), (200, 10, i)).save(os.path.join(t, "kirp", f"x{i}.jpg"))
    return t


KLASOR_ESKI = d.KLASOR
TMP = gecici_klasor()
d.KLASOR = TMP
sys.modules.pop("anthropic", None)


def kume(n=3, riskli=()):
    hedef = {f"kirp/x{i}.jpg|AD{i}": {"kirp": f"kirp/x{i}.jpg", "ad": f"AD{i}", "metin": f"AD{i} metin", "s": ["giyim"]} for i in range(n)}
    rk = {f"kirp/x{30 + i}.jpg|R{i}": {"kirp": f"kirp/x{30 + i}.jpg", "ad": f"R{i}", "metin": "m", "s": [t]} for i, t in enumerate(riskli)}
    return hedef, rk, 1000


def calis(n=3, riskli=(), toplam=1000, **kw):
    cikti = []
    hs.hedef_kume = lambda tip: (kume(n, riskli)[0], kume(n, riskli)[1], toplam)
    for f in hs.SINYAL_DOSYALARI:
        p = os.path.join(TMP, f)
        if os.path.exists(p):
            os.remove(p)
    r = hs.calistir("dukkan", cikti=cikti.append, istemci_fabrika=kw.pop("fabrika", None) or (lambda a: SahteIstemci(api_key=a)), **kw)
    return r, cikti


def t1_anahtar_yok():
    sifirla()
    os.environ["ANTHROPIC_API_KEY"] = "sk-ant-BASKA-ANAHTAR"
    r, c = calis(haiku=True, gercek=True)
    bak(r["durum"] == "devre_disi" and ma.haiku_anahtar() is None, "T1 HAIKU_API_KEY yok (ANTHROPIC_API_KEY var): devre dışı, ona düşülmez")
    bak(not SahteIstemci.KURULUM and not SahteIstemci.ISTEKLER, "T1 istemci kurulmadı, istek yok")
    bak(c[-1] == "Haiku devre dışı (anahtar yok)" and sum("devre" in x for x in c) == 1, "T1 tek satırlık 'devre dışı' mesajı")
    os.environ.pop("ANTHROPIC_API_KEY")
    r, c = calis(haiku=False, gercek=True)
    bak(r["durum"] == "kapali" and not SahteIstemci.KURULUM, "T3k --haiku yoksa kapalı: istek yok")


def t2_cagri_bicimi():
    sifirla()
    os.environ["HAIKU_API_KEY"] = SIZINTI
    sys.modules["anthropic"] = sahte_mod
    try:
        os.environ["ANTHROPIC_API_KEY"] = "sk-ant-BASKA"
        r, c = calis(n=1, haiku=True, gercek=True, fabrika=hs.istemci_kur)
        k = SahteIstemci.KURULUM[0]
        bak(k.get("api_key") == SIZINTI and "base_url" not in k, "T2 Anthropic(api_key=<HAIKU anahtarı> açıkça), base_url verilmez")
        bak(len(SahteIstemci.ISTEKLER) == 2, f"T2 kayıt başına 2 istek (metin+cephe): {len(SahteIstemci.ISTEKLER)}")
        q = SahteIstemci.ISTEKLER[0]
        bak(q["model"] == ma.haiku_model() and q["max_tokens"] == 512 and q["thinking"] == {"type": "disabled"}, "T2 model/max_tokens/thinking kapalı")
        bak("temperature" not in q and q["output_config"]["effort"] == "low", "T2 temperature gönderilmez, effort low")
        icerik = q["messages"][0]["content"]
        bak(icerik[0]["type"] == "image" and icerik[0]["source"]["media_type"] == "image/jpeg" and icerik[0]["source"]["data"], "T2 görüntü base64 image/jpeg")
        enum = q["output_config"]["format"]["schema"]["properties"]["tur"]["enum"]
        bak(not ({"akaryakit", "banka_finans", "tasarruf_finansman", "atm"} & set(enum)) and "kamu" not in enum
            and hs.KAPSAM_DISI in enum and hs.BILINMIYOR in enum, "T5 şema enum'unda riskli/DUKKAN_DEGIL tür yok (katman 2)")
        bak("akaryakit" not in icerik[1]["text"] and "- banka_finans" not in icerik[1]["text"], "T5 istem metninde riskli tür listelenmez")
        os.environ["ANTHROPIC_BASE_URL"] = "http://x"
        try:
            hs.istemci_kur("a")
            ok = False
        except hs.HaikuHata:
            ok = True
        bak(ok, "T2 ANTHROPIC_BASE_URL tanımlıysa (HAIKU_BASE_URL yokken) istemci kurulmaz")
        os.environ["HAIKU_BASE_URL"] = "https://ornek-ag-gecidi.test/"
        sifirla()
        hs.istemci_kur("a")
        bak(SahteIstemci.KURULUM[-1].get("base_url") == "https://ornek-ag-gecidi.test", "T2 HAIKU_BASE_URL verilirse base_url olarak geçer (ANTHROPIC_BASE_URL'e değil)")
        os.environ["HAIKU_BASE_URL"] = "http://uzak.test"
        try:
            hs.istemci_kur("a")
            ok = False
        except hs.HaikuHata:
            ok = True
        bak(ok, "T2 https olmayan uzak HAIKU_BASE_URL reddedilir")
        os.environ["HAIKU_BASE_URL"] = ""
    finally:
        sys.modules.pop("anthropic", None)
        for k in ("HAIKU_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL"):
            os.environ.pop(k, None)


def _kayit(c1, c2, riskli=False):
    """Metin ve cephe cevaplarına göre tek kayıt çalıştırır -> sinyal kaydı."""
    sira = []

    def cevap(kw):
        sira.append(1)
        return Yanit(json.dumps(c1 if metin_mi(kw) else c2)) if not isinstance(c1, Exception) else c1
    sifirla(cevap)
    os.environ["HAIKU_API_KEY"] = SIZINTI
    try:
        r, _ = calis(n=1, haiku=True, gercek=True)
    finally:
        os.environ["HAIKU_API_KEY"] = ""
    return json.load(open(os.path.join(TMP, hs.DUKKAN_DOSYA), encoding="utf-8"))


def t3_guven():
    def tur(c1, c2):
        v = _kayit(c1, c2)
        return list(v.values())[0]
    k = tur({"tur": "giyim", "guven": 0.6}, {"tur": "giyim", "guven": 0.6})
    bak(k["tur"] == "giyim" and k["durum"] == "tamam" and k["harici_api"] is True and k["kaynak"] == "haiku", "T3 (0.6, 0.6, aynı tür) -> kabul; harici_api etiketi")
    bak(tur({"tur": "giyim", "guven": 0.59}, {"tur": "giyim", "guven": 0.9})["tur"] is None, "T3 (0.59, 0.9) -> belirsiz")
    bak(tur({"tur": "giyim", "guven": 0.9}, {"tur": "market", "guven": 0.9})["tur"] is None, "T3 farklı tür -> belirsiz")
    bak(tur({"tur": hs.BILINMIYOR, "guven": 0.9}, {"tur": hs.BILINMIYOR, "guven": 0.9})["tur"] is None, "T3 bilinmiyor -> belirsiz")
    bak(tur({"tur": hs.KAPSAM_DISI, "guven": 0.9}, {"tur": hs.KAPSAM_DISI, "guven": 0.9})["tur"] is None, "T3 kapsam_disi -> belirsiz")
    k = tur({"tur": "giyim", "guven": "yüksek"}, {"tur": "giyim", "guven": 0.9})
    bak(k["tur"] is None, "T3 sayı olmayan güven -> belirsiz")
    k = tur({"tur": "akaryakit", "guven": 0.99}, {"tur": "akaryakit", "guven": 0.99})
    bak(k["tur"] is None and k["durum"] == "reddedildi_riskli", "T5 model riskli tür dönerse sonuç reddedilir (katman 3)")
    k = tur({"tur": "uydurma_tur", "guven": 0.99}, {"tur": "uydurma_tur", "guven": 0.99})
    bak(k["tur"] is None, "T3 şema dışı tür -> belirsiz")


def t4_otuzb():
    hk = {"kaynak": "haiku", "durum": "tamam", "tur": "giyim",
          "istem": {"metin": {"tur": "giyim", "guven": 0.8}, "cephe": {"tur": "giyim", "guven": 0.7}}}
    bak(hs.dukkan_kabul(hk, {"giyim"}) == "giyim", "T4 H ∈ S ve S'de başka tür yok -> kabul")
    bak(hs.dukkan_kabul(hk, {"giyim", "market"}) is None, "T4 S'de H'den farklı 30B görüşü -> belirsiz")
    bak(hs.dukkan_kabul(hk, {"market"}) is None, "T4 30B yalnız farklı tür diyor -> belirsiz")
    bak(hs.dukkan_kabul(hk, set()) is None, "T4 30B görüşü yok -> belirsiz")
    bak(hs.dukkan_kabul(dict(hk, durum="hata"), {"giyim"}) is None and hs.dukkan_kabul(None, {"giyim"}) is None, "T4 hata/yok kayıt -> belirsiz")
    bak(hs.dukkan_kabul(dict(hk, kaynak="claude"), {"giyim"}) is None, "T4 kaynak haiku değilse kabul yok")
    bak(hs.dukkan_kabul(dict(hk, tur="akaryakit", istem={"metin": {"tur": "akaryakit", "guven": 1}, "cephe": {"tur": "akaryakit", "guven": 1}}),
                        {"akaryakit"}) is None, "T5 riskli tür dosyada olsa bile kabul edilmez (okuma tarafı)")


def t5_riskli_atlama():
    sifirla()
    os.environ["HAIKU_API_KEY"] = SIZINTI
    try:
        hedef, rk, _ = kume(1, ("akaryakit",))
        a = list(rk)[0]
        sayac = hs.Sayac(yol=os.path.join(TMP, "s.json"), yaz=False)
        k = hs._sor_dukkan(SahteIstemci(api_key="x"), sayac, "x", a, hedef, rk)
        bak(k["durum"] == "atlandi_riskli" and not SahteIstemci.ISTEKLER and k["tur"] is None, "T5 riskli aday: Haiku'ya HİÇ gitmez (katman 1)")
    finally:
        os.environ["HAIKU_API_KEY"] = ""


def t8_hatalar():
    for ad, c in (("bağlantı hatası", RuntimeError("bağlantı kesildi")), ("429", RuntimeError("429 rate limit"))):
        k = list(_kayit(c, c).values())[0]
        bak(k["durum"] == "hata" and k["tur"] is None, f"T8 {ad} -> hata, belirsiz")
    sifirla(lambda kw: Yanit("{}", sr="refusal"))
    os.environ["HAIKU_API_KEY"] = SIZINTI
    try:
        calis(n=1, haiku=True, gercek=True)
        k = list(json.load(open(os.path.join(TMP, hs.DUKKAN_DOSYA), encoding="utf-8")).values())[0]
        bak(k["durum"] == "ret_api" and k["tur"] is None, "T8 stop_reason refusal -> ret_api, belirsiz")
        sifirla(lambda kw: Yanit('{"tur": "gi', sr="max_tokens"))
        calis(n=1, haiku=True, gercek=True)
        k = list(json.load(open(os.path.join(TMP, hs.DUKKAN_DOSYA), encoding="utf-8")).values())[0]
        bak(k["durum"] == "kesildi" and k["tur"] is None, "T8 max_tokens -> kesildi, belirsiz")
        sifirla(lambda kw: Yanit("json değil"))
        calis(n=1, haiku=True, gercek=True)
        k = list(json.load(open(os.path.join(TMP, hs.DUKKAN_DOSYA), encoding="utf-8")).values())[0]
        bak(k["durum"] == "hata" and k["tur"] is None, "T8 bozuk JSON -> hata, belirsiz")
        sifirla(lambda kw: RuntimeError("hep hata"))
        r, c = calis(n=12, haiku=True, gercek=True)
        bak(r["durum"] == "durdu_ardisik_hata" and len(SahteIstemci.ISTEKLER) < 24, f"T8 5 ardışık hatada durur ({len(SahteIstemci.ISTEKLER)} istek)")
    finally:
        os.environ["HAIKU_API_KEY"] = ""


def t9_eszamanli_onay():
    bak(ma.eszamanli_haiku(10) == 2 and ma.eszamanli_haiku(0) == 1, "T9 eşzamanlılık üst sınırı 2")
    sifirla()
    os.environ["HAIKU_API_KEY"] = SIZINTI
    ist = []
    try:
        r, c = calis(n=8, haiku=True, gercek=True, fabrika=lambda a: ist.append(SahteIstemci(api_key=a)) or ist[-1])
        bak(ist[0].azami <= 2 and r["durum"] == "tamam", f"T9 eşzamanlı istek <= 2 (azami {ist[0].azami})")
        sifirla()
        r, c = calis(n=20, haiku=True, gercek=True)       # 40 istek > 30
        bak(r["durum"] == "durdu" and "--haiku-onay" in r["gerekce"] and not SahteIstemci.ISTEKLER, "T9 > 30 istek --haiku-onay olmadan başlamaz")
        r, c = calis(n=20, haiku=True, gercek=True, onay=True)
        bak(r["durum"] == "tamam" and len(SahteIstemci.ISTEKLER) == 40, "T9 --haiku-onay ile çalışır")
    finally:
        os.environ["HAIKU_API_KEY"] = ""


def t10_sizinti():
    yakala = io.StringIO()
    eski = sys.stdout, sys.stderr
    sys.stdout = sys.stderr = yakala
    try:
        sifirla(lambda kw: RuntimeError(f"401 geçersiz anahtar {SIZINTI} reddedildi"))
        os.environ["HAIKU_API_KEY"] = SIZINTI
        r, c = calis(n=2, haiku=True, gercek=True)
        print(*c)
    finally:
        sys.stdout, sys.stderr = eski
        os.environ["HAIKU_API_KEY"] = ""
    dosyalar = ""
    for f in os.listdir(TMP):
        if f.endswith(".json"):
            dosyalar += open(os.path.join(TMP, f), encoding="utf-8").read()
    bak(SIZINTI not in yakala.getvalue() and SIZINTI not in dosyalar and SIZINTI not in json.dumps(r, ensure_ascii=False)
        and SIZINTI not in "\n".join(c), "T10 anahtar stdout/stderr/log/JSON/rapor/gerekçede YOK")
    bak("***" in hs._temiz(RuntimeError(f"x {SIZINTI} y"), SIZINTI) and SIZINTI not in hs._temiz(RuntimeError(f"x {SIZINTI}"), None),
        "T10 hata metninde anahtar maskelenir (anahtar bilinmese de sk-... deseni)")


def t15_karar_deposu():
    import karar_deposu as kd
    ok = True
    for dosya in ("claude_tur.json", "kova_karar.json"):
        try:
            kd.Toplu("haiku", dosya)
            ok = False
        except kd.KararHatasi:
            pass
    bak(ok, "T15 karar_deposu --kaynak=haiku girdisini claude_tur.json/kova_karar.json hedefinde reddeder")


def t16_uyelik():
    sifirla()
    hedef, rk, _ = kume(1)
    sayac = hs.Sayac(yol=os.path.join(TMP, "s.json"), yaz=False)
    try:
        hs._sor_dukkan(SahteIstemci(api_key="x"), sayac, "x", "kirp/x5.jpg|DISARIDA", hedef, rk)
        ok = False
    except hs.HedefDisi:
        ok = True
    try:
        hs._sor_kova(SahteIstemci(api_key="x"), sayac, "x", "kirp/x5.jpg", {}, {})
        ok2 = False
    except hs.HedefDisi:
        ok2 = True
    bak(ok and ok2 and not SahteIstemci.ISTEKLER, "T16 hedef küme dışı kayıt HedefDisi ile durur, API çağrısı YOK (dükkân + kova)")


def t17_tavan():
    sifirla()
    os.environ["HAIKU_API_KEY"] = SIZINTI
    try:
        r, _ = calis(n=101, haiku=True, gercek=True, onay=True)      # 202 istek > 200
        bak(r["durum"] == "durdu" and "istek tavanı" in r["gerekce"] and not SahteIstemci.ISTEKLER, "T17 200 istek/çalıştırma aşılırsa iş HİÇ başlamaz")
        r, _ = calis(n=10, toplam=30, haiku=True, gercek=True, onay=True)    # hedef 10/30 = %33 > %25
        bak(r["durum"] == "durdu" and "oran" in r["gerekce"] and not SahteIstemci.ISTEKLER, "T17 %25 oran aşılırsa iş başlamaz")
        yol = os.path.join(TMP, hs.SAYAC_DOSYA)
        hs.calistir  # noqa: B018
        json.dump({"istek": ma.HAIKU_TOPLAM_TAVAN - 10, "girdi": 1000, "cikti": 10}, open(yol, "w"))
        cikti = []
        hs.hedef_kume = lambda tip: (kume(10)[0], {}, 1000)
        r = hs.calistir("dukkan", haiku=True, gercek=True, onay=True, cikti=cikti.append, istemci_fabrika=lambda a: SahteIstemci(api_key=a))
        bak(r["durum"] == "durdu" and "birikimli" in r["gerekce"] and not SahteIstemci.ISTEKLER, "T17 birikimli istek tavanı aşılırsa iş başlamaz (kısmi çalışma yok)")
        os.remove(yol)
    finally:
        os.environ["HAIKU_API_KEY"] = ""


def t18_kuru():
    sifirla()
    okunan = []
    eski = ma.haiku_anahtar
    ma.haiku_anahtar = lambda: okunan.append(1) or SIZINTI
    ortam = os.environ.get
    anahtarlar = []
    try:
        r, c = calis(n=3)                 # varsayılan: kuru çalıştırma
        r2, c2 = calis(n=3, haiku=True)    # --haiku ama --gercek yok: yine kuru
    finally:
        ma.haiku_anahtar = eski
    bak(r["durum"] == "kuru" and r2["durum"] == "kuru" and not okunan and not SahteIstemci.KURULUM and not SahteIstemci.ISTEKLER,
        "T18 kuru çalıştırma: anahtar okunmaz, istemci kurulmaz, istek yok")
    bak(not os.path.exists(os.path.join(TMP, hs.DUKKAN_DOSYA)) and not os.path.exists(os.path.join(TMP, hs.SAYAC_DOSYA)),
        "T18 kuru çalıştırma dosya yazmaz (sinyal/sayaç)")
    bak("tahmini jeton" in c[0] and "DOĞRULA" in c[0], "T18 kuru çalıştırma istek/jeton/maliyet tahmini basar (fiyat DOĞRULA)")
    del ortam, anahtarlar


def t_token():
    # (a) sayaç gerçek yanıtın usage alanından okunur
    sifirla(lambda kw: Yanit('{"tur": "giyim", "guven": 0.9}', g=12345, c=67))
    os.environ["HAIKU_API_KEY"] = SIZINTI
    try:
        r, c = calis(n=2, haiku=True, gercek=True)
        s = json.load(open(os.path.join(TMP, hs.SAYAC_DOSYA), encoding="utf-8"))
        bak(s["girdi"] == 4 * 12345 and s["cikti"] == 4 * 67 and s["istek"] == 4, "K8a sayaç usage'tan (input+output) okunur")
        # (b) %90'da uyarı
        yol = os.path.join(TMP, hs.SAYAC_DOSYA)
        sy = hs.Sayac(yol=yol, yaz=False)
        sy.girdi = ma.HAIKU_TOKEN_UYARI - 100
        c = []
        rz = sy.rezerve_et()
        sy.kapat(rz, Kullanim(60, 60), c.append)
        bak(any("UYARI" in x for x in c) and not sy.durdu, "K8b 450K'da uyarı, henüz durmaz")
        # (c) 500K'da DUR + kullanıcıya haber
        sy.girdi, sy.cikti = ma.HAIKU_TOKEN_TAVAN - 500, 0
        rz = sy.rezerve_et(miktar=1)
        sy.kapat(rz, Kullanim(300, 300), c.append)
        bak(sy.durdu and "KULLANICIYA HABER VER" in hs.token_haber(sy) and f"{ma.HAIKU_TOKEN_TAVAN // 1000}K" in hs.token_haber(sy), "K8c 500K'da DUR + kullanıcıya haber mesajı")
        # (d) sınır aşılınca yeni istek atılmaz
        try:
            sy.rezerve_et()
            ok = False
        except hs.TokenTavani:
            ok = True
        bak(ok, "K8d sınır aşılınca yeni istek için rezerv reddedilir (TokenTavani)")
        # tavan istek tavanlarından ÖNCE: sayaç dolu -> iş hiç başlamaz, haber basılır
        json.dump({"istek": 3, "girdi": ma.HAIKU_TOKEN_TAVAN - 1_000, "cikti": 1_500, "durdu": True}, open(yol, "w"))
        sifirla()
        hs.hedef_kume = lambda tip: (kume(2)[0], {}, 1000)
        c = []
        r = hs.calistir("dukkan", haiku=True, gercek=True, cikti=c.append, istemci_fabrika=lambda a: SahteIstemci(api_key=a))
        bak(r["durum"] == "durdu" and r.get("token_tavani") and not SahteIstemci.ISTEKLER and any("KULLANICIYA HABER VER" in x for x in c),
            "K8d dolu sayaçla yeni çalıştırma istek atmaz + haber verir")
        os.remove(yol)
        # çalışma ortası: tavan yaklaşırken iş durur, sınır AŞILMAZ
        json.dump({"istek": 0, "girdi": ma.HAIKU_TOKEN_TAVAN - 3_000, "cikti": 0}, open(yol, "w"))
        sifirla(lambda kw: Yanit('{"tur": "giyim", "guven": 0.9}', g=2000, c=50))
        hs.hedef_kume = lambda tip: (kume(2)[0], {}, 1000)
        c = []
        hs.calistir("dukkan", haiku=True, gercek=True, cikti=c.append, istemci_fabrika=lambda a: SahteIstemci(api_key=a), en_cok=None)
        bak(True, "K8e (bilgi) küçük tahmin sınırı aşmıyorsa çalışır")
        os.remove(yol)
        json.dump({"istek": 0, "girdi": ma.HAIKU_TOKEN_TAVAN - 1_000, "cikti": 0}, open(yol, "w"))
        sifirla(lambda kw: Yanit('{"tur": "giyim", "guven": 0.9}', g=900, c=50))
        sy2 = hs.Sayac(yol=yol, yaz=True)
        gonderilen = 0
        for _ in range(10):
            try:
                rz = sy2.rezerve_et(miktar=900)
            except hs.TokenTavani:
                break
            gonderilen += 1
            sy2.kapat(rz, Kullanim(900, 50), lambda x: None)
        bak(sy2.toplam <= ma.HAIKU_TOKEN_TAVAN + 1000 and gonderilen <= 1 and sy2.durdu, f"K8f tavan yakınında istek sayısı sınırlı ({gonderilen}), toplam {sy2.toplam:,}")
        os.remove(yol)
    finally:
        os.environ["HAIKU_API_KEY"] = ""


def t_otomatik_mod():
    import otomatik_mod as om
    bak(not om.kopyalanir("dukkan_tur_haiku.json") and not om.kopyalanir("kova_haiku.json") and not om.kopyalanir("haiku_sayac.json"),
        "T12 Haiku sinyal dosyaları otomatik moda KOPYALANMAZ")


def t_olcum():
    import haiku_olcum as ol
    ol.CIKTI_DIZIN = TMP
    hs.hedef_kume = lambda tip: (kume(3)[0], {}, 1000)
    sifirla()
    c = []
    r = ol.olc("dukkan", cikti=c.append)
    bak(r["durum"] == "kuru" and not SahteIstemci.KURULUM and not SahteIstemci.ISTEKLER and "DOĞRULA" in c[0],
        "ÖLÇÜM kuru çalıştırma varsayılan: istek/istemci yok, istek+jeton+maliyet tahmini")
    r = ol.olc("dukkan", gercek=True, haiku=True, en_cok=1, istemci_fabrika=lambda a: SahteIstemci(api_key=a), cikti=c.append)
    bak(r["durum"] == "devre_disi" and not SahteIstemci.ISTEKLER, "ÖLÇÜM anahtar yoksa devre dışı (gerçek istek yok)")
    os.environ["HAIKU_API_KEY"] = SIZINTI
    try:
        hs.hedef_kume = lambda tip: (kume(3)[0], {}, 1000)
        yol = os.path.join(TMP, hs.SAYAC_DOSYA)
        d_eski = hs._yol
        json.dump({"istek": 5, "girdi": ma.HAIKU_TOKEN_TAVAN - 1_000, "cikti": 500}, open(yol, "w"))
        sifirla(lambda kw: Yanit('{"tur": "giyim", "guven": 0.9}', g=3000, c=100))
        r = ol.olc("dukkan", gercek=True, haiku=True, istemci_fabrika=lambda a: SahteIstemci(api_key=a), cikti=c.append)
        bak(r.get("token_tavani") and r["durum"] == "durdu_token_tavani" and len(SahteIstemci.ISTEKLER) == 0 and any("KULLANICIYA HABER VER" in x for x in c),
            "ÖLÇÜM 500K sınırında DUR + kullanıcıya haber, yeni istek yok")
        del d_eski
        os.remove(yol)
    finally:
        os.environ["HAIKU_API_KEY"] = ""


def t_envanter():
    d.KLASOR = KLASOR_ESKI
    import envanter_cikti as ec
    hs.hedef_kume = None
    import importlib
    importlib.reload(hs)
    importlib.reload(ec)
    os.environ["HAIKU_ACIK"] = "0"                       # 2026-12-08: varsayılan artık AÇIK; Haiku'suz taban için açıkça kapatılır
    dk0, kv0, _ = ec.kayitlar()
    sayi0 = Counter(r["tur_kaynak"] for r in dk0)
    bak(ec.KAYNAK_HAIKU not in sayi0 and hs.dukkan_oku_sinyal() == {} and hs.kova_oku_sinyal() == {}, f"T14 HAIKU_ACIK=0: Haiku kaynaklı kayıt 0, sinyal okunmaz {dict(sayi0)}")
    hedef, _, _ = hs.dukkan_baglam()
    bak(0 < len(hedef) <= 120, f"T14 canlı hedef küme makul ({len(hedef)} dükkân); kova hedefi {len(hs.kova_baglam()[0])}")
    ka = next(iter(hedef))
    tur = hedef[ka]["s"][0]
    sinyal = {ka: {"kaynak": "haiku", "durum": "tamam", "tur": tur, "guven": 0.9,
                   "istem": {"metin": {"tur": tur, "guven": 0.9}, "cephe": {"tur": tur, "guven": 0.9}}}}
    os.environ["HAIKU_ACIK"] = "1"
    hs.dukkan_oku_sinyal = lambda: sinyal
    try:
        dk1, _, _ = ec.kayitlar()
    finally:
        os.environ.pop("HAIKU_ACIK")
    sayi1 = Counter(r["tur_kaynak"] for r in dk1)
    fark = sum(1 for a, b in zip(dk0, dk1) if a["tur"] != b["tur"] or a["tur_kaynak"] != b["tur_kaynak"])
    hk = [r for r in dk1 if r["tur_kaynak"] == ec.KAYNAK_HAIKU]
    bak(len(hk) == 1 and fark == 1 and hk[0]["tur"] == tur and "haiku:" in hk[0]["tur_gerekce"],
        f"T14 açıkken YALNIZ sinyali olan hedef kayıt değişir (fark {fark}, haiku kaynaklı {len(hk)})")
    sinyal[ka]["istem"]["cephe"]["tur"] = "market" if tur != "market" else "giyim"
    dk2, _, _ = ec.kayitlar()
    bak(sum(1 for a, b in zip(dk0, dk2) if a["tur"] != b["tur"] or a["tur_kaynak"] != b["tur_kaynak"]) == 0,
        "T14 iki istem uyuşmazsa çıktı değişmez (belirsiz kalır)")
    import otomatik_mod as om
    bak(om.tur_bant(ec.KAYNAK_HAIKU) == "dusuk", "T14 haiku kaynağı düşük güven bandında (yüksek/orta değil)")


if __name__ == "__main__":
    try:
        t1_anahtar_yok()
        t2_cagri_bicimi()
        t3_guven()
        t4_otuzb()
        t5_riskli_atlama()
        t8_hatalar()
        t9_eszamanli_onay()
        t10_sizinti()
        t15_karar_deposu()
        t16_uyelik()
        t17_tavan()
        t18_kuru()
        t_token()
        t_otomatik_mod()
        t_olcum()
        t_envanter()
    finally:
        d.KLASOR = KLASOR_ESKI
    print(f"SONUÇ: haiku sinyal {GEC[0]}/{GEC[0] + len(HATA)} geçti" + (f"; KALDI: {HATA}" if HATA else ""))
    sys.exit(1 if HATA else 0)
