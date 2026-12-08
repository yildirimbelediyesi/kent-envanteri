"""Ruhsat kıyaslama çekirdeği (2026-12-08, kullanıcı kararı + opus-uzman tasarım planı).

Amaç: envanterdeki dükkânlardan ruhsat anlık görüntüsünde karşılığı BULUNAMAYANLARI "doğrulanmalı" diye ayırmak.
İzole modüldür: canlı envantere (public.dukkanlar) YAZMAZ, kapılara/kurallara dokunmaz, ağa çıkmaz.
Saf hesap: girdi = dükkân listesi + ruhsat listesi (sözlük), çıktı = 5 liste. Veri toplama ayrı katmandır.

KVKK: ruhsat unvanı/ad_soyad yalnız bellekte kullanılır; çıktıya YALNIZ ruhsat_id ve puanlar yazılır
(karar_cikti: ad alanı içermez). Konumsuz ruhsat aday sayılmaz.

Listeler: eslesen, kayit_bulunamadi ("Ruhsat kaydı bulunamadı — doğrulanmalı"), kapali_ruhsat, belirsiz,
goruntude_bulunamadi (yalnız kapsama koridorundaki ruhsatlar; kapsam bilgisi verilmezse boş bırakılır).
"Ruhsatsız" sözcüğü kullanılmaz; hukuki tespit değildir.
"""
import math
import re

# ─── eşikler (yalnız bu modülde geçerli; mevcut hattın kural/eşik/tabanlarına dokunmaz) ───────────
ESLES_M = 30.0            # "eşleşti" için üst mesafe (ad/tür desteğiyle)
ARAMA_M = 75.0            # aday yarıçapı; "kayıt yok" demek için bu yarıçapta uygun SERBEST aday olmamalı
UZAK_AD_M = 150.0         # ad ≥ UZAK_AD_ESIK ise aynı mahallede bu yarıçapa kadar aday
UZAK_AD_ESIK = 0.92
# Ad eşikleri iki kademe (2026-12-08, sentetik dağılımdan seçildi; ölçü = ayırt edici kısım, JW+Levenshtein ortalaması):
#   ilgisiz iki ad (farklı kök, aynı sektör): p95 0,69  p99 0,77  | ≥0,80 olan %0,8 ; ≥0,65 olan %13
#   iki harf bozuk kopya:                      p1 0,60  p5 0,73   | <0,80 olan %10  ; <0,65 olan %1,4
AD_GUCLU = 0.80           # eşleşme için ad kanıtı (ilgisizlerin ~%1'i geçer)
AD_DESTEK = 0.65          # "kayıt bulunamadı"yı ENGELLEMEK için yeter (bozuk kopyaların ~%99'u geçer; temkinli taraf)
TAM_AD_ESIK = AD_GUCLU    # geriye uyum adı
SEKTOR_FARK_CARPAN = 0.70  # ayırt edici kısım aynı ama sektörler çelişiyorsa: hiçbir zaman "güçlü" değil, "destek" sınırında
GENEL_AD_PUAN = 0.65       # bir taraf yalnız sektör sözcüğü (ör. tabela "ECZANE") ve sektör örtüşüyor: destek, güçlü değil
ADAY_SINIR = 30
YUKSEK_PUAN = 0.80
BELIRSIZ_PUAN = 0.50
FARK_ESIK = 0.15
YAKIN_M = 15.0            # bu mesafede serbest aktif ruhsat varsa türü/adı ne olursa olsun "kayıt yok" denmez
BULUNAMADI_AD_ESIK = AD_DESTEK  # geriye uyum adı
ADSIZ_M = 30.0            # adsız (yalnız kişi adlı) ruhsat bu mesafede türü çelişse de "kayıt yok"u engeller: tek kimlik
                          # özelliği tür ve faaliyet→tür eşlemesi gürültülü (sentetik: tür hatası %20'de yanlış damga %7→%5)
UZAK_SAHIP_M = ESLES_M    # sahip dükkân aynı tür + YAKIN_M içindeyse, bu dükkâna bundan uzak ruhsat sahibine bırakılır

