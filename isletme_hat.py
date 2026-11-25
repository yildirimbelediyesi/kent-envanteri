# -*- coding: utf-8 -*-
#
# İŞLETME ENVANTERİ — tabela metninden "nerede ne tür dükkân var" listesi
# ----------------------------------------------------------------------
# Girdi : mapillary_envanter.sqlite (nesneler: magaza_tabelasi / reklam_tabelasi;
#         tabela_metin, tabela_isletme_adi, konum, adres, UAVT)
# Adımlar:
#   1) kural  : anahtar kelime -> tür (tek tür eşleşirse kesin; 0 ya da >1 ise AI'ya)
#   2) ai     : kuralın çözemediği metinler -> yerel LLM'e YALNIZ METİN (görüntü yok),
#               sabit tür listesinden seçim, JSON {tur, alt_tur, guven}
#   3) birlestir: ~10 m içinde aynı UAVT / benzer ad / aynı tür -> tek işletme
#   4) cikti  : isletme_envanteri.xlsx (İşletmeler + Mahalle özeti), .csv, isletmeler.geojson
# Önbellek: _mly_onbellek/isletme_tur.json (kesilirse kaldığı yerden sürer, aynı soru tekrar sorulmaz)
#
#   python isletme_hat.py kural                 kural istatistiği (ücretsiz, anında)
#   python isletme_hat.py oku [--limit=N]       ilk okumada boş çıkan tabelaları Qwen3-VL ile yeniden oku
#                                               -> _mly_onbellek/tabela_metin_yeniden.json (envanteri değiştirmez)
#   python isletme_hat.py ai [--limit=50] [--model=gemma3:27b]
#   python isletme_hat.py cikti                 birleştir + Excel/CSV/GeoJSON
#   python isletme_hat.py hepsi [--model=...]   ai + cikti
# Model seçimi (2026-11-09 karşılaştırması): görüntü okuma = Qwen3-VL (Gemma görüntüde metin UYDURUYOR),
# metinden tür = kural + Gemma3 (görüntüsüz, hızlı).
#
# NOT: AI adımı ortak Ollama makinesine (arkadaşla paylaşımlı) gider -> büyük koşudan önce sor.

import difflib
import json
import math
import os
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

_KOKIN = os.path.dirname(os.path.abspath(__file__))
DB_YOL = os.path.join(_KOKIN, "mapillary_envanter.sqlite")
ONBELLEK = os.path.join(_KOKIN, "_mly_onbellek", "isletme_tur.json")
XLSX_YOL = os.path.join(_KOKIN, "isletme_envanteri.xlsx")
CSV_YOL = os.path.join(_KOKIN, "isletme_envanteri.csv")
GEOJSON_YOL = os.path.join(_KOKIN, "isletmeler.geojson")

MODEL = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--model=")), "gemma3:27b")
LIMIT = next((int(a.split("=", 1)[1]) for a in sys.argv if a.startswith("--limit=")), None)
ESZAMANLI = 2
ISTEM_SURUM = 8            # AI_PROMPT değişince artır -> önbellekteki eski cevaplar yeniden sorulur
# --yeniden-tur=diger_dukkan : tüm önbelleği değil, yalnız o türe düşmüş eski cevapları yeniden sor
# (2026-11-10: v2 istemi belirsizleri diger_dukkan'a yığdı; v3 düzeltti)
YENIDEN_TUR = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--yeniden-tur=")), None)
BIRLESTIR_M = 10.0
AD_BENZERLIK = 0.75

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


TM_YOL = os.path.join(_KOKIN, "_mly_onbellek", "tabela_metin.json")
YENI_OKUMA_YOL = os.path.join(_KOKIN, "_mly_onbellek", "tabela_metin_yeniden.json")


GENIS_YOL = os.path.join(_KOKIN, "_mly_onbellek", "tabela_metin_genis.json")
GENIS_KARE = os.path.join(_KOKIN, "_tabela_kareler_genis")


def _kelimeler(m):
    return {w for w in re.findall(r"[a-z0-9]{3,}", _norm(m)) if w != "telefon"}


