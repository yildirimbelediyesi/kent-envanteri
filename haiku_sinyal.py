# -*- coding: utf-8 -*-
#
# HAIKU SİNYALİ (2026-12-02) — ÜÇÜNCÜ SİNYAL, HARİCİ API (Anthropic Claude Haiku).
# Tasarım: _egitim/haiku_entegrasyon_tasarim_20261202.md; uygulama raporu: _egitim/haiku_entegrasyon_uygulama_20261202.md
#
# KURALLAR (kullanıcı kararları K1-K9):
#  K1 Haiku TÜM fotoğraflara DEĞİL, yalnız 30B'nin belirsiz bıraktığı dar kümeye sorulur (hedef_kume). Küme dışı kayıt HATAYLA durur.
#  K2 "Sıfır Claude" iddiası Haiku canlı zincirde karar verirse GEÇERSİZdir: etiket "harici API (Anthropic Claude Haiku)".
#  K3 VARSAYILAN KAPALI: --haiku ile açılır; --gercek OLMADAN istek atılmaz (kuru çalıştırma); anahtar (HAIKU_API_KEY)
#     yoksa Haiku sessizce devre dışıdır. ANTHROPIC_API_KEY'e ASLA düşülmez; SDK'ya api_key= açıkça verilir.
#  K5 güven bandı >= 0.6.  K6 tavan: 200 istek/çalıştırma, 600 birikimli, %25 oran, >30 istekte --haiku-onay.
#  K8 500K TOKEN SINIRI (girdi+çıktı, kümülatif, haiku_sayac.json): %90'da uyarı; 500K'da DUR ve KULLANICIYA HABER VER.
#     Sınır istek tavanlarından ÖNCE denetlenir; sayaç gerçek yanıtın usage alanından okunur.
# Riskli türler (akaryakit, banka_finans, tasarruf_finansman, atm) ve DUKKAN_DEGIL Haiku'ya HİÇ girmez (3 katman:
# gönderme öncesi filtre + şema enum'undan çıkarma + sonuç reddi). Haiku sonucu claude_tur.json / kova_karar.json'a YAZILMAZ;
# yalnız kendi sinyal dosyalarına (dukkan_tur_haiku.json, kova_haiku.json); karar_deposu `--kaynak=haiku` girdisini reddeder.
#   python haiku_sinyal.py dukkan|kova [--haiku] [--gercek] [--haiku-onay] [--en-cok=N]   (varsayılan: KURU ÇALIŞTIRMA)
import base64
import io
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import dukkan_oku as d  # noqa: E402
import model_ayar as ma  # noqa: E402

SURUM = 1
DUKKAN_DOSYA = "dukkan_tur_haiku.json"
KOVA_DOSYA = "kova_haiku.json"
SAYAC_DOSYA = "haiku_sayac.json"
SINYAL_DOSYALARI = (DUKKAN_DOSYA, KOVA_DOSYA, SAYAC_DOSYA, "haiku_tur.json")
KAYNAK_ETIKET = "harici API (Anthropic Claude Haiku)"
KAPSAM_DISI = "kapsam_disi"
BILINMIYOR = "bilinmiyor"
# kayıt başına tahmini jeton (ÖLÇÜLMEDİ; tasarım §7): dükkân metin 1700+420+150, cephe 700+690+150, kova 1100+310+100
TAHMIN_JETON = {"dukkan": 2270 + 1540, "kova": 1510}
ISTEK_KAYIT = {"dukkan": 2, "kova": 1}
ISTEK_REZERV = ma.HAIKU_NUM_PREDICT + 4000       # bir istek için en kötü durum payı (rezerv): sınırı AŞMAMAK için


class HaikuHata(Exception):
    pass


class HedefDisi(HaikuHata):
    """Anahtar hedef kümede değil: API çağrısı YAPILMAZ (K1)."""


class TokenTavani(HaikuHata):
    """K8: 500K token sınırı: DUR ve kullanıcıya haber ver."""


def haiku_acik():
    """Çıktı hattı Haiku sinyal dosyalarını okur: 2026-12-08 kullanıcı kararıyla varsayılan AÇIK (HAIKU_ACIK=0 kapatır).
    API çağrısı yapmaz; çağrı için calistir() kapıları geçerlidir."""
    return ma.haiku_acik()


