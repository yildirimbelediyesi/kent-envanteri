# -*- coding: utf-8 -*-
#
# DÜKKÂN AD KURALLARI (2026-11-25, dukkan_oku.py'den ayrıldı): ad normalleştirme, "dükkân değil" kuralları
# (ilan, konut, trafik, menü, marka logosu), iki adın aynı dükkân olup olmadığı. SAF kural kodu: ağ, GPU, ilçe
# klasörü yok (yalnız kod yanındaki urun_marka.json okunur). dukkan_oku.py bu modülü `from dukkan_ad import *`
# ile içe aktarır; d._norm, d._ayni, d._dukkan_degil ... çağrıları değişmeden çalışır.
import difflib
import json
import os
import re

__all__ = ['_GOZ_DIZIN', 'goz_bul', '_norm', 'GENEL', 'SEKTOR', 'ILAN', 'KONUT', 'URUN_REKLAM', 'MARKA_LOGO', 'MENU', 'FIYAT', 'TRAFIK', 'TRAFIK_TEK', '_dukkan_degil', '_marka', '_ayni_kesin', '_ayri_etiket', '_ayri_mi', '_ayni']


def _norm(s):
    s = (s or "").replace("İ", "i").replace("I", "ı").lower().translate(str.maketrans("çğıöşüâî", "cgiosuai"))
    return re.sub(r"[^a-z0-9 ]", " ", re.sub(r"\[telefon\]", " ", s)).split()


# yalnız bu kelimelerden oluşan ad dükkân adı değildir (yer tutucu / slogan / genel ifade; 2026-11-12 gözle kontrol)
GENEL = set("isletme isletmesi adi magaza magazasi satis perakende toptan toptanci fiyatina fiyat acildik indirim "
            "kampanya kampanyasi firsat yeni sube buyuk mega dev super satici noktasi at en uygun ucuz yemek sal sarp esarp yazma bandan bandana fabrika bosaltiyoruz "
            "jant yenileme merkezi merkez mekanik ekspertiz eksper parti giris cikis otopark yetkili servis servisi tel telefon gsm www com tr ve "
            "urunleri urunler cesitleri hizmet hizmetleri kiralik satilik".split())


SEKTOR = set("otomotiv oto market marketi eczane eczanesi kuafor berber optik emlak insaat tekstil giyim mobilya "
             "konut konutlari sitesi sigorta sigortasi kirtasiye firin pastane pastanesi cafe kafe restoran lokanta "
             "lastik elektrik elektronik nalbur kasap sarkuteri bank banka bankasi turkiye kuyumcu ticaret ltd sti as "
             "tel cit orgu cam kapi celik mermer avm salonu dugun surucu kursu anaokulu okulu veteriner petrol "
             "plastik pvc spor sport muhendislik sandalye masa gida bufe kebap pide doner cicek hali perde "
             "teknoloji iletisim telekom blok apt apartmani".split())


# dükkân DEĞİL (2026-11-13 Mollaarap gözle kontrolü + kullanıcı kuralları): satılık/kiralık ilanı, konut adı,
# vitrin/dolap ürün reklamı, yalnız sayı
ILAN = re.compile(r"\b(satilik|kiralik|satili|kirali|devren|devredilik|komple bina)\b")
KONUT = {"ap", "apt", "sitesi", "apartmani", "apartman", "konutlari", "konutu", "rezidans", "residence"}
URUN_REKLAM = {"algida", "frutti", "frutm", "magnum", "coca", "cola", "pepsi", "ulker", "nestle", "carte", "golf",
               "panda", "marlboro", "parliament", "camel", "winston", "tuborg", "efes"}
# 2026-11-24 (Opus): liste yapılandırılabilir -> urun_marka.json. MARKA_LOGO: ad YALNIZ markadan oluşuyorsa
# ("GOODMAN", "BUDERUS") tabeladaki marka logosudur, dükkân adı değil.
MARKA_LOGO = set()
try:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "urun_marka.json"), encoding="utf-8") as _f:
        _um = json.load(_f)
    URUN_REKLAM |= set(_um.get("urun_reklam", []))
    MARKA_LOGO = set(_um.get("marka_logo", []))
except FileNotFoundError:
    pass


MENU = set("kokorec sirdan mumbar kofte pide lahmacun doner corba tost simit pogaca borek tahinli kebap durum "
           "tavuk pilic et balik kahvalti tatli pasta baklava kunefe dondurma cay kahve".split())


FIYAT = re.compile(r"\d[\d.,]*\s*(₺|tl\b|TL\b)|₺")


TRAFIK = re.compile(r"\b(park yapilmaz|park etmek yasak\w*|parketmek yasak\w*|girilmez|giris yok|cikis yok|"
                    r"tek yon|yol ver|okul gecidi|yaya gecidi|yasaktir|cekici ile cekilir|otopark yapilmaz)\b")
TRAFIK_TEK = {"dur", "stop", "yavas", "dikkat", "durak", "otopark", "park"}