def genis_sec(eski, yeni):
    """Geniş okuma ne zaman eskinin yerine geçer? (komşu dükkân yazısı karışmasın)
    - eski boşsa -> yeni
    - eskinin kelimelerinin >=%70'i yenide varsa ve yeni daha uzunsa -> yeni (eksik tamamlandı)
    - aksi halde eski kalır (yeni farklı bir şey okumuş olabilir; 'genis_farkli' diye işaretlenir)"""
    ek, yk = _kelimeler(eski), _kelimeler(yeni)
    if not yk:
        return "eski"
    if not ek:
        return "yeni"
    # eski kelime yenide aynen ya da TAMAMLANMIŞ olarak ("san" -> "sanli", "kir" -> "kirtasiye") var mı?
    karsilik = sum(1 for w in ek if w in yk or any(y.startswith(w) and len(y) > len(w) for y in yk))
    tamamlanan = sum(1 for w in ek if w not in yk and any(y.startswith(w) for y in yk))
    if karsilik >= 0.7 * len(ek) and (len(yk) > len(ek) or tamamlanan):
        return "yeni"
    return "eski" if karsilik >= 0.7 * len(ek) else "farkli"


_GENEL_KISA = {"ve", "ile", "the", "and", "tel", "gsm", "cep", "ltd", "sti", "san", "tic", "a.s", "no", "dr", "av",
               "dt", "uzm", "bay", "her", "tum", "cok", "yeni", "ozel", "en", "de", "da", "of", "co", "ın", "bir"}


def kesik_supheli(metin, kutu):
    """Kesik okunmuş olabilir mi? (geniş okumayı yalnız bunlara harca — tümü ~49 saat sürerdi)
    - metnin ilk/son harf dizisi yarım kelimeye benziyor (2-3 harf, yaygın kısaltma değil): "Kır", "OR", "EL"
    - ya da tabela kutusu 360° karenin sağ/sol kenarına %2'den yakın"""
    if kutu and (kutu[0] < 0.02 or kutu[2] > 0.98):
        return True
    w = [x for x in re.findall(r"[^\W\d_]+", _norm(metin.replace("[telefon]", " ")))]
    if not w:
        return False
    uclar = {w[0], w[-1]} if len(w) > 1 else set()
    return any(2 <= len(x) <= 3 and x not in _GENEL_KISA for x in uclar)


