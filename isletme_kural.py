# -*- coding: utf-8 -*-
#
# İŞLETME KURALLARI (2026-11-25, isletme_hat.py'den ayrıldı): tür sözlüğü, anahtar kelime kuralları, akaryakıt /
# banka / ATM kararları, riskli tür denetimi. SAF kural kodu: ağ, veritabanı, komut satırı yok.
# isletme_hat.py bu modülü `from isletme_kural import *` ile içe aktarır; eski çağrılar (h.TURLER, h.kural_karar,
# h.banka_karar ...) değişmeden çalışır. Kural değişikliği burada yapılır.
import json
import os
import re

_KOKIN = os.path.dirname(os.path.abspath(__file__))

__all__ = ['TURLER', 'DUKKAN_DEGIL', 'ONCELIKLI', 'RISKLI_TURLER', 'KURALLAR', '_TR', '_norm', 'TAM_KELIME', '_kalip', '_DESEN', 'kural_tur', '_AK', '_AK_MARKA', '_AK_SOZ', '_AK_ZAYIF', '_AK_GUCLU_SOZ', 'akaryakit_mi', '_BK', '_BK_MARKA', '_BK_IZIN', '_BK_ATM', '_BK_GENEL', '_BK_ODEME', '_BK_TASARRUF', '_BK_KEFALET', 'banka_karar', 'BANKA_DEGIL', 'banka_degil', 'riskli_kanit', 'BELEDIYE_KURULUS', 'kural_karar']

# kod -> görünen ad. "dükkân değil" türleri işletme listesine girmez, yalnız sayılır.
TURLER = {
    "market": "Market / bakkal",
    "firin_pastane": "Fırın / pastane",
    "kasap": "Kasap / şarküteri",
    "manav": "Manav / kuruyemiş",
    "yeme_icme": "Kafe / restoran",
    "kuafor_guzellik": "Kuaför / güzellik",
    "eczane": "Eczane",
    "saglik": "Sağlık (klinik, optik, diş)",
    "giyim": "Giyim / aksesuar",
    "ayakkabi_canta": "Ayakkabı / çanta",
    "telefon_elektronik": "Telefon / elektronik",
    "mobilya_ev": "Mobilya / ev",
    "hirdavat_yapi": "Hırdavat / yapı",
    "oto_servis": "Oto / servis",
    "emlak": "Emlak",
    "banka_finans": "Banka / finans",
    # 2026-11-25 (Opus, kullanıcı "Fuzulev banka mı?"): tasarruf finansman şirketleri (6361 s. kanun, BDDK) banka
    # DEĞİL: mevduat yok, kredi yok; faizsiz ev/araç birikim sistemi (Eminevim, Fuzulev, Birevim, Katılımevim, Sinpaş...)
    "tasarruf_finansman": "Tasarruf finansman (ev/araç birikim, banka değil)",
    "atm": "ATM (ayrı nokta katmanı, dükkân değil)",
    "egitim_kurs": "Eğitim / kurs",
    "ofis_hizmet": "Ofis / hizmet",
    "diger_dukkan": "Diğer dükkân",
    "kiralik_bos": "Kiralık / boş",
    "kamu": "Kamu / dernek / levha",
    "marka_reklam": "Marka reklamı (dükkân değil)",
    "akaryakit": "Akaryakıt istasyonu",
    "kuyumcu": "Kuyumcu",
    "atik_kumbara": "Çöp kovası / atık kumbarası (dükkân değil)",
    "ilan_afis": "İlan / afiş / duyuru kâğıdı (dükkân değil)",
    "kirtasiye_kitap": "Kırtasiye / fotokopi / kitap",
    "dugun_eglence": "Düğün salonu / eğlence",
    "kahvehane": "Kahvehane / kıraathane",
    "cicek_bahce": "Çiçek / fidan / bahçe",
    "sanayi_imalat": "Sanayi / imalat / atölye",
    "otel_konaklama": "Otel / konaklama",
    "spor_fitness": "Spor salonu / fitness",
    "toptan_gross": "Toptan / gross / depo",
    "evcil_hayvan": "Pet shop / veteriner",
    "belediye_kurulus": "Belediye kuruluşu (dükkân değil)",
    "reklam_panosu": "Reklam panosu / billboard (dükkân değil)",
    "bilinmiyor": "Bilinmiyor",
}
DUKKAN_DEGIL = {"atm", "silindi_goz", "belediye_kurulus", "reklam_panosu", "kiralik_bos", "kamu", "marka_reklam", "atik_kumbara", "ilan_afis", "bilinmiyor"}
# Bu türler başka eşleşme olsa da kazanır (2026-11-10 kullanıcı: kova, direğe asılı kâğıt, durak dükkân değil;
# benzinlik ayrı tür). Sıra = öncelik.
ONCELIKLI = ["atik_kumbara", "kiralik_bos", "akaryakit", "ilan_afis"]
# Görüntü modeli bu türleri ANA katmana atayamaz (yalnız aday): yanlışı pahalı (Opus 2026-11-24)
RISKLI_TURLER = {"akaryakit", "banka_finans", "tasarruf_finansman", "atm"}