def _dukkan_degil(anahtar, metin, urun_ok=False):
    # 2026-11-23: trafik / park levhası (ör. "PARK YAPILMAZ" sunucu modeliyle dükkân diye okundu)
    if TRAFIK.search(" ".join(_norm(metin)) + " " + anahtar) or anahtar in TRAFIK_TEK:
        return True
    t = set(anahtar.split())
    if set(_norm(metin)) & KONUT:                         # "AKYILDIZ" + metinde "KONUTLARI" -> konut tabelası
        return True
    if any(difflib.SequenceMatcher(None, w, x).ratio() >= 0.8 for w in t - {"kirik"}   # "KIRIK ÇATAL" ilan değil
           for x in ("kiralik", "satilik")):
        return True                                       # "KORALIK", "SATLIK": okuma hatalı ilan
    if t <= MENU | GENEL:                                 # yalnız menü satırı ("KOKOREÇ ŞİRDAN MUMBAR KÖFTE")
        return True
    return (bool(ILAN.search(" ".join(_norm(metin)))) or bool(t & KONUT) or _marka(anahtar, urun_ok)
            or anahtar.replace(" ", "").isdigit())


def _marka(anahtar, urun_ok=False):
    """Ürün reklamı / marka logosu adı mı (urun_marka.json). Şüpheli kuyruğu için ayrı tutulur."""
    t = set(anahtar.split())
    return bool(t) and ((bool(t & URUN_REKLAM) and not urun_ok) or t <= MARKA_LOGO | {"ve"})


def _ayni_kesin(a, b):
    """İki DOĞRULANMIŞ ad aynı dükkân mı (sıkı): yazım çok benzer (>=0.8) ya da kısa adın her ayırt edici kelimesi
    uzun adda aynen / baş-son parçası olarak geçiyor ("ELVA" ~ "ELVAN GROSS", "OĞDU" ~ "GÜNDOĞDU").
    "METRO SÜT" ~ "METRO SÜRÜCÜ KURSU" ve "SALON İPEK" ~ "SALON SPEL" AYNI DEĞİL."""
    if difflib.SequenceMatcher(None, a, b).ratio() >= 0.8:
        return True
    k, u = sorted((a, b), key=len)
    ok = [t for t in k.split() if t not in SEKTOR and t not in GENEL and len(t) >= 3]
    ou = [t for t in u.split() if t not in SEKTOR and t not in GENEL]
    # baş/son parçası: kısa parça uzun kelimenin en az %60'ı olmalı ("YASİ" ~ "DÜNYASI" aynı değil)
    return bool(ok) and all(any(t == w or (min(len(t), len(w)) >= 4 and min(len(t), len(w)) >= 0.6 * max(len(t), len(w))
                                           and (w.startswith(t) or w.endswith(t) or t.endswith(w)))
                                for w in ou)
                            for t in ok)


def _ayri_etiket(karar):
    """claude_karar '__ayri__' (2026-11-25, Opus): [[[kırpıntı...], [kırpıntı...], ...], ...] — her girişte
    kullanıcı/Claude'un AYRI dükkân olduğuna karar verdiği kırpıntı grupları (aynı sahibin yan yana iki cephesi:
    "ŞEHİTOĞULLARI YAPI MALZEMELERİ" / "ŞEHİTOĞULLARI YAPI"). Döner {kırpıntı: {(giriş, grup)}}."""
    et = {}
    for i, giris in enumerate(karar.get("__ayri__", [])):
        for j, grup in enumerate(giris):
            for k in grup:
                et.setdefault(k, set()).add((i, j))
    return et


def _ayri_mi(ea, eb):
    """İki kayıt/kümenin etiketleri aynı __ayri__ girişinin FARKLI gruplarında mı -> otomatik birleşmez.
    Yalnız açık __birlestir__ kararı bunu aşar (o adım bu denetimi yapmaz)."""
    return any(i == i2 and j != j2 for i, j in ea for i2, j2 in eb)


def _ayni(a, b):
    """Aynı dükkân mı: benzer ad ya da biri ötekinin kesik hali (baştan/sondan, >=5 harf)."""
    oa, ob = (" ".join(t for t in x.split() if t not in SEKTOR and t not in GENEL) for x in (a, b))
    if len(oa) >= 3 and len(ob) >= 3:                     # ayırt edici kısımlar karşılaştırılır (otomotiv vb. köprü olmaz)
        if difflib.SequenceMatcher(None, oa, ob).ratio() >= 0.8:
            return True
    elif difflib.SequenceMatcher(None, a, b).ratio() >= 0.9:
        return True
    k, u = sorted((a, b), key=len)
    ozel = [t for t in k.split() if len(t) >= 3 and t not in SEKTOR and t not in GENEL]
    return len(k) >= 5 and bool(ozel) and (u.endswith(k) or u.startswith(k) or (" " + k + " ") in (" " + u + " "))


_GOZ_DIZIN = {}


def goz_bul(goz, kanit, ad):
    """claude_tur.json kaydını bul. Anahtar kanit[0]|ORİJİNAL ad'dır; birleşme sonrası kanit[0] kayabilir ->
    kanıt kırpıntılarının herhangi birinde, okunan ad ya da düzeltilmiş ad bu adla aynı olan kayıt da kabul edilir."""
    r = goz.get(kanit[0] + "|" + ad)
    if r is not None:
        return r
    if id(goz) not in _GOZ_DIZIN:
        dz = {}
        for k, v in goz.items():
            if "|" in k and isinstance(v, dict):
                kp, a0 = k.split("|", 1)
                dz.setdefault(kp, []).append((" ".join(_norm(a0)), " ".join(_norm(v.get("ad") or "")), v))
        _GOZ_DIZIN[id(goz)] = (goz, dz)
    dz = _GOZ_DIZIN[id(goz)][1]
    a = " ".join(_norm(ad))
    for k in kanit:
        for a0, a1, v in dz.get(k, []):
            if a and (a0 == a or a1 == a):
                return v
    return None