def genis_oku():
    """2026-11-11 (kullanıcı: "tabelayı tam almıyor, eksik okuyor"): her tabelanın karesini indir, GENİŞ
    kırpıntıyla (tabela_metin._kirp genis=True) Qwen3-VL'e yeniden okut. Ortak sunucu kuralı: en fazla 2
    eşzamanlı; art arda 3 hata ya da 90 sn üstü yanıtta DURUR (kaldığı yerden devam eder)."""
    os.environ.setdefault("LLM_SAGLAYICI", "ollama")
    import app
    import tabela_metin as tm
    boyut, tmj, genis = _json(tm.BOYUT_YOL), _json(TM_YOL), _json(GENIS_YOL)
    os.makedirs(GENIS_KARE, exist_ok=True)
    ids = [k for k in tmj if k in boyut and boyut[k].get("foto_id") and k not in genis
           and ("--hepsi" in sys.argv or kesik_supheli(tmj[k].get("metin") or "", boyut[k].get("kutu")))]
    ozel = next((a.split("=", 1)[1].split(",") for a in sys.argv if a.startswith("--id=")), None)
    if ozel:
        ids = [k for k in ozel if k in boyut and k not in genis]
    ids = ids[:LIMIT]
    foto = defaultdict(list)
    for k in ids:
        foto[boyut[k]["foto_id"]].append(k)
    print(f"{app.LLM_MODEL}: {len(ids)} tabela, {len(foto)} kare, TEK TEK (ortak sunucu)", flush=True)
    t0, n, ardisik = time.time(), 0, [0]

    def tek(k, img):
        t = time.time()
        kirp = tm._kirp(img, boyut[k]["kutu"], genis=True)
        kirp.save(os.path.join(GENIS_KARE, f"{k}.jpg"), quality=85)
        r_ = tm._oku(kirp, easy=False, istem=tm.LLM_PROMPT_GENIS)
        return k, r_, time.time() - t

    import requests
    ps_url = os.getenv("OLLAMA_BASE_URL", "https://desktop-gsmrabl.taild17752.ts.net:11434/v1").rstrip("/")[:-3] + "/api/ps"

    def _sunucu_bos_mu():
        """Ortak sunucuda BAŞKA model yüklüyse (arkadaş kullanıyor) bekle: iki büyük model belleğe sığmaz,
        onunkini attırmayalım."""
        while True:
            try:
                yuklu = [m["name"] for m in requests.get(ps_url, timeout=15).json().get("models", [])]
            except Exception:
                yuklu = ["?"]
            baska = [m for m in yuklu if m != app.LLM_MODEL]
            if not baska:
                return
            print(f"  sunucuda başka model var {baska}: 5 dk bekleniyor", flush=True)
            time.sleep(300)

    with ThreadPoolExecutor(1) as ex:
        for i_f, (fid, ks) in enumerate(foto.items()):
            if i_f % 10 == 0:
                _sunucu_bos_mu()
            try:
                img = tm._foto_indir(fid)
            except Exception as e:
                print("  indirme hatası", fid, str(e)[:80], flush=True)
                continue
            if img is None:
                continue
            for f in as_completed([ex.submit(tek, k, img) for k in ks]):
                n += 1
                try:
                    k, r_, sure = f.result()
                    genis[k] = {"metin": r_["metin"], "isletme_adi": r_.get("isletme_adi", ""),
                                "model": app.LLM_MODEL, "kare": os.path.relpath(os.path.join(GENIS_KARE, f"{k}.jpg"), _KOKIN)}
                    ardisik[0] = 0
                    if sure > 150:
                        _yaz_json(GENIS_YOL, genis)
                        sys.exit(f"Yanıt {sure:.0f} sn (sunucu yoğun): DURDU, sonra kaldığı yerden devam eder.")
                except SystemExit:
                    raise
                except Exception as e:
                    ardisik[0] += 1
                    print("  okuma hatası:", str(e)[:100], flush=True)
                    if ardisik[0] >= 3:
                        _yaz_json(GENIS_YOL, genis)
                        sys.exit("Art arda 3 hata: sunucuyu yormamak için DURDU.")
                if n % 20 == 0:
                    _yaz_json(GENIS_YOL, genis)
                    print(f"  {n}/{len(ids)} · {(time.time() - t0) / n:.1f} sn/tabela", flush=True)
    _yaz_json(GENIS_YOL, genis)
    print("bitti", len(genis))