def _yol(ad):
    return os.path.join(d.KLASOR, ad)


def _temiz(e, anahtar=None):
    """Hata metni: anahtar ve anahtar benzeri dizgiler maskelenir; kısaltılır."""
    s = str(e)
    if anahtar:
        s = s.replace(anahtar, "***")
    s = re.sub(r"sk-[A-Za-z0-9_\-]{6,}", "***", s)
    return s[:160]


# ---------------------------------------------------------------- sayaç (K8)
class Sayac:
    """Kümülatif Haiku sayacı: istek, girdi/çıktı jetonu. haiku_sayac.json'da kalıcı (yalnız gerçek çalıştırmada yazılır)."""

    def __init__(self, yol=None, yaz=True):
        self.yol, self.yaz, self.kilit = yol or _yol(SAYAC_DOSYA), yaz, threading.Lock()
        v = d._oku_json(self.yol) if os.path.exists(self.yol) else {}
        self.istek, self.girdi, self.cikti = int(v.get("istek", 0)), int(v.get("girdi", 0)), int(v.get("cikti", 0))
        self.uyari, self.durdu, self.rezerv = bool(v.get("uyari")), bool(v.get("durdu")), 0
        if self.durdu and self.toplam + ISTEK_REZERV <= ma.HAIKU_TOKEN_TAVAN:    # tavan yükseltildi: eski durdu bayrağı artık geçerli değil
            self.durdu = False
        if self.uyari and self.toplam < ma.HAIKU_TOKEN_UYARI:
            self.uyari = False

    @property
    def toplam(self):
        return self.girdi + self.cikti

    def rezerve_et(self, miktar=ISTEK_REZERV, cikti=print):
        """İstek göndermeden ÖNCE: kullanılan + uçuştaki rezerv + bu istek payı sınırı aşıyorsa DUR."""
        with self.kilit:
            if self.durdu or self.toplam + self.rezerv + miktar > ma.HAIKU_TOKEN_TAVAN:
                self.durdu = True
                self._yaz()
                raise TokenTavani(f"toplam {self.toplam:,} + uçuşta {self.rezerv:,} + istek payı {miktar:,} > {ma.HAIKU_TOKEN_TAVAN:,}")
            self.rezerv += miktar
        return miktar

    def kapat(self, rezerv, usage, cikti=print):
        """Yanıt geldi: rezervi bırak, GERÇEK usage'ı (input_tokens + output_tokens) ekle; %90'da uyarı."""
        g = int(getattr(usage, "input_tokens", 0) or 0)
        c = int(getattr(usage, "output_tokens", 0) or 0)
        with self.kilit:
            self.rezerv = max(0, self.rezerv - rezerv)
            self.istek += 1
            self.girdi += g
            self.cikti += c
            if not self.uyari and self.toplam >= ma.HAIKU_TOKEN_UYARI:
                self.uyari = True
                cikti(f"UYARI: Haiku jetonu {self.toplam:,}/{ma.HAIKU_TOKEN_TAVAN:,} (%90 eşiği {ma.HAIKU_TOKEN_UYARI:,} aşıldı)")
            if self.toplam >= ma.HAIKU_TOKEN_TAVAN:
                self.durdu = True
            self._yaz()
        return g, c

    def birak(self, rezerv):
        with self.kilit:
            self.rezerv = max(0, self.rezerv - rezerv)

    def _yaz(self):
        if self.yaz:
            d._yaz_json(self.yol, {"istek": self.istek, "girdi": self.girdi, "cikti": self.cikti, "uyari": self.uyari,
                                   "durdu": self.durdu, "tavan": ma.HAIKU_TOKEN_TAVAN, "model": ma.haiku_model(),
                                   "zaman": time.strftime("%Y-%m-%dT%H:%M:%S")})


def token_haber(sayac):
    """K8: tavana ulaşılınca KULLANICIYA açık mesaj."""
    return (f"*** HAIKU {ma.HAIKU_TOKEN_TAVAN // 1000}K TOKEN SINIRI: {sayac.toplam:,}/{ma.HAIKU_TOKEN_TAVAN:,} jeton kullanıldı "
            f"({sayac.istek} istek) — DURULDU, devam edilmedi. KULLANICIYA HABER VER: yeni istek ancak sınır değişince atılır. ***")