# Anahtar kelimeler (küçük harf, Türkçe karaktersiz karşılaştırılır). Kelime başında aranır.
KURALLAR = {
    "kiralik_bos": ["kiralik", "satilik", "devren"],
    "market": ["market", "bakkal", "a101", "a-101", "a 101", "hakmar", "tarim kredi", "macrocenter", "bizim toptan", "bim", "sok", "migros", "carrefour", "file", "gross",
               "tekel", "sarkuteri market", "hipermarket", "supermarket", "bufe", "bufesi"],
    "firin_pastane": ["firin", "ekmek", "pastane", "pasta", "unlu mamul", "simit", "borek", "baklava",
                      "tatli", "patisserie", "bakery"],
    "kasap": ["kasap", "et urunleri", "sarkuteri", "tavuk", "pilic", "et mangal", "et market", "et dunyasi"],
    "manav": ["manav", "kuruyemis", "meyve", "sebze", "aktar"],
    "yeme_icme": ["cafe", "kafe", "kahve", "coffee", "restoran", "restaurant", "lokanta", "doner",
                  "kebap", "kebab", "pide", "lahmacun", "cigkofte", "cig kofte", "kofte", "burger",
                  "pizza", "tost", "corba", "iskender", "durum", "nargile",
                  "balik", "mantı", "manti", "ev yemekleri", "kokorec", "waffle", "dondurma"],
    "kuafor_guzellik": ["kuafor", "kuaforu", "berber", "barber", "guzellik", "hair", "beauty",
                        "nail", "makyaj", "epilasyon", "lazer epilasyon", "sac tasarim"],
    "eczane": ["eczane", "eczanesi", "pharmacy"],
    "saglik": ["klinik", "poliklinik", "hastane", "dis hekimi", "agiz ve dis", "optik", "gozluk",
               "tip merkezi", "fizik tedavi", "laboratuvar", "doktor", "dr.", "psikolog",
               "diyetisyen", "isitme"],
    "giyim": ["giyim", "butik", "boutique", "moda", "tekstil", "konfeksiyon", "gelinlik", "abiye",
              "tesettur", "esarp", "sal", "aksesuar", "terzi", "ic giyim", "corap", "jean"],
    "ayakkabi_canta": ["ayakkabi", "canta", "kundura", "deri"],
    "telefon_elektronik": ["telefon", "cep telefonu", "iletisim", "elektronik", "bilgisayar", "teknoloji",
                           "turkcell", "vodafone", "turk telekom", "uydu", "beyaz esya", "kamera", "elektrik"],
    "mobilya_ev": ["mobilya", "yatak", "baza", "perde", "hali", "kilim", "zuccaciye", "ev tekstili",
                   "dekorasyon", "avize", "aydinlatma", "koltuk", "mutfak", "dugun paket", "ceyiz"],
    "hirdavat_yapi": ["hirdavat", "nalbur", "insaat", "yapi", "boya", "tesisat", "elektrik malzeme", "cam",
                      "aluminyum", "pvc", "seramik", "banyo", "kapi", "parke", "kombi", "dogalgaz", "tel orgu", "tel cit", "cit sistem", "asansor",
                      "mermer", "demir", "kaynak", "matbaa"],
    "oto_servis": ["oto", "otomotiv", "yedek parca", "aku", "lastik", "rot balans", "kaporta",
                   "motor", "oto yikama", "galeri", "servis", "egzoz", "otopark", "lpg", "otogaz", "bisiklet",
                   "motosiklet", "scooter"],
    "akaryakit": ["petrol ofisi", "petrol", "akaryakit", "opet", "shell", "lukoil", "total",
                  "totalenergies", "aytemiz", "alpet", "moil", "kadoil", "sunpet", "termopet",
                  "benzin", "motorin", "q plus", "qplus", "q gas", "qgas", "starpet", "petline", "turkpetrol",
                  "gulf", "energy petrol", "akpet"],                     # bp: "BP Bursa Profil"; lpg/otogaz: dönüşüm atölyesi
    "atik_kumbara": ["kumbara", "kumbarasi", "atik", "geri donusum", "geri kazanim", "cop", "cop kutusu",
                     "cop konteyneri", "pil toplama", "bitkisel yag"],
    "ilan_afis": ["konser", "konseri", "festival", "festivali", "tiyatro", "tiyatrolari", "sempozyum",
                  "toreni", "bayraminiz", "bayramimiz", "mubarek olsun",
                  "vefat", "taziye", "duyuru", "ilan", "ilani", "eleman araniyor", "eleman alinacak",
                  "kayip", "kampi", "mitingi", "etkinlik", "kultur merkezi", "seminer", "soylesi", "konferans",
                  "ucretsiz", "ebeveynlik"],
    "emlak": ["emlak", "gayrimenkul", "real estate", "remax", "re/max", "century 21", "coldwell"],
    "banka_finans": ["doviz"],                       # banka/katılım/ATM: banka_karar() + banka_markalari.json (2026-11-24 Opus)
    # tasarruf finansman: asıl karar banka_karar() (ad üzerinden); bu liste yalnız tabela METNİ için (2026-11-25 Opus)
    "tasarruf_finansman": ["tasarruf finansman", "yapi tasarruf sandigi", "fuzulev", "fuzul ev", "eminevim",
                           "birevim", "katilimevim", "katilim evim"],

    "kuyumcu": ["kuyumcu", "kuyumculuk", "altin", "pirlanta", "mucevher", "jewel", "gold", "taki"],
    "egitim_kurs": ["kurs", "kursu", "kurslari", "dershane", "etut", "okul", "koleji", "kolej",
                    "anaokulu", "kres", "egitim", "akademi", "surucu", "dil okulu", "yabanci dil"],
    "ofis_hizmet": ["avukat", "hukuk", "muhasebe", "mali musavir", "noter", "sigorta", "danismanlik",
                    "reklam", "ajans", "fotograf", "kargo", "kuru temizleme", "temizlik", "nakliyat",
                    "seyahat", "turizm", "matbaa", "foto", "taksi", "oyuncak", "davetiye",
                    "tamir", "anahtar", "saat"],
    "kahvehane": ["kiraathane", "kiraathanesi", "kahvehane", "kahvehanesi", "cay evi", "cayhane", "cay ocagi"],
    "evcil_hayvan": ["petshop", "pet shop", "veteriner", "veterinerlik"],
    "otel_konaklama": ["otel", "oteli", "hotel", "hotels", "pansiyon", "apart otel"],
    "spor_fitness": ["spor salonu", "spor merkezi", "fitness", "gym", "pilates", "crossfit"],
    "cicek_bahce": ["cicekci", "cicekcilik", "fidancilik", "fidanlik", "peyzaj"],
    "kirtasiye_kitap": ["kirtasiye", "kirtasiyesi", "fotokopi", "copy", "kitap", "kitapci", "kitabevi",
                        "kitapevi", "kirtasiyecilik", "yayin dagitim", "dergi"],
    "dugun_eglence": ["dugun salon", "dugun saray", "nikah salonu", "organizasyon", "davet salonu", "balo", "kina", "eglence",
                      "oyun salonu", "playstation", "bilardo", "bowling", "sinema", "internet cafe", "net cafe"],
    "diger_dukkan": ["avm", "alisveris merkezi", "tobacco", "tutun"],
    "kamu": ["apartmani", "apt.", "sitesi", "belediyesi", "mahallesi", "muhtarligi", "parki", "camii", "cami",
             "valiligi", "dernegi",
             "vakfi", "partisi", "park etmeyiniz", "yasaktir",
             "mudurlugu", "gençlik merkezi", "genclik merkezi", "karakol", "sokak", "caddesi", "bulvari",
             "wc", "tuvalet", "bay bayan", "bay - bayan", "mescit", "lavabo",
             "istasyonu", "metro", "bursaray", "duragi", "durak", "otobus", "burulas", "tramvay", "teleferik"],
    "marka_reklam": ["coca-cola", "coca cola", "pepsi", "algida", "magnum", "efes", "tuborg",
                     "red bull", "nescafe", "cocacola", "ulker", "eti"],
}