def _yaz_json(yol, veri):
    with open(yol + ".tmp", "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=0)
    os.replace(yol + ".tmp", yol)


def _veri():
    db = sqlite3.connect(DB_YOL)
    db.row_factory = sqlite3.Row
    rows = [dict(r) for r in db.execute(
        "select id, tur, tabela_metin, tabela_isletme_adi, lat, lon, mahalle, sokak, tam_adres, kapi_no, "
        "uavt_kodu, ada, parsel, tabela_alan_m2, tabela_kare, mapillary_url, google_url "
        "from nesneler where tur in ('magaza_tabelasi','reklam_tabelasi')")]
    yeni = _json(YENI_OKUMA_YOL)                       # ilk okumada boş çıkan tabelaların Qwen okuması
    genis = _json(GENIS_YOL)                           # geniş kırpıntıyla yeniden okuma (kesik tabela)
    for r in rows:
        r["metin_kaynak"] = "envanter" if (r["tabela_metin"] or "").strip() else ""
        y = yeni.get(str(r["id"])) or {}
        if not r["metin_kaynak"] and (y.get("metin") or "").strip():
            r.update(tabela_metin=y["metin"], tabela_isletme_adi=y.get("isletme_adi") or "",
                     metin_kaynak="yeniden:" + y.get("model", ""))
        g = genis.get(str(r["id"]))
        if g:
            secim = genis_sec(r["tabela_metin"], g.get("metin", ""))
            if secim == "yeni":
                r.update(tabela_metin=g["metin"], tabela_isletme_adi=g.get("isletme_adi") or r["tabela_isletme_adi"],
                         metin_kaynak="genis:" + g.get("model", ""), tabela_kare=g.get("kare") or r["tabela_kare"])
            elif secim == "farkli":
                r["metin_kaynak"] = (r["metin_kaynak"] or "") + "|genis_farkli"
    return rows


def _json(yol):
    if os.path.exists(yol):
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    return {}


def oku():
    """İlk okumada metin çıkmayan tabelaları görüntü modeliyle (app.py: Qwen3-VL) yeniden oku."""
    os.environ.setdefault("LLM_SAGLAYICI", "ollama")
    from PIL import Image
    import app
    import tabela_metin
    tm, yeni = _json(TM_YOL), _json(YENI_OKUMA_YOL)
    isler = [(k, v["kare"]) for k, v in tm.items()
             if not (v.get("metin") or "").strip() and v.get("kare")
             and os.path.exists(os.path.join(_KOKIN, v["kare"])) and k not in yeni]
    if LIMIT:
        isler = isler[:LIMIT]
    print(f"{app.LLM_MODEL}: {len(isler)} tabela yeniden okunacak, {ESZAMANLI} eşzamanlı", flush=True)
    t0, hata = time.time(), 0

    def tek(k, kare):
        with Image.open(os.path.join(_KOKIN, kare)) as im:
            return k, tabela_metin._oku(im.convert("RGB"), easy=False)

    with ThreadPoolExecutor(ESZAMANLI) as ex:
        for n, f in enumerate(as_completed([ex.submit(tek, *i) for i in isler]), 1):
            try:
                k, r = f.result()
                yeni[k] = {"metin": r["metin"], "isletme_adi": r.get("isletme_adi", ""), "model": app.LLM_MODEL}
            except Exception:
                hata += 1
            if n % 25 == 0 or n == len(isler):
                tmp = YENI_OKUMA_YOL + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fo:
                    json.dump(yeni, fo, ensure_ascii=False, indent=0)
                os.replace(tmp, YENI_OKUMA_YOL)
                okunan = sum(1 for v in yeni.values() if (v.get("metin") or "").strip())
                print(f"  {n}/{len(isler)} · okunan {okunan} · {(time.time() - t0) / n:.1f} sn · hata {hata}",
                      flush=True)


def _oku_onbellek():
    if os.path.exists(ONBELLEK):
        with open(ONBELLEK, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _yaz_onbellek(d):
    tmp = ONBELLEK + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=0)
    os.replace(tmp, ONBELLEK)


def kural():
    v = [r for r in _veri() if (r["tabela_metin"] or "").strip()]
    say, cakisma = Counter(), 0
    for r in v:
        t, es = kural_karar(r["tabela_metin"], r["tabela_isletme_adi"])
        say[t or ("cakisma" if es else "eslesmedi")] += 1
    print(f"Metni olan tabela: {len(v)}")
    for t, n in say.most_common():
        print(f"  {TURLER.get(t, t):<32} {n:>5}")
    kalan = say["cakisma"] + say["eslesmedi"]
    print(f"Kuralla çözülen: {len(v) - kalan} (%{100 * (len(v) - kalan) / len(v):.0f}) · AI'ya gidecek: {kalan}")


AI_PROMPT = """Bir dükkân/reklam tabelasından okunmuş metin aşağıda. Bu tabela hangi tür işletmeye ait?
Yalnız şu kodlardan BİRİNİ seç:
{liste}
Kurallar:
- Yalnız bir marka/ürün/takım reklamıysa (içecek, Bursaspor vb.) marka_reklam. Belediye, park, cami, dernek, vakıf, parti, sokak adı, uyarı/yasak levhası kamu.
- "KİRALIK/SATILIK" yazıyorsa kiralik_bos.
- Kuyumcu, altın, pırlanta, mücevher -> kuyumcu (banka_finans DEĞİL). Büfe -> market (yemek büfesi değil, bakkal türü). Akaryakıt türünü SEN verme (yalnız marka listesiyle kural verir); "Shell Helix" gibi yağ reklamı akaryakıt değildir.
- Çöp kovası, çöp konteyneri, atık/giysi kumbarası, geri dönüşüm kutusu üzerindeki yazı -> atik_kumbara.
- Direğe/duvara asılmış kâğıt ilan veya afiş (konser, festival, etkinlik, bayram kutlaması, vefat/taziye, seçim,
  "eleman aranıyor", kayıp ilanı, özel ders/kurs kayıt ilanı) -> ilan_afis.
- Cadde kenarındaki numaralı reklam panosu / billboard / raket pano (belediye duyurusu, etkinlik, marka
  kampanyası) dükkân tabelası DEĞİLDİR -> ilan_afis. Direkte, çatıda ya da bina cephesini kaplayan bir işletme
  reklamı ("Pastanemize gelin", "… şubesi") -> reklam_panosu.
- BESAŞ, BUSKİ, BURULAŞ, BUSMEK, ET-BA, belediye kapalı pazarı / oyun durağı -> belediye_kurulus.
- WC/tuvalet, mescit, metro/Bursaray istasyonu, otobüs/tramvay durağı, yön/trafik levhası -> kamu.
- "X ELEKTRİK" dükkânı, beyaz eşya, bilgisayar, telefon -> telefon_elektronik. Sıhhi tesisat, boya, yalıtım, hortum, nalbur, elektrik malzemesi toptancısı -> hirdavat_yapi.
- "Et Market" -> kasap. Bisiklet, motosiklet -> oto_servis.
- "SGK anlaşmalı/izindeyiz", "müşteri hizmetleri", "açık/kapalı", "hoş geldiniz" gibi notlar tür belirtmez -> bilinmiyor.
- Simitçi, fırın, pastane, börekçi -> firin_pastane. Kırtasiye, fotokopi, kitapçı -> kirtasiye_kitap. Düğün/nikah salonu, organizasyon, oyun salonu, bilardo, internet kafe -> dugun_eglence. Spor salonu / gym / pilates -> spor_fitness. Çiçekçi, fidancılık -> cicek_bahce. Petshop, veteriner -> evcil_hayvan. Otel, pansiyon -> otel_konaklama. Kıraathane, kahvehane, çay evi, çayhane -> kahvehane. Gross / toptan depo -> toptan_gross. Fabrika, imalat, makine/metal/tekstil firması (perakende dükkân değilse) -> sanayi_imalat. Kargo, taksi durağı, fotoğrafçı, matbaa, nakliyat -> ofis_hizmet. Fatura ödeme noktası, para transferi, tasarruf finansman (Fuzul, Birevim, Sinpaş YTS) -> banka_finans. Tel örgü / çit -> hirdavat_yapi. Oto kuaför (araç bakımı) -> oto_servis. Sürücü kursu, kolej, kreş -> egitim_kurs.
- diger_dukkan YALNIZ türü AÇIKÇA belli olup listede olmayan dükkânlar içindir (iddaa bayii, tüpgaz bayii, tütün/tekel, AVM, toptancı, tuhafiye, hediyelik).
- Kampanya/indirim/fiyat yazısı, semt/şehir adı, tek başına marka ya da kişi/firma adı -> bilinmiyor. Apartman, site, blok adı -> kamu.
- Tabelada birden çok iş varsa ana işi seç. "GSM", "Tel", telefon numarası tür belirtmez.
- Ad tek başına türü belli etmiyorsa bilinmiyor (TAHMİN ETME, uydurma).
- Aynı tabelada ADI VE İŞİ FARKLI ikinci bir işletme varsa (ör. "SİMİTÇİ AYHAN" yanında "DİŞ HEKİMİ Cemile M."
  ya da "AVUKAT ..." levhası), ana işletmeyi tur'a, ötekileri ek listesine yaz. Aynı dükkânın sattığı ürünler
  (simit, poğaça, "pasta & cafe", "market & kasap") AYRI işletme DEĞİLDİR; o zaman ek boş liste.
Sadece JSON dön: {{"tur": "<kod>", "alt_tur": "kısa açıklama ya da boş", "guven": 0.0-1.0,
"ek": [{{"ad": "ikinci işletmenin adı", "tur": "<kod>"}}]}}

İşletme adı: {ad}
Tabela metni: {metin}"""


def _ai_sor(metin, ad):
    import requests
    import app
    liste = "\n".join(f"- {k}: {v}" for k, v in TURLER.items())
    govde = {"model": MODEL, "temperature": 0, "max_tokens": 8000 if "qwen3" in MODEL else 300,
             "messages": [{"role": "user", "content": AI_PROMPT.format(liste=liste, ad=ad or "-", metin=metin)}]}
    url = os.getenv("OLLAMA_BASE_URL", "https://desktop-gsmrabl.taild17752.ts.net:11434/v1").rstrip("/")
    for deneme in range(3):
        try:
            r = requests.post(url + "/chat/completions", json=govde, timeout=180)
            r.raise_for_status()
            c = app._guvenli_json_ayristir(r.json()["choices"][0]["message"].get("content") or "")
            tur = c.get("tur") if c.get("tur") in TURLER else "bilinmiyor"
            try:
                guven = max(0.0, min(1.0, float(c.get("guven", 0))))
            except (TypeError, ValueError):
                guven = 0.0
            ek = [{"ad": str(e.get("ad") or "")[:60], "tur": e["tur"]} for e in (c.get("ek") or [])
                  if isinstance(e, dict) and e.get("tur") in TURLER and e["tur"] not in DUKKAN_DEGIL
                  and e["tur"] != tur][:3]
            return {"tur": tur, "alt_tur": str(c.get("alt_tur") or "")[:80], "guven": guven, "ek": ek}
        except Exception:
            if deneme == 2:
                raise
            time.sleep(3)


def ai():
    os.environ.setdefault("LLM_SAGLAYICI", "ollama")
    ob = _oku_onbellek()
    isler = []
    for r in _veri():
        if not (r["tabela_metin"] or "").strip():
            continue
        t, _ = kural_karar(r["tabela_metin"], r["tabela_isletme_adi"])
        anahtar = str(r["id"])
        o = ob.get(anahtar) or {}
        if YENIDEN_TUR:                              # yalnız belirli türe düşmüş eski cevapları yeniden sor
            if t is None and o.get("tur") == YENIDEN_TUR and o.get("istem") != ISTEM_SURUM:
                isler.append(r)
            continue
        genis_yeni = r.get("metin_kaynak", "").startswith("genis") and o.get("metin_kaynak") != "genis"
        if t is None and (o.get("model") != MODEL or o.get("istem") != ISTEM_SURUM or genis_yeni):
            isler.append(r)
    if LIMIT:
        isler = isler[:LIMIT]
    print(f"{MODEL}: {len(isler)} metin sorusu, {ESZAMANLI} eşzamanlı", flush=True)
    t0, hata = time.time(), 0

    def tek(r):
        return r, _ai_sor(r["tabela_metin"], r["tabela_isletme_adi"])

    with ThreadPoolExecutor(ESZAMANLI) as ex:
        for n, f in enumerate(as_completed([ex.submit(tek, r) for r in isler]), 1):
            try:
                r, c = f.result()
                ob[str(r["id"])] = {**c, "model": MODEL, "istem": ISTEM_SURUM,
                                    "metin_kaynak": r.get("metin_kaynak", "").split(":")[0]}
            except Exception:
                hata += 1
            if n % 25 == 0 or n == len(isler):
                _yaz_onbellek(ob)
                print(f"  {n}/{len(isler)} · {(time.time() - t0) / n:.1f} sn/soru · hata {hata}", flush=True)
    _yaz_onbellek(ob)


def _mesafe(a, b):
    k = math.cos(math.radians((a["lat"] + b["lat"]) / 2))
    return math.hypot((a["lat"] - b["lat"]) * 111320, (a["lon"] - b["lon"]) * 111320 * k)


_GENEL = {"ve", "&", "-", "/", "pazari", "pazar", "bolumu", "merkezi", "hizmetleri", "urunleri", "satis", "satisi",
          "magazasi", "evi", "salonu", "teknik", "cesitleri", "tarama", "cikti", "ltd", "sti", "tic"}
_KURAL_KELIME = {w for ks in KURALLAR.values() for k in ks for w in k.split()}


def _ek_gecerli(e, r):
    """Aynı tabelada ikinci işletme: adı tabela metninde gerçekten geçmeli (uydurma değil) ve yalnız
    "KUAFOR", "Fotokopi", "RESTAURANT" gibi ürün/hizmet sözcüğü olmamalı (o zaman aynı dükkândır)."""
    ad = re.sub(r"[^a-z0-9 ]", " ", _norm(e.get("ad")))
    metin = re.sub(r"[^a-z0-9 ]", " ", _norm(f"{r['tabela_metin']} {r['tabela_isletme_adi']}"))
    kel = [w for w in ad.split() if len(w) > 1]
    if not kel or sum(w in metin for w in kel) < max(1, len(kel) - 1):
        return False
    ozel = [w for w in kel if w not in _GENEL and not any(w.startswith(k) for k in _KURAL_KELIME if len(k) > 2)]
    return bool(ozel)


def _sinif():
    """Her tabela -> (tür, kaynak, güven, alt_tür)."""
    ob = _oku_onbellek()
    out = []
    for r in _veri():
        if not (r["tabela_metin"] or "").strip():
            continue
        t, es = kural_karar(r["tabela_metin"], r["tabela_isletme_adi"])
        if t:
            r.update(isletme_tur=t, tur_kaynak="kural", tur_guven=0.9, alt_tur="")
        elif str(r["id"]) in ob:
            c = ob[str(r["id"])]
            tur = c["tur"]
            # AI kendi gerekçesinde emin olmadığını söylüyorsa "diğer dükkân" değil "bilinmiyor"
            if tur == "diger_dukkan" and re.search(r"belirsiz|muhtemelen|bilinmiyor|tahmin", c.get("alt_tur", ""), re.I):
                tur = "bilinmiyor"
            # Gemma bazen açıklamaya "simitçi" yazıp yanlış kod seçiyor: açıklama kuralla net bir dükkân
            # türüne denk geliyor, bu tür tabela metninde de eşleşmişse ve AI'nın kodu eşleşmemişse açıklamaya uy
            t_alt = kural_karar(c.get("alt_tur", ""), "")[0]
            if t_alt and t_alt in es and tur not in es and t_alt not in DUKKAN_DEGIL:
                tur = t_alt
            r.update(isletme_tur=tur, tur_kaynak="ai:" + c.get("model", ""), tur_guven=c["guven"],
                     alt_tur=c.get("alt_tur", ""))
            # tek tabelada iki ayrı işletme (dükkân + diş hekimi levhası): her ek için ayrı kayıt
            for n, e in enumerate([e for e in c.get("ek") or [] if _ek_gecerli(e, r)], 2):
                out.append({**r, "id": f"{r['id']}#{n}", "tabela_isletme_adi": e["ad"], "isletme_tur": e["tur"],
                            "alt_tur": "aynı tabelada ikinci işletme"})
        else:
            r.update(isletme_tur="bilinmiyor", tur_kaynak="sorulmadi", tur_guven=0.0, alt_tur="")
        out.append(r)
    return out


def birlestir(tabelalar):
    """Aynı dükkânın tabelaları: <=10 m ve (aynı UAVT | ad benzer | aynı dükkân türü)."""
    ust = list(range(len(tabelalar)))

    def bul(i):
        while ust[i] != i:
            ust[i] = ust[ust[i]]
            i = ust[i]
        return i

    hucre = defaultdict(list)                         # ~11 m'lik ızgara ile komşu arama
    for i, r in enumerate(tabelalar):
        hucre[(round(r["lat"] / 1e-4), round(r["lon"] / 1e-4))].append(i)
    for i, a in enumerate(tabelalar):
        hy, hx = round(a["lat"] / 1e-4), round(a["lon"] / 1e-4)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for j in hucre.get((hy + dy, hx + dx), []):
                    if j <= i:
                        continue
                    b = tabelalar[j]
                    if _mesafe(a, b) > BIRLESTIR_M:
                        continue
                    ad_a, ad_b = _norm(a["tabela_isletme_adi"]), _norm(b["tabela_isletme_adi"])
                    ayni_uavt = a["uavt_kodu"] and a["uavt_kodu"] == b["uavt_kodu"]
                    ad_benzer = ad_a and ad_b and difflib.SequenceMatcher(None, ad_a, ad_b).ratio() >= AD_BENZERLIK
                    ayni_tur = (a["isletme_tur"] == b["isletme_tur"] and a["isletme_tur"] not in DUKKAN_DEGIL
                                and a["isletme_tur"] != "diger_dukkan")
                    if ad_benzer or (ayni_uavt and ayni_tur) or (ayni_tur and not (ad_a and ad_b)):
                        ust[bul(i)] = bul(j)
    gruplar = defaultdict(list)
    for i, r in enumerate(tabelalar):
        gruplar[bul(i)].append(r)
    return list(gruplar.values())


def _isletme(g):
    turler = Counter(r["isletme_tur"] for r in g if r["isletme_tur"] not in ("bilinmiyor",))
    tur = turler.most_common(1)[0][0] if turler else "bilinmiyor"
    adlar = Counter((r["tabela_isletme_adi"] or "").strip() for r in g if (r["tabela_isletme_adi"] or "").strip())
    ad = max(adlar, key=lambda a: (adlar[a], len(a))) if adlar else ""
    adresli = [r for r in g if r["tam_adres"]]
    ana = adresli[0] if adresli else g[0]
    guven = max((r["tur_guven"] for r in g if r["isletme_tur"] == tur), default=0.0)
    return {
        "ad": ad, "tur": tur, "tur_ad": TURLER[tur],
        "alt_tur": next((r["alt_tur"] for r in g if r["alt_tur"]), ""),
        "tur_kaynak": ",".join(sorted({r["tur_kaynak"].split(":")[0] for r in g})),
        "tur_guven": round(guven, 2),
        "mahalle": ana["mahalle"] or "", "sokak": ana["sokak"] or "", "tam_adres": ana["tam_adres"] or "",
        "kapi_no": ana["kapi_no"] or "", "uavt_kodu": ana["uavt_kodu"] or "",
        "ada": ana["ada"] or "", "parsel": ana["parsel"] or "",
        "lat": round(sum(r["lat"] for r in g) / len(g), 7), "lon": round(sum(r["lon"] for r in g) / len(g), 7),
        "tabela_sayisi": len(g), "tabela_idler": ",".join(str(r["id"]) for r in g),
        "metin_kaynak": ",".join(sorted({r["metin_kaynak"].split(":")[0] for r in g})),
        "tabela_metni": " / ".join(dict.fromkeys((r["tabela_metin"] or "").replace("\n", " ")[:120] for r in g)),
        "kanit_kare": ana["tabela_kare"] or "", "mapillary_url": ana["mapillary_url"] or "",
        "google_url": ana["google_url"] or "",
    }


def cikti():
    import csv
    tabelalar = _sinif()
    say_t = Counter(r["isletme_tur"] for r in tabelalar)
    dukkan = [r for r in tabelalar if r["isletme_tur"] not in DUKKAN_DEGIL]
    belirsiz = [r for r in tabelalar if r["isletme_tur"] == "bilinmiyor"]
    # bilinmiyor da birleştirilir: aynı yerde türü belli tabela varsa ondan tür alır
    isletmeler = [_isletme(g) for g in birlestir(dukkan + belirsiz)]
    isletmeler = [i for i in isletmeler if i["tur"] not in DUKKAN_DEGIL or i["ad"]]
    isletmeler.sort(key=lambda i: (i["mahalle"], i["tur"], i["ad"]))
    alanlar = list(isletmeler[0].keys())

    with open(CSV_YOL, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=alanlar)
        w.writeheader()
        w.writerows(isletmeler)
    with open(GEOJSON_YOL, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [i["lon"], i["lat"]]},
             "properties": i} for i in isletmeler]}, f, ensure_ascii=False)

    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "İşletmeler"
    ws.append(alanlar)
    for i in isletmeler:
        ws.append([i[a] for a in alanlar])
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    oz = wb.create_sheet("Mahalle özeti")
    turler = [t for t in TURLER if t not in DUKKAN_DEGIL] + ["bilinmiyor"]
    oz.append(["mahalle", "toplam"] + [TURLER[t] for t in turler])
    mah = defaultdict(Counter)
    for i in isletmeler:
        mah[i["mahalle"] or "(adres yok)"][i["tur"]] += 1
    for m in sorted(mah):
        oz.append([m, sum(mah[m].values())] + [mah[m][t] for t in turler])
    for c in oz[1]:
        c.font = Font(bold=True)
    oz.freeze_panes = "B2"
    wb.save(XLSX_YOL)

    print(f"Tabela (metinli): {len(tabelalar)}  ->  işletme: {len(isletmeler)}")
    print("Tabela türleri:", ", ".join(f"{TURLER[t]} {n}" for t, n in say_t.most_common()))
    print("İşletme türleri:", ", ".join(f"{TURLER[t]} {n}" for t, n in Counter(i["tur"] for i in isletmeler).most_common()))
    print(f"Çıktı: {os.path.basename(XLSX_YOL)}, {os.path.basename(CSV_YOL)}, {os.path.basename(GEOJSON_YOL)}")


if __name__ == "__main__":
    adim = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else "kural"
    if adim == "hepsi":
        ai()
        cikti()
    else:
        {"kural": kural, "oku": oku, "ai": ai, "cikti": cikti, "genis": genis_oku}[adim]()