# ─── ad normalizasyonu ───────────────────────────────────────────────────────────────────────────
_TR = str.maketrans("çğıöşüâîû", "cgiosuaiu")
_YASAL = {"ltd", "limited", "sti", "san", "sanayi", "tic", "ticaret", "ve", "as", "anonim", "sirketi", "ins",
          "insaat", "paz", "pazarlama", "ith", "ihr", "hiz", "hizmetleri", "gida", "tekstil", "ve"}
# Sektör/genel sözcükler: bulanık tanınır (yazım hatalı "eczene" de atılsın diye)
SEKTOR = ("eczane", "market", "kuafor", "berber", "restoran", "kafe", "cafe", "firin", "kasap", "manav",
          "kirtasiye", "optik", "emlak", "gsm", "telefon", "oto", "lastik", "bakkal", "kebap", "pastane",
          "lokanta", "eczacilik", "sarkuteri", "bankasi", "banka", "sube", "subesi")


def norm(s):
    """Türkçe sadeleştirme: İ/I→i/ı doğru küçültülür, aksan atılır, noktalama atılır, tüzel ekler atılır."""
    s = (s or "").replace("İ", "i").replace("I", "ı").lower().translate(_TR)
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return " ".join(t for t in s.split() if t not in _YASAL)


def jaro_winkler(a, b):
    if a == b:
        return 1.0
    la, lb = len(a), len(b)
    if not la or not lb:
        return 0.0
    r = max(max(la, lb) // 2 - 1, 0)
    ma, mb = [False] * la, [False] * lb
    mt = 0
    for i in range(la):
        for j in range(max(0, i - r), min(lb, i + r + 1)):
            if not mb[j] and a[i] == b[j]:
                ma[i] = mb[j] = True
                mt += 1
                break
    if not mt:
        return 0.0
    t = k = 0
    for i in range(la):
        if ma[i]:
            while not mb[k]:
                k += 1
            if a[i] != b[k]:
                t += 1
            k += 1
    j = (mt / la + mt / lb + (mt - t / 2) / mt) / 3
    p = 0
    for x, y in zip(a[:4], b[:4]):
        if x != y:
            break
        p += 1
    return j + p * 0.1 * (1 - j)


_SEKTOR_KANON = {"cafe": "kafe", "eczacilik": "eczane", "lokanta": "restoran", "banka": "bankasi", "sube": "subesi",
                 "telefon": "gsm"}
_SEK_ON = {}


def _sektor(t):
    """Token sektör sözcüğüyse kanonik sektör adı (bulanık: 'eczene'→'eczane'), değilse None."""
    if t not in _SEK_ON:
        en, ev = (t, 1.0) if t in SEKTOR else (None, 0.0)   # kısa sektör sözcüğü (kafe, oto, gsm) tam eşleşmeyle
        if en is None and len(t) >= 5:
            for s in SEKTOR:
                # JW ≥0,90 ya da tek harf hatası (eczene, xuafor: JW 0,88-0,90 kalıyordu)
                v = 1.0 if t == s else max(jaro_winkler(t, s), 0.9 if _lev_uzaklik(t, s) <= 1 else 0.0)
                if v > ev:
                    en, ev = s, v
        _SEK_ON[t] = _SEKTOR_KANON.get(en, en) if ev >= 0.9 else None
    return _SEK_ON[t]


def _sektor_mu(t):
    return _sektor(t) is not None


def ozel(s):
    """Ayırt edici kısım: sektör sözcükleri bulanık tanınarak atılır. Hepsi atılırsa normlanmış ad döner."""
    n = norm(s)
    k = " ".join(t for t in n.split() if not _sektor_mu(t))
    return k or n


def _lev_uzaklik(a, b):
    p = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        c = [i]
        for j, y in enumerate(b, 1):
            c.append(min(p[j] + 1, c[j - 1] + 1, p[j - 1] + (x != y)))
        p = c
    return p[-1]


def _levenshtein_benzer(a, b):
    return 1.0 - _lev_uzaklik(a, b) / max(len(a), len(b), 1)


def _sozcuk_benzer(a, b):
    """JW tek başına kısa sözcüklerde ortak önekle şişer (yildiz/yilmaz 0,89); Levenshtein ile ortalanır."""
    if a == b:
        return 1.0
    return (jaro_winkler(a, b) + _levenshtein_benzer(a, b)) / 2


def _parcala(s):
    toks = norm(s).split()
    oz, sek = [], set()
    for t in toks:
        k = _sektor(t)
        if k:
            sek.add(k)
        else:
            oz.append(t)
    return oz, sek


def ad_puani(a, b):
    """0..1, AYIRT EDİCİ KISIM odaklı (2026-12-08 düzeltmesi). Tam ad JW'si kullanılmaz: ortak sektör sözcüğü ve tüzel
    ek, ilgisiz iki adı 0,7+'ya şişiriyordu. Kurallar:
      - iki tarafın ayırt edici sözcükleri hizalanır (kısa taraftaki her sözcük için en iyi karşılık, ortalama);
      - iki tarafın sektörleri belli ve ÇELİŞİYORSA puan SEKTOR_FARK_CARPAN ile kırpılır (YILDIZ MARKET ≠ YILDIZ EMLAK);
      - bir taraf yalnız sektör sözcüğüyse (tabela 'ECZANE'): sektör örtüşürse GENEL_AD_PUAN, örtüşmezse 0;
      - iki taraf da yalnız sektör sözcüğüyse tam ad kıyaslanır (ECZANE/ECZENE)."""
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    oa, sa = _parcala(a)
    ob, sb = _parcala(b)
    if not oa and not ob:
        return _sozcuk_benzer(na, nb)
    if not oa or not ob:
        return GENEL_AD_PUAN if (sa & sb) else 0.0
    kisa, uzun = (oa, ob) if len(oa) <= len(ob) else (ob, oa)
    p = sum(max(_sozcuk_benzer(x, y) for y in uzun) for x in kisa) / len(kisa)
    if sa and sb and not (sa & sb):
        p *= SEKTOR_FARK_CARPAN
    return p


# ─── konum ──────────────────────────────────────────────────────────────────────────────────────
def mesafe_m(lat1, lon1, lat2, lon2):
    k = math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot((lat1 - lat2) * 111320.0, (lon1 - lon2) * 111320.0 * k)


def konum_puani(m, ayni_parsel=False):
    """15 m ve altı 1; 75 m'de 0'a doğrusal; aynı parsel +0,2 (üst sınır 1)."""
    p = 1.0 if m <= 15 else max(0.0, 1.0 - (m - 15.0) / (ARAMA_M - 15.0))
    return min(1.0, p + (0.2 if ayni_parsel else 0.0))


def tur_puani(dukkan_tur, ruhsat_tur):
    """Aynı tür 1, aynı ana grup 0,5, çelişen 0; belirsiz/bilinmeyen None (puan dışı)."""
    if not dukkan_tur or dukkan_tur == "belirsiz" or not ruhsat_tur:
        return None
    if dukkan_tur == ruhsat_tur:
        return 1.0
    ga, gb = dukkan_tur.split("_")[0], ruhsat_tur.split("_")[0]
    return 0.5 if ga == gb else 0.0


def toplam_puan(konum, ad, tur, ad_var):
    """Ağırlıklar (varsayım, sentetik testle ayarlandı): ad varsa .45 konum/.35 ad/.20 tür; yalnız kişi adı varsa .6/.4.
    Tür belirsizse ağırlığı konum ve ada kayar (orantılı)."""
    if ad_var:
        w = {"k": 0.45, "a": 0.35, "t": 0.20}
    else:
        w = {"k": 0.60, "a": 0.0, "t": 0.40}
    if tur is None:
        w = {"k": w["k"], "a": w["a"], "t": 0.0}
    top = sum(w.values()) or 1.0
    v = w["k"] * konum + w["a"] * (ad or 0.0) + w["t"] * (tur or 0.0)
    return v / top


# ─── aday çıkarma + puan ────────────────────────────────────────────────────────────────────────
def adaylar(d, ruhsatlar):
    """d: dükkân sözlüğü (lat, lon, ad, tur, mahalle, parsel?). ruhsatlar: konumlu ruhsatlar (lat,lon,ruhsat_id,
    ad_adaylari[liste], tur, aktif, mahalle, parsel?). Konumsuz ruhsat aday olmaz."""
    out = []
    for r in ruhsatlar:
        if r.get("lat") is None or r.get("lon") is None:
            continue
        m = mesafe_m(d["lat"], d["lon"], r["lat"], r["lon"])
        if m > UZAK_AD_M:          # ad puanı pahalı: yarıçap dışındakiler için hiç hesaplanmaz
            continue
        adlar = [x for x in (r.get("ad_adaylari") or []) if x]
        ad = max((ad_puani(d.get("ad"), x) for x in adlar), default=0.0)
        if m <= ARAMA_M or (m <= UZAK_AD_M and ad >= UZAK_AD_ESIK and d.get("mahalle") and d.get("mahalle") == r.get("mahalle")):
            parsel = bool(d.get("parsel") and d.get("parsel") == r.get("parsel"))
            tur = tur_puani(d.get("tur"), r.get("tur"))
            puan = toplam_puan(konum_puani(m, parsel) if m <= ARAMA_M else 0.0, ad, tur, bool(adlar))
            out.append({"ruhsat_id": r["ruhsat_id"], "aktif": bool(r.get("aktif", True)), "mesafe_m": round(m, 1),
                        "ad_puani": round(ad, 3), "tur_puani": tur, "ayni_parsel": parsel, "toplam": round(puan, 3),
                        "ad_var": bool(adlar)})
    out.sort(key=lambda x: -x["toplam"])
    return out[:ADAY_SINIR]


def _uygun(a):
    """Bu ruhsat bu dükkânın kaydı OLABİLİR mi (temkinli: şüphede evet). 'Kayıt bulunamadı' yalnız serbest adayların
    HİÇBİRİ uygun değilse verilir. Tasarım planı: ARAMA_M içinde türü uygun ya da adı benzeyen; ek olarak çok yakın
    (YAKIN_M) her ruhsat (plan: 'konum yakın, ad farklı → belirsiz'), ADSIZ_M içindeki adsız ruhsat ve türü bilinmeyen
    ruhsat da engeller; ARAMA_M dışındaki aday yalnız adı benzerse."""
    if a["mesafe_m"] > ARAMA_M:
        return a["ad_puani"] >= AD_DESTEK
    if a["ad_puani"] >= AD_DESTEK or a["mesafe_m"] <= YAKIN_M:
        return True
    if not a["ad_var"] and a["mesafe_m"] <= ADSIZ_M:
        return True
    if a["tur_puani"] is None:
        return True
    return a["tur_puani"] >= 0.5


def _eslesme_kaniti(a):
    """Eşleşme için kimlik kanıtı: güçlü ad; ad yoksa (yalnız kişi adlı ruhsat) aynı tür + çok yakın konum."""
    if a["ad_puani"] >= AD_GUCLU:
        return True
    return (not a["ad_var"]) and (a["tur_puani"] or 0) >= 1.0 and a["mesafe_m"] <= YAKIN_M


def karar(d, aday):
    """Tek dükkân kararı. Dönen (liste_adi, neden, en_iyi_aday|None).
    Adaylar _bire_bir'den 'sahip' alanıyla gelir: 'ben' (bu dükkâna atandı), 'baska' (başka dükkâna, ondan daha güçlü
    bir çiftle atandı: bu dükkânın kaydı olamaz), None (serbest ya da çekişmeli). 'baska' adaylar bu dükkânın ne eşleşmesine
    ne de 'kayıt yok' engeline sayılır; komşu dükkânların kendi ruhsatları böylece 'kayıt yok'u boğmaz."""
    akt = [a for a in aday if a["aktif"]]
    pas = [a for a in aday if not a["aktif"]]
    serbest = [a for a in akt if a.get("sahip") != "baska"]
    kendi = next((a for a in serbest if a.get("sahip") == "ben"), None)
    en = kendi or (serbest[0] if serbest else None)
    if en:
        ikinci = max((a["toplam"] for a in serbest if a is not en), default=0.0)
        fark = en["toplam"] - ikinci
        if en["mesafe_m"] <= YAKIN_M and en["ad_var"] and en["ad_puani"] < 0.5:
            return "belirsiz", "konum yakın, ad farklı (el değiştirmiş ya da yan dükkân olabilir)", en
        if en["mesafe_m"] > ESLES_M:
            if en["ad_puani"] >= UZAK_AD_ESIK:
                return "belirsiz", "ad aynı, konum farklı (geocode hatası ya da taşınma olabilir)", en
        elif en is kendi and en["toplam"] >= YUKSEK_PUAN and fark >= FARK_ESIK and _eslesme_kaniti(en):
            return "eslesen", "puan yüksek, kimlik kanıtı var, ikinci adaydan ayrışıyor", en
    uygun = [a for a in serbest if _uygun(a)]
    if uygun:
        en_u = max(uygun, key=lambda a: a["toplam"])
        return "belirsiz", "olası ruhsat var ama eşleşme kanıtı yetersiz (orta puan / ad farklı / ikinci aday yakın)", en_u
    uygun_pas = [a for a in pas if _uygun(a)]
    if uygun_pas:
        return "kapali_ruhsat", "yalnız aktif olmayan uygun ruhsat var", uygun_pas[0]
    # "kayıt bulunamadı" için ÇOKLU koşul (hepsi gerekir)
    guvenilir = d.get("guven") == "Yüksek" and d.get("teyit") == "claude_gozle"
    tur_belli = d.get("tur") and d.get("tur") != "belirsiz"
    kanit = bool(d.get("kanit"))
    if guvenilir and tur_belli and kanit:
        return "kayit_bulunamadi", f"{int(ARAMA_M)} m içinde bu dükkâna uyabilecek serbest aktif ruhsat yok; doğrulanmalı", None
    return "belirsiz", "kayıt yok görünüyor ama güven/tür/kanıt koşulları eksik", None


def karsilastir(dukkanlar, ruhsatlar, kapsama_icinde=None):
    """5 liste üretir. Bire bir atama: yoğun kümelerde bir ruhsat id en iyi dükkâna kalır (Macar algoritması)."""
    sonuc = {k: [] for k in ("eslesen", "kayit_bulunamadi", "kapali_ruhsat", "belirsiz", "goruntude_bulunamadi")}
    ham = {}
    for d in dukkanlar:
        ham[d["id"]] = adaylar(d, ruhsatlar)
    _bire_bir(dukkanlar, ham)
    kullanilan = set()
    for d in dukkanlar:
        liste, neden, en = karar(d, ham[d["id"]])
        if en and liste == "eslesen":
            kullanilan.add(en["ruhsat_id"])
        sonuc[liste].append(_cikti(d, liste, neden, en))
    if kapsama_icinde is not None:
        for r in ruhsatlar:
            if r["ruhsat_id"] in kullanilan or not r.get("aktif", True) or r.get("lat") is None:
                continue
            if kapsama_icinde(r["lat"], r["lon"]):
                sonuc["goruntude_bulunamadi"].append({"ruhsat_id": r["ruhsat_id"], "lat": r["lat"], "lon": r["lon"]})
    return sonuc


def _bire_bir(dukkanlar, ham):
    """Aynı ruhsat birden çok dükkâna yazılmasın: bağlı bileşende en iyi toplam puanlı çift kalır (scipy yoksa açgözlü)."""
    cift = [(a["toplam"], d["id"], a["ruhsat_id"]) for d in dukkanlar for a in ham[d["id"]] if a["aktif"]]
    atanan = {}
    try:
        import numpy as np
        from scipy.optimize import linear_sum_assignment
        did = sorted({c[1] for c in cift})
        rid = sorted({c[2] for c in cift})
        if did and rid:
            di, ri = {x: i for i, x in enumerate(did)}, {x: i for i, x in enumerate(rid)}
            mat = np.zeros((len(did), len(rid)))
            for p, a, b in cift:
                mat[di[a], ri[b]] = max(mat[di[a], ri[b]], p)
            for i, j in zip(*linear_sum_assignment(-mat)):
                if mat[i, j] > 0:
                    atanan[did[i]] = rid[j]
    except ImportError:
        kul = set()
        for p, a, b in sorted(cift, reverse=True):
            if a not in atanan and b not in kul:
                atanan[a] = b
                kul.add(b)
    # Ruhsat → sahibi ve sahibin çifti. Bir aday bu dükkân için 'baska' (elenmiş) sayılır ANCAK sahip dükkân kimliğini
    # ADLA kanıtlamışsa (ad ≥ AD_GUCLU, ESLES_M içinde) ya da sahip aynı tür + YAKIN_M içindeyken bu dükkânla türü çelişiyor
    # ve adı benzemiyorsa; her iki durumda sahibin çifti bu dükkânınkinden güçlü olmalı. Bunun dışında konum+türle yapılmış
    # atama kimlik kanıtı değildir (adsız/unvanı farklı ruhsat yan dükkâna da atanabilir); o ruhsat 'çekişmeli' kalır ve
    # temkinli tarafa, yani 'kayıt yok'u engelleyen tarafa sayılır. (Sentetik ölçüm: konum+tür atamasını kesin saymak
    # yanlış damganın ana kaynağıydı.)
    sahip = {}
    cift_ = {(d_, a["ruhsat_id"]): a for d_, l in ham.items() for a in l if a["aktif"]}
    for d_, r_ in atanan.items():
        sahip[r_] = (d_, cift_.get((d_, r_)))
    for did_, adaylar_ in ham.items():
        for a in adaylar_:
            a["sahip"] = None
            if not a["aktif"] or a["ruhsat_id"] not in sahip:
                continue
            s_d, s_a = sahip[a["ruhsat_id"]]
            if s_d == did_:
                a["sahip"] = "ben"
            elif not s_a or s_a["toplam"] < a["toplam"]:
                continue
            elif s_a["ad_puani"] >= AD_GUCLU and s_a["mesafe_m"] <= ESLES_M:
                a["sahip"] = "baska"      # sahip adla kanıtlı
            elif (s_a["tur_puani"] == 1.0 and s_a["mesafe_m"] <= YAKIN_M
                  and a["ad_puani"] < AD_DESTEK and (a["tur_puani"] == 0.0 or a["mesafe_m"] > UZAK_SAHIP_M)):
                a["sahip"] = "baska"      # sahip tür+çok yakın konumla kanıtlı, bu dükkânla tür çelişiyor, ad da benzemiyor
        adaylar_.sort(key=lambda x: -x["toplam"])


def _cikti(d, liste, neden, en):
    """KVKK: ruhsat adı/unvanı YOK. Yalnız dükkân bilgisi + kanıt + ruhsat_id ve puanlar."""
    return {"dukkan_id": d["id"], "ad": d.get("ad"), "tur": d.get("tur"), "mahalle": d.get("mahalle"),
            "guven": d.get("guven"), "lat": d.get("lat"), "lon": d.get("lon"),
            "mapillary_url": d.get("mapillary_url"), "kanit": d.get("kanit"),
            "liste": liste, "karar_nedeni": neden,
            "ruhsat_id": en["ruhsat_id"] if en else None, "mesafe_m": en["mesafe_m"] if en else None,
            "ad_puani": en["ad_puani"] if en else None, "tur_puani": en["tur_puani"] if en else None,
            "toplam": en["toplam"] if en else None, "ayni_parsel": en["ayni_parsel"] if en else None}