_TR = str.maketrans("çğıöşüÇĞİÖŞÜâîû", "cgiosuCGIOSUaiu")


def _norm(s):
    return re.sub(r"\s+", " ", (s or "").translate(_TR).lower()).strip()


# Kısa/çok anlamlı sözcükler YALNIZ tam kelime olarak eşleşir (cam≠cami, sal≠salon, bim≠bimbo);
# ötekiler kelime başında eşleşir ve ek alabilir (doner -> dönerci).
TAM_KELIME = {"cam", "sal", "bim", "sok", "file", "aku", "deri", "saat", "kapi", "cami", "sokak", "tost",
              "hali", "dr.", "atm", "ptt", "eti", "altin", "yapi", "motor", "pasta", "boya", "moda",
              "hair", "nail", "jean", "copy", "otel", "kres", "bank", "durum", "kofte",
              "bp", "tp", "total", "lpg", "moil", "cop", "atik", "ilan", "kayip", "secim", "metro", "durak",
              "petrol", "gold", "taki", "wc", "lavabo", "foto", "taksi", "gym", "otel", "hotel"}


def _kalip(k):
    return re.escape(k) + (r"(?![a-z0-9])" if k in TAM_KELIME else "")


_DESEN = {t: re.compile(r"(?<![a-z0-9])(" + "|".join(_kalip(k) for k in sorted(set(ks), key=len, reverse=True))
                        + r")")
          for t, ks in KURALLAR.items()}