# ---------------------------------------------------------------- hedef küme (K1)
def _h():
    import isletme_hat as h
    return h


def riskli_mi(tur):
    h = _h()
    return tur in h.RISKLI_TURLER or tur in h.DUKKAN_DEGIL


def izinli_turler():
    """Haiku'nun seçebileceği türler (şema enum'u): TURLER − RISKLI − DUKKAN_DEGIL − bilinmiyor/atik_kumbara."""
    h = _h()
    return [k for k in h.TURLER if k not in h.RISKLI_TURLER and k not in h.DUKKAN_DEGIL and k not in (BILINMIYOR, "atik_kumbara")]


def dukkan_baglam():
    """Her dükkân kaydı için, envanter_cikti.kayitlar() ile AYNI girdilerden: (hedef, atlanan_riskli, toplam).
    hedef: {anahtar: {kirp, ad, metin, s}}  s = 30B'nin kullanılabilir tür görüşleri (küme)."""
    import envanter_cikti as ec
    h = _h()
    dk = d._oku_json(_yol("dukkanlar_teyit.geojson"))["features"]
    okuma = d._oku_json(d.OKUMA_YOL)
    ai_tur = d._oku_json(_yol("dukkan_tur.json"))
    cephe = d._oku_json(_yol("dukkan_tur_cephe.json"))
    goz = d._oku_json(_yol("claude_tur.json"))
    hedef, riskli = {}, {}
    for f in dk:
        p = f["properties"]
        a = " ".join(d._norm(p["ad"]))
        metin = " ".join(x["metin"] for k in p["kanit"] for x in okuma.get(k, {}).get("dukkanlar", [])
                         if d._ayni(a, " ".join(d._norm(x["ad"] or x["metin"]))))
        kk = h.tur_karar(metin or p["ad"], p["ad"])
        if kk["durum"] == "kesin":
            continue                                        # kural karar verdi: Haiku'ya gerek yok
        if (d.goz_bul(goz, p["kanit"], p["ad"]) or {}).get("tur"):
            continue                                        # Claude göz etiketi her şeyin önünde
        anahtar = p["kanit"][0] + "|" + p["ad"]
        cp, ai = cephe.get(anahtar), ai_tur.get(anahtar) or {}
        if not (ec._otuzb(cp) or ec._otuzb(ai)):
            continue                                        # 30B görüşü yok: "30B'nin belirsiz bıraktığı" küme değil
        t1, t2 = ec._model_tur(cp), ec._model_tur(ai)
        if ec._otuzb(cp) and ec._otuzb(ai) and t1 and t1 == t2:
            continue                                        # 30B kabulü var: zaten karar
        s = {t for t in (t1, t2) if t}
        ham = {(cp or {}).get("tur"), ai.get("tur")}
        adaylar = set(kk.get("adaylar") or []) | {x["tur"] for x in kk.get("kanit") or []}
        ctx = {"kirp": p["kanit"][0], "ad": p["ad"], "metin": metin or p["ad"], "s": sorted(s)}
        if any(riskli_mi(t) for t in s | adaylar | ham if t and t != BILINMIYOR):   # 'bilinmiyor' = bilgi yok, risk değil
            riskli[anahtar] = ctx                           # katman 1: riskli tür adayda/30B görüşünde -> Haiku'ya GİTMEZ
            continue
        if len(s) == 1:                                     # tek görüş: çelişki (2) ve ikisi-boş (0) KAPALI (belirsiz kalır)
            hedef[anahtar] = ctx
    return hedef, riskli, len(dk)


