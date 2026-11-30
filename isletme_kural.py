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

__all__ = ['TURLER', 'DUKKAN_DEGIL', 'ONCELIKLI', 'RISKLI_TURLER', 'KURALLAR', '_TR', '_norm', 'TAM_KELIME', '_kalip', '_DESEN', 'kural_tur', '_AK', '_AK_MARKA', '_AK_SOZ', '_AK_ZAYIF', '_AK_GUCLU_SOZ', 'akaryakit_mi', '_BK', '_BK_MARKA', '_BK_IZIN', '_BK_ATM', '_BK_GENEL', '_BK_ODEME', '_BK_TASARRUF', '_BK_KEFALET', 'banka_karar', 'BANKA_DEGIL', 'banka_degil', 'riskli_kanit', 'BELEDIYE_KURULUS', 'kural_karar', 'tur_karar', 'ZAYIF', 'SINIR_VAKALARI', 'BAGLAM', 'BUYUK_AVM', 'KURAL_KIMLIK', '_eslesmeler', 'TUR_ESLEME', 'YALNIZ_AD']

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
    "zuccaciye": "Züccaciye / mutfak-sofra",           # 2026-11-26 kullanıcı: hırdavat/mobilyadan ayrı tür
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
               "tekel", "sarkuteri market", "hipermarket", "supermarket", "bufe", "bufesi",
               # 2026-11-27 kullanıcı kararı (2026-11-26) + 5 göz + 2 altın-set örneği: mahalle AVM'si = market.
               # Büyük AVM'ler BUYUK_AVM listesinden diger_dukkan olur (liste kullanıcı onayıyla doldurulur).
               "avm", "alisveris merkezi"],
    "firin_pastane": ["firin", "ekmek", "pastane", "pasta", "unlu mamul", "simit", "borek", "baklava",
                      "tatli", "patisserie", "bakery"],
    "kasap": ["kasap", "et urunleri", "sarkuteri", "tavuk", "pilic", "et mangal", "et market", "et dunyasi",
              "et ve pilic", "et pilic"],             # 2026-11-27: bileşik ifade "market"i yutar (Uğur Et ve Piliç Market)
    "manav": ["manav", "kuruyemis", "meyve", "sebze", "aktar"],
    "yeme_icme": ["cafe", "kafe", "kahve", "coffee", "restoran", "restaurant", "lokanta", "doner",
                  "kebap", "kebab", "pide", "lahmacun", "cigkofte", "cig kofte", "kofte", "burger",
                  "pizza", "tost", "corba", "iskender", "durum", "nargile",
                  "balikci", "balik", "mantı", "manti", "ev yemekleri", "kokorec", "waffle", "dondurma"],
    "kuafor_guzellik": ["kuafor", "kuaforu", "berber", "barber", "guzellik", "hair", "beauty",
                        "nail", "makyaj", "parfum", "kozmetik", "epilasyon", "lazer epilasyon", "sac tasarim"],
    "eczane": ["eczane", "eczanesi", "pharmacy"],
    "saglik": ["klinik", "poliklinik", "hastane", "dis hekimi", "agiz ve dis", "optik", "gozluk",
               "tip merkezi", "fizik tedavi", "laboratuvar", "doktor", "dr.", "psikolog",
               "diyetisyen", "isitme"],
    "giyim": ["giyim", "butik", "boutique", "moda", "tekstil", "konfeksiyon", "gelinlik", "abiye",
              "tesettur", "esarp", "sal", "aksesuar", "terzi", "ic giyim", "corap", "jean"],
    "ayakkabi_canta": ["ayakkabi", "canta", "kundura", "deri"],
    "telefon_elektronik": ["telefon", "cep telefonu", "iletisim", "elektronik", "bilgisayar", "teknoloji",
                           "turkcell", "vodafone", "turk telekom", "uydu", "kamera", "elektrik",
                           "cep hastanesi"],   # 2026-11-27: telefon tamircisi (2 nüfus kaydı + göz); "hastane"yi yutar
    "mobilya_ev": ["ev market", "mobilya", "yatak", "baza", "perde", "hali", "kilim", "ev tekstili",
                   "dekorasyon", "avize", "aydinlatma", "koltuk", "mutfak", "dugun paket", "ceyiz",
                   "beyaz esya", "arcelik", "beko", "profilo"],   # 2026-11-26 kullanıcı: Arçelik/beyaz eşya mobilya_ev (2026-11-27: aynı gruptaki beyaz eşya markaları)
    # 2026-11-26 kullanıcı: züccaciye ayrı tür (önceden mobilya_ev). Dar tutuldu: "mutfak"/"tabak" tek başına mobilya/yeme
    # ile karışır; ad "LADY MATMAZEL HOME" gibi anahtar sözcüksüzse kural bulmaz, insan/etiket karar verir.
    "zuccaciye": ["zuccaciye", "porselen", "mutfak gerec", "sofra takim", "ev gerecleri"],
    "hirdavat_yapi": ["kapi elemanlari", "yangin sondurme", "yapi market", "isi market", "isitma", "sogutma", "isi sistem",   # 2026-11-27: bileşik + kullanıcı (ısıtma-soğutma)
                      "hirdavat", "nalbur", "insaat", "yapi", "boya", "tesisat", "elektrik malzeme", "cam",
                      "aluminyum", "pvc", "seramik", "banyo", "kapi", "parke", "kombi", "dogalgaz", "tel orgu", "tel cit", "cit sistem", "asansor",
                      "mermer", "demir", "kaynak", "matbaa"],
    "oto_servis": ["oto elektrik", "oto aksesuar",   # 2026-11-27 bileşik: "oto elektrik" 3 nüfus + 1 altın-set örneği
                   "oto", "otomotiv", "otomotif", "yedek parca", "aku", "lastik", "rot balans", "kaporta",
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
    "ofis_hizmet": ["metro turizm", "avukat", "hukuk", "muhasebe", "mali musavir", "noter", "sigorta", "danismanlik",
                    "reklam", "ajans", "fotograf", "kargo", "kuru temizleme", "temizlik", "nakliyat",
                    "seyahat", "turizm", "matbaa", "foto", "taksi", "oyuncak", "davetiye",
                    "tamir", "anahtar", "saat"],
    "kahvehane": ["kiraathane", "kiraathanesi", "kahvehane", "kahvehanesi", "cay evi", "cayhane", "cay ocagi",
                  "kahve"],                    # 2026-11-27 SINIR: "kahve" yeme_icme ile ortak -> tek başına BELİRSİZ
    "evcil_hayvan": ["petshop", "pet shop", "veteriner", "veterinerlik"],
    "otel_konaklama": ["otel", "oteli", "hotel", "hotels", "pansiyon", "apart otel"],
    "spor_fitness": ["spor salonu", "spor merkezi", "fitness", "gym", "pilates", "crossfit"],
    "cicek_bahce": ["cicekci", "cicekcilik", "fidancilik", "fidanlik", "peyzaj"],
    "kirtasiye_kitap": ["kirtasiye", "kirtasiyesi", "fotokopi", "copy", "kitap", "kitapci", "kitabevi",
                        "kitapevi", "kirtasiyecilik", "yayin dagitim", "dergi"],
    "dugun_eglence": ["dugun salon", "dugun saray", "nikah salonu", "organizasyon", "davet salonu", "balo", "kina", "eglence",
                      "oyun salonu", "playstation", "bilardo", "bowling", "sinema", "internet cafe", "net cafe"],
    "toptan_gross": ["ambalaj", "gross depo", "toptan depo"],                      # 2026-11-26 kullanıcı etiketi: Zirve/Mescioğlu Ambalaj
    "diger_dukkan": ["tobacco", "tutun"],          # avm -> market (2026-11-27, yukarıda); büyük AVM: BUYUK_AVM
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


# Kısa/çok anlamlı sözcükler YALNIZ tam kelime olarak eşleşir (cam≠cami, sal≠salon, bim≠bimbo).
TAM_KELIME = {"cam", "sal", "bim", "sok", "file", "aku", "deri", "saat", "kapi", "cami", "sokak", "tost",
              "hali", "dr.", "atm", "ptt", "eti", "altin", "yapi", "motor", "pasta", "boya", "moda",
              "hair", "nail", "jean", "copy", "otel", "kres", "bank", "durum", "kofte",
              "bp", "tp", "total", "lpg", "moil", "cop", "atik", "ilan", "kayip", "secim", "metro", "durak",
              "petrol", "gold", "taki", "wc", "lavabo", "foto", "taksi", "gym", "hotel", "balik", "ptn"}

# ---------------------------------------------------------------------------------------------------------------
# TÜR KARARI v2 (2026-11-27, Opus; kullanıcı: "kurallar düzgün, açıklanabilir, ölçülebilir olsun")
# ---------------------------------------------------------------------------------------------------------------
# EŞLEŞME: sözcük kelime başında aranır. Tek kelimelik KISA (<=5 harf) sözcük yalnız Türkçe çekim/yapım ekiyle
# devam edebilir (dönerci, kursu, okula) -> "cantav", "baza(a)ri", "balon", "otomatik", "kafes" eşleşmez.
# Her uzunlukta soyadı devamı engellenir (Demirkol, Demirsoy, Berberoğlu). En uzun eşleşme, içinde kalan kısa
# eşleşmeleri YUTAR (genel mekanizma): "yapi market" -> yalnız hirdavat_yapi ("market" sayılmaz), "et market" ->
# kasap, "oto elektrik" -> oto_servis, "internet cafe" -> dugun_eglence, "cep telefonu" -> telefon.
_EK = (r"(?:c[iu](?:s[iu]|l[iu]k|l[iu]g[iu]|g[iu]|l[ae]r[iu]?)?|s[iu]|l[ae]r(?:[iu]|[iu]m[iu]z|[iu]n)?|"
       r"[iu]m(?:[iu]z)?|[iu]n|[iu]|y[ae]|[dt][ae]n?|l[iu]k|l[iu]g[iu]|n[iu]n|[ae]|evi|san|mar)?")   # -san/-mar: firma eki (Otosan, Tatlımar)
_SOYAD = r"(?!oglu|ogul|soy(?![a-z])|kol(?![a-z]))"


def _kalip(k):
    if k in TAM_KELIME:
        return re.escape(k) + r"(?![a-z0-9])"
    if " " not in k and len(k) <= 5:
        return re.escape(k) + _SOYAD + _EK + r"(?![a-z0-9])"
    return re.escape(k) + _SOYAD


# Çok anlamlı (ZAYIF) sözcükler: tek başına türü belirler ama aynı katmandaki güçlü sözcüğe yenilir.
# Ölçüt: sözcük en az iki türde olağan anlamla geçiyor (market: yapı/et/tekno market; elektrik: telefon/hırdavat/oto;
# aksesuar: giyim/oto/telefon; kahve: kafe/kahvehane ...). Yeni zayıf sözcük = README "kural ekleme ölçütü".
ZAYIF = {"market", "elektrik", "servis", "aksesuar", "tekstil", "moda", "mutfak", "kaynak", "demir", "tamir",
         "anahtar", "saat", "foto", "kamera", "teknoloji", "iletisim", "organizasyon", "eglence", "egitim",
         "akademi", "sarkuteri", "tatli", "kahve", "gross", "tekel", "motor", "yapi", "cam", "deri", "taki",
         "gold", "altin", "durum", "kofte", "reklam", "turizm", "seyahat", "temizlik", "pasta", "sal", "kina"}
# Sınır vakaları: aynı sözcük iki türde; başka kanıt yoksa karar BELİRSİZ (doğrulama bekliyor). Kullanıcı karar
# verince buradan çıkarılıp tek türe yazılır ve regresyon testi eklenir.
SINIR_VAKALARI = {"kahve": ("yeme_icme", "kahvehane")}
# Bağlam türleri: yalnız hiçbir dükkân türü kanıtı yoksa karar verir (adres "caddesi", ürün reklamı "algida").
BAGLAM = {"kamu", "marka_reklam"}
# Yalnız ADDA sayılan sözcükler: metinde geçmesi dükkânın AVM İÇİNDE olduğunu gösterir, türünü değil (LiMiT, ŞIMARIK).
YALNIZ_AD = {"avm", "alisveris merkezi"}
# Büyük AVM'ler (diger_dukkan). Mahalle AVM'si = market (kullanıcı 2026-11-26). Ad kullanıcı onayıyla eklenir.
BUYUK_AVM = []
# Tür eşlemesi (kullanıcı kararı): sözcük listesi korunur, çıktı türü eşlenir. 2026-11-26 kullanıcı: züccaciye
# ŞİMDİLİK mobilya_ev (zuccaciye türü sözlükte duruyor, kullanılmıyor). Ayırmak için bu satırı silin + test güncelleyin.
TUR_ESLEME = {"zuccaciye": "mobilya_ev"}

_SOZ_DESEN = {(t, k): re.compile(r"(?<![a-z0-9])" + _kalip(k)) for t, ks in KURALLAR.items() for k in set(ks)}
_DESEN = {t: re.compile(r"(?<![a-z0-9])(" + "|".join(_kalip(k) for k in sorted(set(ks), key=len, reverse=True))
                        + r")")
          for t, ks in KURALLAR.items()}          # eski API (dışarıdan okunuyorsa); karar _eslesmeler'den


def _temiz(s):
    # telefon maskesi ve "GSM:/Tel:/Cep:" etiketleri dükkân türü değildir
    return _norm(re.sub(r"\[telefon\]|\b(?:gsm|tel|cep|fax|faks)\s*[:.]", " ", s or "", flags=re.I))


def _eslesmeler(metin):
    """-> [(tur, sozcuk, bas, son)] en uzun eşleşme içerdiği kısa eşleşmeleri yutmuş olarak."""
    m = _temiz(metin)
    es = [(t, k, x.start(), x.end()) for (t, k), d in _SOZ_DESEN.items() for x in d.finditer(m)]
    return [e for e in es if not any(o[2] <= e[2] and e[3] <= o[3] and (o[3] - o[2]) > (e[3] - e[2]) for o in es)]


def kural_tur(metin, ad):
    """Eşleşen türler kümesi (ad + metin, yutma sonrası). Karar için tur_karar() kullanın."""
    return {e[0] for e in _eslesmeler(ad)} | {e[0] for e in _eslesmeler(metin)}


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
    if (set(toks) & _BK_GENEL and "market" not in toks) or atm_var:   # "Tarım Kredi Kooperatif Market" banka değil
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


# ÖNCELİK TABLOSU (yukarıdan aşağı; ilk uyan karar verir). Her karar kural kimliği + gerekçe ile döner.
#  B1 belediye kuruluşu (ad)        B2 akaryakıt markası (ad)        B3 banka/ATM/tasarruf kesin (ad)
#  B4 belediye pano no (metin)      O1 öncelikli tür (kova/kiralık/ilan; ad ya da metin) — O1e: adda emlak + metinde
#     "kiralık/satılık" = emlak ofisi ilanı (kiralık boş dükkân değil)     O2 tasarruf finansman sözcüğü
#  L1 adda güçlü sözcük > L2 adda zayıf > L3 metinde güçlü > L4 metinde zayıf: en üst dolu katmanda tek tür ->
#     KESİN; birden çok tür -> alt katmanlardan YALNIZ birini destekleyen varsa o (eşitlik bozma), yoksa BELİRSİZ
#  C  yalnız bağlam türü (kamu / marka_reklam) tekse o      Y kanıt yok -> None (sonraki katman: cephe/görüntü)
# BELİRSİZ = kural çelişkisi: tur None, adaylar dolu. envanter_cikti görüntü tahminini YALNIZ adaylar içinden kabul
# eder; değilse kayıt "belirsiz" (doğrulama bekliyor) kalır.
KURAL_KIMLIK = {"B1": "belediye kuruluşu", "B2": "akaryakıt markası", "B3": "banka/ATM/tasarruf markası",
                "B4": "belediye pano numarası", "O1": "öncelikli tür (kova/kiralık/ilan)",
                "O1e": "emlak ofisi + kiralık/satılık ilanı", "O2": "tasarruf finansman sözcüğü",
                "L1": "adda güçlü sözcük", "L2": "adda zayıf sözcük", "L3": "metinde güçlü sözcük",
                "L4": "metinde zayıf sözcük", "AVM": "büyük AVM listesi", "C": "yalnız bağlam türü",
                "X": "çelişki (belirsiz)", "Y": "kanıt yok"}


def _karar(tur, durum, kural, kanit=(), adaylar=(), not_=""):
    k = [f"{t}:'{s}'({y},{g})" for t, s, y, g in kanit]
    return {"tur": tur, "durum": durum, "kural": kural, "adaylar": sorted(set(adaylar)),
            "kanit": [{"tur": t, "sozcuk": s, "yer": y, "guc": g} for t, s, y, g in kanit],
            "gerekce": f"{kural} {KURAL_KIMLIK.get(kural, '')}" + (f" [{'; '.join(k[:6])}]" if k else "")
                       + (f" {not_}" if not_ else "")}


def tur_karar(metin, ad):
    """Tür kararı v2 -> {tur, durum: kesin|belirsiz|yok, kural, adaylar, kanit, gerekce}. Saf fonksiyon."""
    adn = _norm(ad)
    if BELEDIYE_KURULUS.search(adn):
        return _karar("belediye_kurulus", "kesin", "B1")
    if akaryakit_mi(ad) in ("kesin", "marka_tek"):     # 'zayif' (po/tp/best/total...) adla akaryakıt SAYILMAZ -> aday
        return _karar("akaryakit", "kesin", "B2")
    bt, _alt, bg = banka_karar(ad)
    if bg == "kesin":
        return _karar(bt, "kesin", "B3", not_=f"alt={_alt}")
    kanit = []
    for yer, metin_ in (("ad", ad), ("metin", metin)):
        for t, k, _b, _s in _eslesmeler(metin_):
            if t == "akaryakit":                         # akaryakıt yalnız B2 (adla marka)
                continue
            if yer == "metin" and k in YALNIZ_AD:
                continue
            if yer == "metin" and any(x[0] == t and x[1] == k for x in kanit):
                continue                                 # metin çoğu zaman adı da içerir: aynı sözcük bir kez
            kanit.append((TUR_ESLEME.get(t, t), k, yer, "zayif" if k in ZAYIF else "guclu"))
    kanit = list(dict.fromkeys(kanit))
    turler = {x[0] for x in kanit}
    # Belediyenin numaralı reklam panoları ("172 YILDIRIM BELEDİYESİ ...") dükkân değil (2026-11-10 kullanıcı)
    nm = _norm(metin)
    if re.match(r"\d{3} (?![\d.])", nm) or re.search(r"belediyesi \d{3}\b|\b\d{3} (yildirim )?belediyesi", nm):
        return _karar("ilan_afis", "kesin", "B4", kanit, turler)
    for t in ONCELIKLI:                                  # kova/kiralık/ilan her şeyi geçersiz kılar (2026-11-10)
        if t in turler:
            if (t == "kiralik_bos" and not any(x[0] == t and x[2] == "ad" for x in kanit)
                    and any(x[0] == "emlak" and x[2] == "ad" for x in kanit)):
                return _karar("emlak", "kesin", "O1e", kanit, turler)
            return _karar(t, "kesin", "O1", kanit, turler)
    if "tasarruf_finansman" in turler:                   # "EV DE ALDIR, OTO DA. fuzul EV": sözcükler özgül (2026-11-25)
        return _karar("tasarruf_finansman", "kesin", "O2", kanit, turler)
    dk = [x for x in kanit if x[0] not in BAGLAM]
    katman = [("L1", "ad", "guclu"), ("L2", "ad", "zayif"), ("L3", "metin", "guclu"), ("L4", "metin", "zayif")]
    for i, (kid, yer, guc) in enumerate(katman):
        ust = {x[0] for x in dk if x[2] == yer and x[3] == guc}
        if not ust:
            continue
        if yer == "metin":                               # tabela metni komşu dükkânları da içerebilir: metin
            ust = {x[0] for x in dk if x[2] == "metin"}  # ancak TEK dükkân türü gösteriyorsa karar verir
            if len(ust) > 1:
                return _karar(None, "belirsiz", "X", kanit, ust)
        elif len(ust) > 1:                               # adda eşitlik: alt katmanlardan yalnız birini destekleyen
            alt = {x[0] for x in dk if (x[2], x[3]) in {(y, g) for _k, y, g in katman[i + 1:]}} & ust
            if len(alt) == 1:
                ust = alt
            else:
                return _karar(None, "belirsiz", "X", kanit, ust)
        t = next(iter(ust))
        if t == "market" and any(x[1] in ("avm", "alisveris merkezi") for x in dk) and any(
                _norm(b) in adn for b in BUYUK_AVM):
            return _karar("diger_dukkan", "kesin", "AVM", kanit, turler)
        return _karar(t, "kesin", kid, kanit, turler)
    bag = turler & BAGLAM
    if len(bag) == 1:
        return _karar(next(iter(bag)), "kesin", "C", kanit, turler)
    if bag:
        return _karar(None, "belirsiz", "X", kanit, bag)
    return _karar(None, "yok", "Y")


def kural_karar(metin, ad):
    """Eski API: -> (tur | None, eşleşen türler kümesi). BELİRSİZ ve kanıt yok -> None."""
    k = tur_karar(metin, ad)
    return (k["tur"] if k["durum"] == "kesin" else None), (set(k["adaylar"]) | {x["tur"] for x in k["kanit"]})


if __name__ == "__main__":                               # python isletme_kural.py "AD" ["TABELA METNİ"]
    import sys
    _k = tur_karar(sys.argv[2] if len(sys.argv) > 2 else sys.argv[1], sys.argv[1])
    print(json.dumps(_k, ensure_ascii=False, indent=1))