def kural_tur(metin, ad):
    """Eşleşen türler kümesi. kiralik_bos ve kamu, başka eşleşme olsa da öncelikli değildir."""
    # telefon maskesi ve "GSM:/Tel:/Cep:" etiketleri dükkân türü değildir
    m = re.sub(r"\[telefon\]|\b(?:gsm|tel|cep|fax|faks)\s*[:.]", " ", f"{ad or ''} {metin or ''}", flags=re.I)
    m = _norm(m)
    return {t for t, d in _DESEN.items() if d.search(m)}


# AKARYAKIT (2026-11-23 kullanıcı): yalnız ADI Türkiye akaryakıt markalarından biri olan yer istasyondur
# (liste: akaryakit_markalari.json, kaynak OSM name-suggestion-index). Tabela metnindeki "petrol/benzin/Shell Helix"
# ya da Qwen tahmini akaryakıt YAPMAZ. Markanın yanında yalnız istasyon sözcükleri olabilir ("BP BURSA ÇATI" değil).
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "akaryakit_markalari.json"), encoding="utf-8") as _f:
    _AK = json.load(_f)
_AK_MARKA = sorted({_norm(x) for v in _AK["markalar"].values() for x in v}, key=len, reverse=True)
_AK_SOZ = {_norm(x) for x in _AK["istasyon_sozcukleri"]}


_AK_ZAYIF = {_norm(x) for x in _AK.get("zayif_markalar", [])}
_AK_GUCLU_SOZ = {_norm(x) for x in _AK.get("guclu_sozcukler", [])}


def akaryakit_mi(ad):
    """'kesin' (marka + istasyon sözcüğü) | 'marka_tek' (güçlü marka, tek ya da zayıf ekle) | 'zayif' (kısa/çok anlamlı
    marka: po, tp, best, total... -> yalnız ADLA akaryakıt SAYILMAZ, aday) | None. (Opus 2026-11-24)"""
    a = re.sub(r"[^a-z0-9 ]", " ", _norm(ad))
    a = " " + re.sub(r"\s+", " ", a).strip() + " "
    for m in _AK_MARKA:
        if f" {m} " in a:
            kalan = a.replace(f" {m} ", " ", 1).split()
            if not all(k in _AK_SOZ for k in kalan):
                return None
            if m in _AK_ZAYIF:
                return "zayif"
            return "kesin" if any(k in _AK_GUCLU_SOZ for k in kalan) else "marka_tek"
    return None