def kova_baglam(claude_siz=False):
    """Kova: 30B 'goremiyorum'/bozuk bıraktı, Claude kararı yok, sınıflandırıcı puanı yok. -> (hedef, {}, toplam)
    claude_siz=True yalnız RAPOR içindir ("Claude kararı olmasaydı" senaryosu; kapsam dışı, ayrı onay): Claude kararı yok sayılır."""
    g = d._oku_json(_yol("nesneler.geojson"))["features"]
    karar = d._oku_json(_yol("kova_karar.json"))
    qwen = d._oku_json(_yol("kova_qwen_yerel.json"))
    puan = (d._oku_json(_yol("siniflandirici_puan.json")) or {}).get("kova", {})   # kova_son: sınıflandırıcı karar verdiyse 'elif q' dalına inmez
    hedef, toplam = {}, 0
    for f in g:
        p = f["properties"]
        if p["sinif"] != "kova" or not d.ilce_ayar.icinde(*f["geometry"]["coordinates"]):
            continue
        k = p["kirp"]
        kr, q = karar.get(k) or {}, qwen.get(k) or {}
        if kr.get("sil") and not claude_siz:
            continue
        toplam += 1
        if (kr.get("dogru") and not claude_siz) or k in puan or not q or q.get("sonuc") in ("cop_kovasi", "baska_nesne"):
            continue
        hedef[k] = {"kirp": k, "foto_id": p.get("foto_id")}
    return hedef, {}, toplam


def hedef_kume(tip):
    return (dukkan_baglam if tip == "dukkan" else kova_baglam)()


# ---------------------------------------------------------------- istemler ve çağrı
def _goruntu_b64(yol, genislik):
    from PIL import Image
    im = Image.open(yol).convert("RGB")
    if im.width < genislik:
        im = im.resize((genislik, round(im.height * genislik / im.width)), Image.LANCZOS)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=90)
    return base64.b64encode(b.getvalue()).decode()


def _sema_dukkan():
    return {"type": "object", "properties": {"tur": {"type": "string", "enum": izinli_turler() + [BILINMIYOR, KAPSAM_DISI]},
                                             "guven": {"type": "number"}, "kanit": {"type": "array", "items": {"type": "string"}}},
            "required": ["tur", "guven"], "additionalProperties": False}


def _sema_kova():
    return {"type": "object", "properties": {"sonuc": {"type": "string", "enum": ["cop_kovasi", "baska_nesne", "goremiyorum"]},
                                             "bicim": {"type": "string"}, "category": {"type": "string"}, "nesne": {"type": "string"},
                                             "guven": {"type": "number"}},
            "required": ["sonuc", "guven"], "additionalProperties": False}


def istem_dukkan(ad, metin):
    import dukkan_tur
    liste = "\n".join(f"- {k}: {_h().TURLER[k]}" for k in izinli_turler())
    return (_h().AI_PROMPT.replace("{liste}", liste) + dukkan_tur.EK).replace("{ad}", ad).replace("{metin}", metin[:300])


def istem_cephe(ad):
    import tur_cephe
    liste = "\n".join(f"- {k}: {_h().TURLER[k]}" for k in izinli_turler())
    return tur_cephe.PROMPT.format(liste=liste, ad_satiri=(f"Tabeladan okunan ad (yalnız ek bilgi, türü adla UYDURMA): {ad}\n" if ad else ""))


def istem_kova():
    import kova_yerel
    return kova_yerel._istem() + '\nJSON\'a ayrıca "guven": 0.0-1.0 ekle.'


def istemci_kur(anahtar):
    """Anthropic istemcisi: api_key AÇIKÇA verilir (ANTHROPIC_API_KEY'e düşmez). Adres yalnız kullanıcının .env'deki
    HAIKU_BASE_URL'inden gelir (yoksa SDK varsayılanı); ANTHROPIC_BASE_URL (ortam) tanımlıysa ve HAIKU_BASE_URL yoksa reddedilir."""
    try:
        adres = ma.haiku_adres()
    except ValueError as e:
        raise HaikuHata(str(e))
    if not adres and os.environ.get("ANTHROPIC_BASE_URL"):
        raise HaikuHata("ANTHROPIC_BASE_URL tanımlı: Haiku adresi yalnız HAIKU_BASE_URL ile verilir, reddedildi")
    import anthropic
    kw = {"base_url": adres} if adres else {}
    return anthropic.Anthropic(api_key=anahtar, max_retries=2, timeout=60, **kw)


def _cagri(istemci, sayac, anahtar, istem, resim_yolu, genislik, sema, cikti=print):
    """Tek Haiku isteği -> (durum, veri, jeton). Hata/ret/kesilme yutulur (-> belirsiz); TokenTavani yukarı çıkar."""
    rezerv = sayac.rezerve_et(cikti=cikti)           # 500K'yı AŞMAMAK için gönderme öncesi (TokenTavani fırlatabilir)
    try:
        yanit = istemci.messages.create(
            model=ma.haiku_model(), max_tokens=ma.HAIKU_NUM_PREDICT, thinking={"type": "disabled"},
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": sema}},
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": _goruntu_b64(resim_yolu, genislik)}},
                {"type": "text", "text": istem}]}])
    except Exception as e:                           # bağlantı, 429, 5xx, zaman aşımı...: sonuç belirsiz
        sayac.birak(rezerv)
        return "hata", {"hata": type(e).__name__ + ": " + _temiz(e, anahtar)}, {"girdi": 0, "cikti": 0}
    g, c = sayac.kapat(rezerv, getattr(yanit, "usage", None), cikti)      # gerçek usage'tan (K8 a)
    jeton = {"girdi": g, "cikti": c}
    sr = getattr(yanit, "stop_reason", None)
    if sr == "refusal":
        return "ret_api", {}, jeton
    if sr == "max_tokens":
        return "kesildi", {}, jeton
    try:
        metin = next(b.text for b in yanit.content if getattr(b, "type", None) == "text")
        m = metin.strip()
        if m.startswith("```"):                      # proxy (LiteLLM) yapılandırılmış çıktıyı uygulamayabilir: ```json ... ``` çitini soy
            m = m.split("\n", 1)[1] if "\n" in m else ""
            m = m.rsplit("```", 1)[0]
        a, b = m.find("{"), m.rfind("}")
        if a >= 0 and b > a:                         # çevresinde açıklama metni varsa yalnız JSON gövdesini al
            m = m[a:b + 1]
        j = json.loads(m.strip())
        if not isinstance(j, dict):
            raise ValueError("sözlük değil")
    except Exception as e:
        ham = locals().get("metin")
        ornek = _temiz(ham[:100], anahtar) if isinstance(ham, str) else "metin yok"
        return "hata", {"hata": "bozuk yanıt: " + type(e).__name__ + " | " + ornek.replace("\n", " ")}, jeton
    return "tamam", j, jeton


def _guven(j):
    try:
        return max(0.0, min(1.0, float(j.get("guven", 0))))
    except (TypeError, ValueError):
        return 0.0


# ---------------------------------------------------------------- tek kayıt (üyelik filtresi: katman 1)
def _sor_dukkan(istemci, sayac, anahtar_api, anahtar, hedef, riskli, cikti=print):
    """Üyelik filtresi: anahtar hedef kümede değilse HedefDisi (API çağrısı YOK). Riskli -> atlandi_riskli (çağrı YOK)."""
    if anahtar in riskli:
        return {"kaynak": "haiku", "harici_api": True, "model": ma.haiku_model(), "surum": SURUM, "durum": "atlandi_riskli",
                "tur": None, "guven": 0.0, "jeton": {"girdi": 0, "cikti": 0}}
    if anahtar not in hedef:
        raise HedefDisi(f"hedef küme dışı kayıt: {anahtar[:60]}")
    c = hedef[anahtar]
    kirp = os.path.join(d.KLASOR, c["kirp"])
    import tur_cephe
    sem = _sema_dukkan()
    durum1, j1, t1 = _cagri(istemci, sayac, anahtar_api, istem_dukkan(c["ad"], c["metin"]), kirp, 640, sem, cikti)
    durum2, j2, t2 = _cagri(istemci, sayac, anahtar_api, istem_cephe(c["ad"]), tur_cephe.goruntu_yolu(c["kirp"]), 640, sem, cikti)
    jeton = {"girdi": t1["girdi"] + t2["girdi"], "cikti": t1["cikti"] + t2["cikti"]}
    kayit = {"kaynak": "haiku", "harici_api": True, "model": ma.haiku_model(), "surum": SURUM,
             "zaman": time.strftime("%Y-%m-%dT%H:%M:%S"), "jeton": jeton, "istem": {}}
    hata = [x for x in (durum1, durum2) if x != "tamam"]
    if hata:
        kayit.update(durum=hata[0], tur=None, guven=0.0)
        ayr = [str(j.get("hata")) for j in (j1, j2) if isinstance(j, dict) and j.get("hata")]
        if ayr:
            kayit["hata"] = ayr[0][:160]                    # sınıf + maskelenmiş ileti (anahtar _temiz ile temizlenmiş)
        return kayit
    izin = set(izinli_turler())
    gecerli = {}
    for ad, j in (("metin", j1), ("cephe", j2)):
        tur = j.get("tur")
        if tur not in izin | {BILINMIYOR, KAPSAM_DISI}:      # katman 3: sonuç reddi (şema ihlali / riskli tür)
            if riskli_mi(tur):
                kayit["durum"] = "reddedildi_riskli"
            tur = None if tur not in (BILINMIYOR, KAPSAM_DISI) else tur
        gecerli[ad] = {"tur": tur, "guven": _guven(j)}
    kayit["istem"] = gecerli
    if "durum" not in kayit:
        kayit["durum"] = "tamam"
    t1_, t2_ = gecerli["metin"]["tur"], gecerli["cephe"]["tur"]
    sikı = (kayit["durum"] == "tamam" and t1_ in izin and t1_ == t2_
            and min(gecerli["metin"]["guven"], gecerli["cephe"]["guven"]) >= ma.HAIKU_GUVEN_ESIK)
    kayit["tur"] = t1_ if sikı else None
    kayit["guven"] = min(gecerli["metin"]["guven"], gecerli["cephe"]["guven"]) if sikı else 0.0
    kayit["gerekce"] = (f"iki istem uyuştu ({gecerli['metin']['guven']:.1f}/{gecerli['cephe']['guven']:.1f})" if sikı
                        else "iki istem uyuşmadı / güven düşük / bilinmiyor")
    if j2.get("kanit"):
        kayit["istem"]["cephe"]["kanit"] = [str(x)[:80] for x in j2["kanit"]][:3]
    return kayit