# BANKA / KATILIM / ATM (2026-11-24 Opus): marka listesi banka_markalari.json (HAFIZADAN, BDDK ile doğrulanmalı).
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "banka_markalari.json"), encoding="utf-8") as _f:
    _BK = json.load(_f)
_BK_MARKA = sorted(((_norm(x), grup) for grup in ("bankalar", "katilim_bankalari", "tasarruf_finansman")
                    for v in _BK[grup].values() for x in v), key=lambda t: len(t[0]), reverse=True)
_BK_IZIN = {_norm(x) for x in _BK["izinli_sozcukler"]}
_BK_ATM = {_norm(x) for x in _BK["atm_sozcukleri"]}
_BK_GENEL = {_norm(x) for x in _BK["genel_sozcukler"]}
_BK_ODEME = [_norm(x) for x in _BK["odeme_kaliplari"]]
_BK_TASARRUF = [_norm(x) for x in _BK["tasarruf_kaliplari"]]
# 2026-11-25 Opus: Esnaf ve Sanatkarlar Kredi ve Kefalet Kooperatifi -> banka_finans/kefalet_kooperatifi (banka değil, finans)
_BK_KEFALET = [_norm(x) for x in _BK.get("kefalet_kaliplari", [])]


def banka_karar(ad):
    """-> (tur, alt_tur, guven): guven 'kesin' | 'olasi' (aday: ana katmana girmez) | (None, None, None).
    Marka bulunur, kalan sözcükler izinliyse kesin. Adı yalnız ATM sözcüklerinden (+ marka) oluşuyorsa 'atm' (dükkân değil).
    Tasarruf finansman markaları/kalıpları ayrı tür döner: 'tasarruf_finansman' (banka DEĞİL, ATM'si olmaz; 2026-11-25 Opus)."""
    a = re.sub(r"[^a-z0-9 ]", " ", _norm(ad))
    a = " " + re.sub(r"\s+", " ", a).strip() + " "
    toks = a.split()
    atm_var = bool(set(toks) & {"atm", "bankamatik", "paramatik", "pttmatik"})
    for k in _BK_KEFALET:                                # tabelada "Halkbank" da yazsa kooperatif kalır
        if f" {k} " in a:
            return "banka_finans", "kefalet_kooperatifi", "kesin"
    for m, grup in _BK_MARKA:
        if f" {m} " in a:
            kalan = a.replace(f" {m} ", " ", 1).split()
            kalan = [k for i, k in enumerate(kalan) if not (i + 1 < len(kalan) and kalan[i + 1] in ("sube", "subesi"))]
            if grup == "tasarruf_finansman":
                guven = "kesin" if all(k in _BK_IZIN for k in kalan) else "olasi"
                return "tasarruf_finansman", "tasarruf_finansman", guven
            if kalan and set(kalan) <= _BK_ATM and atm_var:
                return "atm", "atm", "kesin"                     # "ZİRAAT BANKASI ATM" gibi: marka + yalnız ATM sözcüğü
            alt = {"bankalar": "banka", "katilim_bankalari": "katilim_bankasi",
                   "tasarruf_finansman": "tasarruf_finansman"}[grup]
            if all(k in _BK_IZIN for k in kalan) and not (atm_var and "atm" in kalan and len(kalan) == 1):
                return "banka_finans", alt, "kesin"
            if atm_var and set(kalan) <= (_BK_ATM | _BK_IZIN):
                return "atm", "atm", "kesin"
            return "banka_finans", alt, "olasi"
    for k in _BK_TASARRUF:                               # "Sinpaş Tasarruf Finansman A.Ş.", "... Yapı Tasarruf Sandığı"
        if f" {k} " in a:
            return "tasarruf_finansman", "tasarruf_finansman", "kesin"
    for k in _BK_ODEME:
        if f" {k} " in a:
            return "banka_finans", "odeme_noktasi", "kesin"
    if atm_var and set(toks) <= (_BK_ATM | _BK_IZIN):
        return "atm", "atm", "kesin"
    if set(toks) & _BK_GENEL or atm_var:
        return "banka_finans", "genel", "olasi"
    return None, None, None