def _sor_kova(istemci, sayac, anahtar_api, anahtar, hedef, riskli, cikti=print):
    if anahtar not in hedef:
        raise HedefDisi(f"hedef küme dışı kova: {anahtar[:60]}")
    durum, j, jeton = _cagri(istemci, sayac, anahtar_api, istem_kova(), os.path.join(d.KLASOR, hedef[anahtar]["kirp"]),
                             448, _sema_kova(), cikti)
    kayit = {"kaynak": "haiku", "harici_api": True, "model": ma.haiku_model(), "surum": SURUM, "durum": durum, "jeton": jeton,
             "zaman": time.strftime("%Y-%m-%dT%H:%M:%S"), "gorsel": hedef[anahtar]["kirp"]}
    if durum == "tamam":
        sonuc = j.get("sonuc") if j.get("sonuc") in ("cop_kovasi", "baska_nesne", "goremiyorum") else "goremiyorum"
        kayit.update(sonuc=sonuc, bicim=str(j.get("bicim") or "")[:40], category=str(j.get("category") or "")[:40],
                     nesne=str(j.get("nesne") or "")[:80], guven=_guven(j))
    return kayit


# ---------------------------------------------------------------- çalıştırma (tavanlar, kuru çalıştırma)
def _tahmin(n_kayit, tip):
    return n_kayit * TAHMIN_JETON[tip]


def calistir(tip, haiku=False, gercek=False, onay=False, en_cok=None, istemci_fabrika=None, cikti=print):
    """-> rapor sözlüğü. Varsayılan KURU ÇALIŞTIRMA: anahtar okunmaz, istemci kurulmaz, dosya yazılmaz, istek atılmaz."""
    hedef, riskli, toplam = hedef_kume(tip)
    dosya = _yol(DUKKAN_DOSYA if tip == "dukkan" else KOVA_DOSYA)
    sinyal = d._oku_json(dosya) if os.path.exists(dosya) else {}
    bekleyen = [k for k in hedef if (sinyal.get(k) or {}).get("durum") not in ("tamam", "reddedildi_riskli", "atlandi_riskli")]
    if en_cok:
        bekleyen = bekleyen[:en_cok]
    istek = len(bekleyen) * ISTEK_KAYIT[tip]
    tahmin = _tahmin(len(bekleyen), tip)
    sayac = Sayac(yaz=gercek)
    maliyet = tahmin * 0.8 / 1e6 * ma.HAIKU_FIYAT_GIRDI + tahmin * 0.2 / 1e6 * ma.HAIKU_FIYAT_CIKTI
    ek = ""
    if tip == "kova":
        cs = len(kova_baglam(claude_siz=True)[0])
        ek = f" · Claude kararı OLMASAYDI (kapsam dışı, ayrı onay): {cs} kova ≈ {cs * TAHMIN_JETON['kova']:,} jeton"
    rapor = {"tip": tip, "gercek": bool(gercek), "toplam_kayit": toplam, "hedef": len(hedef), "bekleyen": len(bekleyen),
             "riskli_atlanan": len(riskli), "istek": istek, "tahmini_jeton": tahmin, "tahmini_dolar": round(maliyet, 4),
             "sayac": {"istek": sayac.istek, "jeton": sayac.toplam}, "durum": "kuru", "gerekce": "", "fiyat": "DOĞRULA"}
    oran = len(hedef) / toplam if toplam else 0
    cikti(f"Haiku [{tip}] hedef {len(hedef)}/{toplam} (%{oran * 100:.1f}), bekleyen {len(bekleyen)}, istek {istek}, "
          f"tahmini jeton {tahmin:,}, tahmini ≈${maliyet:.3f} (fiyat DOĞRULA); sayaç {sayac.istek} istek / {sayac.toplam:,} jeton "
          f"(sınır {ma.HAIKU_TOKEN_TAVAN:,})" + ek)

    def dur(neden):
        rapor.update(durum="durdu", gerekce=neden)
        cikti("Haiku DURDU: " + neden)
        return rapor
    # 1) K8: jeton sınırı (istek tavanlarından ÖNCE)
    if sayac.durdu or sayac.toplam + tahmin > ma.HAIKU_TOKEN_TAVAN:
        if sayac.durdu or sayac.toplam >= ma.HAIKU_TOKEN_TAVAN:
            cikti(token_haber(sayac))
            rapor["token_tavani"] = True
        return dur(f"jeton sınırı: kullanılan {sayac.toplam:,} + tahmin {tahmin:,} > {ma.HAIKU_TOKEN_TAVAN:,} (--en-cok=N ile parçala)")
    # 2) K6: istek tavanları, oran, onay
    if istek > ma.HAIKU_ISTEK_TAVAN:
        return dur(f"istek tavanı: {istek} > {ma.HAIKU_ISTEK_TAVAN} (çalıştırma başına); iş başlamadı")
    if sayac.istek + istek > ma.HAIKU_TOPLAM_TAVAN:
        return dur(f"birikimli tavan: {sayac.istek} + {istek} > {ma.HAIKU_TOPLAM_TAVAN}; iş başlamadı")
    if oran > ma.HAIKU_ORAN_UST:
        return dur(f"oran koruması: hedef %{oran * 100:.1f} > %{ma.HAIKU_ORAN_UST * 100:.0f}; iş başlamadı")
    if istek > ma.HAIKU_ONAY_ESIK and gercek and not onay:
        return dur(f"{istek} istek > {ma.HAIKU_ONAY_ESIK}: --haiku-onay gerekli")
    if not gercek:
        cikti("KURU ÇALIŞTIRMA: istek atılmadı, anahtar okunmadı, istemci kurulmadı (gerçek istek: --haiku --gercek)")
        return rapor
    if not haiku:
        rapor.update(durum="kapali", gerekce="Haiku kapalı (--haiku ile açılır)")
        cikti("Haiku kapalı (--haiku ile açılır)")
        return rapor
    anahtar_api = ma.haiku_anahtar()
    if not anahtar_api:
        rapor.update(durum="devre_disi", gerekce="anahtar yok")
        cikti("Haiku devre dışı (anahtar yok)")
        return rapor
    try:
        istemci = (istemci_fabrika or istemci_kur)(anahtar_api)
    except (ImportError, HaikuHata) as e:                   # K6: anahtar/adres/paket hatası AÇIK hata (sessiz devre dışı yok)
        rapor.update(durum="hata", gerekce=_temiz(e, anahtar_api), acik_hata=True)
        cikti("HATA: Haiku istemcisi kurulamadı: " + _temiz(e, anahtar_api))
        return rapor
    sor = _sor_dukkan if tip == "dukkan" else _sor_kova
    kilit, ardisik, yazilan = threading.Lock(), [0], {"n": 0}
    durdur = threading.Event()

    def is_(k):
        if durdur.is_set():
            return k, None
        try:
            return k, sor(istemci, sayac, anahtar_api, k, hedef, riskli, cikti)
        except TokenTavani:
            durdur.set()
            return k, "token"
    try:
        with ThreadPoolExecutor(max_workers=ma.eszamanli_haiku(ma.HAIKU_ESZAMANLI)) as ex:
            for k, kayit in ex.map(is_, bekleyen):
                if kayit is None:
                    continue
                if kayit == "token":
                    continue
                with kilit:
                    sinyal[k] = kayit
                    yazilan["n"] += 1
                    ardisik[0] = ardisik[0] + 1 if kayit["durum"] in ("hata", "kesildi", "ret_api") else 0
                    if ardisik[0] >= 5:
                        durdur.set()
                    d._yaz_json(dosya, sinyal)
    finally:
        sayac._yaz()
    rapor.update(durum="tamam", yazilan=yazilan["n"], sayac={"istek": sayac.istek, "jeton": sayac.toplam})
    if durdur.is_set():
        if sayac.durdu:
            cikti(token_haber(sayac))
            rapor.update(durum="durdu_token_tavani", token_tavani=True, gerekce="500K jeton sınırı")
        else:
            rapor.update(durum="durdu_ardisik_hata", gerekce="5 ardışık hata")
            cikti("Haiku DURDU: 5 ardışık hata")
    return rapor