# BANKA DEĞİL (2026-11-25 Opus, hata sınıfı 3 "tür karışması"): adında sigorta geçen işletme sigorta acentesidir
# (SEDDK'ye bağlı; BDDK bankası değil) -> ofis_hizmet. Göz kararını (claude_tur) da geçer: "Generali Sigortas"
# gözle banka_finans yazılmıştı. Adında kesin banka markası varsa ("X Bankası Sigorta Şubesi") uygulanmaz.
# Test: ad_duzeltme_testi.json "sigorta_banka_degil". Yeni madde eklerken önce test ekleyin.
BANKA_DEGIL = [(re.compile(r"(?<![a-z])sigorta"), "ofis_hizmet")]


def banka_degil(ad):
    """banka_finans denmiş ama banka OLMAYAN ad -> doğru tür, yoksa None."""
    if banka_karar(ad)[2] == "kesin":
        return None
    a = _norm(ad)
    return next((t for rx, t in BANKA_DEGIL if rx.search(a)), None)


def riskli_kanit(tur, metinler):
    """Riskli tür (banka_finans / tasarruf_finansman / akaryakit) için ad ya da kanıt kırpıntılarındaki okumalarda
    KESİN kural kanıtı var mı? Yoksa kayıt silinmez/değiştirilmez, şüpheli kuyruğuna gider (envanter_kontrol D11)."""
    for m in metinler:
        if not m:
            continue
        if tur == "akaryakit":
            if akaryakit_mi(m) in ("kesin", "marka_tek"):
                return True
        elif tur in ("banka_finans", "tasarruf_finansman"):
            bt, _a, bg = banka_karar(m)
            if bg == "kesin" and (bt == tur or (tur == "banka_finans" and bt == "atm")):
                return True
            if tur == "tasarruf_finansman" and "tasarruf_finansman" in kural_tur(m, m):
                return True
        else:
            return True
    return False


# BELEDİYE KURULUŞLARI (2026-11-23 kullanıcı: "BESAŞ belediyenindir ... haritada yer almasın bile") -> tamamen atılır
BELEDIYE_KURULUS = re.compile(r"(?<![a-z0-9])(besas|buski|burulas|busmek|et[ -]?ba)(?![a-z0-9])")


def kural_karar(metin, ad):
    if BELEDIYE_KURULUS.search(_norm(ad)):
        return "belediye_kurulus", {"belediye_kurulus"}
    ak = akaryakit_mi(ad)
    if ak in ("kesin", "marka_tek"):                 # 'zayif' (po/tp/best/total...) adla akaryakıt SAYILMAZ -> aday
        return "akaryakit", {"akaryakit"}
    bt, _alt, bg = banka_karar(ad)
    if bg == "kesin":
        return bt, {bt}
    es = kural_tur(metin, ad) - {"akaryakit"}
    # Belediyenin numaralı reklam panoları ("172 YILDIRIM BELEDİYESİ ...", "090 KÜLTÜR SANAT ...") dükkân değil
    # (2026-11-10 kullanıcı). Pano no'su 3 hanelidir: metnin başında ya da "belediyesi" yanında.
    nm = _norm(metin)
    if re.match(r"\d{3} (?![\d.])", nm) or re.search(r"belediyesi \d{3}\b|\b\d{3} (yildirim )?belediyesi", nm):
        return "ilan_afis", es
    if not es:
        return None, es
    if len(es) == 1:
        return next(iter(es)), es
    if {"akaryakit", "oto_servis"} <= es and re.search(r"tamir|bakim|servis", _norm(f"{ad} {metin}")):
        return "oto_servis", es                      # "Shell Helix ... oto tamir servisi" = yağ reklamlı servis
    if {"kasap", "market"} <= es and re.search(r"et market", nm):
        return "kasap", es                           # "Balıkesir Et Market" = kasap (kullanıcı hakemi)
    for t in ONCELIKLI:                              # kova/kiralık/benzinlik/ilan her şeyi geçersiz kılar
        if t in es:
            return t, es
    if "tasarruf_finansman" in es:                   # "EV DE ALDIR, OTO DA. fuzul EV": marka sözcükleri özgül (2026-11-25)
        return "tasarruf_finansman", es
    dukkan = es - {"kamu", "marka_reklam"}
    if len(dukkan) == 1:                             # dükkân + "caddesi" gibi adres sözcüğü
        return next(iter(dukkan)), es
    return None, es                                  # çakışma -> AI