# ---------------------------------------------------------------- tüketiciler (yalnız dosyayı OKUR; Haiku'yu ÇAĞIRMAZ)
def dukkan_oku_sinyal():
    """{anahtar: kayıt} — HAIKU_ACIK=0 ise BOŞ (çıktı Haiku'suz hatla bayt bayt aynı)."""
    if not haiku_acik():
        return {}
    return d._oku_json(_yol(DUKKAN_DOSYA)) if os.path.exists(_yol(DUKKAN_DOSYA)) else {}


def kova_oku_sinyal():
    if not haiku_acik():
        return {}
    return d._oku_json(_yol(KOVA_DOSYA)) if os.path.exists(_yol(KOVA_DOSYA)) else {}


def dukkan_kabul(hk, s):
    """Sıkı kabul + 30B birleşme kuralı. hk: sinyal kaydı; s: 30B görüşleri kümesi.
    Kabul: durum tamam, tür izinli (riskli/DUKKAN_DEGIL/bilinmiyor değil), iki istemde de güven >= 0.6 ve AYNI tür,
    ve 30B görüşleri == {H} (H'den farklı 30B görüşü varsa ya da 30B görüşü yoksa belirsiz). -> tür ya da None."""
    if not hk or hk.get("kaynak") != "haiku" or hk.get("durum") != "tamam":
        return None
    t, ist = hk.get("tur"), hk.get("istem") or {}
    if t not in izinli_turler() or riskli_mi(t):
        return None
    m, c = ist.get("metin") or {}, ist.get("cephe") or {}
    if m.get("tur") != t or c.get("tur") != t or min(m.get("guven", 0), c.get("guven", 0)) < ma.HAIKU_GUVEN_ESIK:
        return None
    return t if set(s) == {t} else None


def kova_pozitif(hk):
    """Haiku kovada 'cop_kovasi' dedi mi (güven >= 0.6)? Tek başına kova kabul/atma YAPMAZ (yalnız not)."""
    return bool(hk) and hk.get("durum") == "tamam" and hk.get("sonuc") == "cop_kovasi" and hk.get("guven", 0) >= ma.HAIKU_GUVEN_ESIK


def main():
    a = sys.argv[1:]
    if not a or a[0] not in ("dukkan", "kova"):
        sys.exit("kullanım: python haiku_sinyal.py dukkan|kova [--haiku] [--gercek] [--haiku-onay] [--en-cok=N]")
    en_cok = next((int(x.split("=", 1)[1]) for x in a if x.startswith("--en-cok=")), None)
    r = calistir(a[0], haiku="--haiku" in a, gercek="--gercek" in a, onay="--haiku-onay" in a, en_cok=en_cok)
    sys.exit(3 if r.get("token_tavani") else (2 if r.get("acik_hata") or r.get("durum") == "durdu_ardisik_hata" else 0))


if __name__ == "__main__":
    main()
