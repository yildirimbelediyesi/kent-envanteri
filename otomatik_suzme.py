# -*- coding: utf-8 -*-
#
# OTOMATİK SÜZME KATMANI (2026-11-30, Opus) — Claude göz kararı YOKKEN (ör. yeni çekim verisi) dükkân listesindeki
# asıl yükü azaltır: (A) aynı dükkânın farklı okunmuş/bölünmüş kayıtlarını birleştirme, (B) "dükkân mı" (sahte:
# reklam panosu, ilan, kiralık, okunamaz/kesik parça) puanı ve üç bant: otomatik kabul / şüpheli (gözle bakılır) /
# otomatik ret. Claude göz kararı KALDIRILMADI; bu katman onun yerine değil, onun olmadığı yerde çalışır.
#
# NE ZAMAN DEVREYE GİRER: varsayılan KAPALI (gölge). Yalnız `OTOMATIK_SUZME=1` ortam değişkeni ya da komut satırında
# `--otomatik-suzme` varsa VE model dosyası (_modeller/otomatik_suzme/model.json) varsa. Model yoksa ya da bozuksa
# uyarı basar ve kayıtlara dokunmaz (hat kırılmaz). Kapalıyken dukkan_tekil çıktısı bayt bayt aynıdır.
# CLAUDE / İNSAN KARARINA SAYGI: Claude'un onayladığı/düzelttiği (onay) ya da claude_tur'da göz kaydı olan ya da
# claude_karar'da kararı olan kayıt OTOMATİK RET ALMAZ; __ayri__ (açık ayrı) kararı olan kümeler birleşmez; adı
# Claude'dan gelen iki kayıt yalnız etkin adları aynıysa birleşir (tekil'in mevcut kuralı).
# MODEL: "Claude'u damıtma" modelidir — etiketler Claude'un kararlarından gelir (bkz. otomatik_suzme_egit.py). Model
# JSON'dur (lojistik regresyon katsayıları + ölçekleme), çalışma anında yalnız standart kütüphane gerekir; her
# kararın açıklaması (en çok katkı veren öznitelikler) kayda yazılır.
#   python otomatik_suzme_egit.py egit         -> model.json (yeniden üretim, sabit tohum)
#   python otomatik_suzme_egit.py degerlendir  -> _egitim/otomatik_suzme_rapor.{json,md} + denetim örneği
#   OTOMATIK_SUZME=1 python dukkan_oku.py tekil   (ya da: python dukkan_oku.py tekil --otomatik-suzme)
import difflib
import json
import math
import os
import re
import sys

KOK = os.path.dirname(os.path.abspath(__file__))
MODEL_KL = os.path.join(KOK, "_modeller", "otomatik_suzme")
MODEL_YOL = os.path.join(MODEL_KL, "model.json")
SURUM = 1
# K1 (kullanıcı kararı, 2026-12-01): model.json SİLİNMEZ, "legacy_claude" olarak işaretlenir. Etiketleri Claude'lu son
# listeden gelir (Claude'dan damıtılmış) -> Claude'lu canlı hatta varsayılan KAPALI (acik() yalnız açık istekle).
# Dosya baytlarına dokunulmaz: eski model.json'da alan yoksa model_yukle bellekte ekler; egit yeni dosyaya yazar.
ETIKET_KAYNAK = "claude_offline"
LEGACY_CLAUDE = True
DINO_YOL = os.path.join(KOK, "_modeller", "siniflandirici", "ozellik.npz")   # DINOv2 kırpıntı gömmeleri (salt okuma)
KOMSU_M = 60.0           # birleştirme adayı çift: bu mesafe içinde
SON = {}                 # son uygula() çağrısının günlüğü (yalnız bellekte; tekil_kancasi dosyaya yazar)


def acik():
    """Katman açık mı? Yalnız açık istekle (gölge modu varsayılan)."""
    return os.getenv("OTOMATIK_SUZME", "").strip().lower() in ("1", "evet", "true", "acik") \
        or "--otomatik-suzme" in sys.argv


def model_yukle(yol=MODEL_YOL):
    """model.json -> dict ya da None (yoksa/bozuksa; katman kapalı davranır)."""
    try:
        with open(yol, encoding="utf-8") as f:
            m = json.load(f)
        if m.get("surum") != SURUM or "dukkan_mi" not in m or "birlestir" not in m:
            print(f"uyarı: otomatik süzme modeli sürüm/biçim uyumsuz ({yol}); katman kapalı")
            return None
        m.setdefault("etiket_kaynak", ETIKET_KAYNAK)      # eski dosyada alan yok: hepsi Claude etiketlidir
        m.setdefault("legacy_claude", LEGACY_CLAUDE)
        return m
    except (OSError, ValueError) as e:
        if os.path.exists(yol):
            print(f"uyarı: otomatik süzme modeli okunamadı ({e}); katman kapalı")
        return None


# ---------------------------------------------------------------- ad yardımcıları (dukkan_ad ile aynı normalizasyon)
def _da():
    import dukkan_ad
    return dukkan_ad


def _ayirt(tokens):
    da = _da()
    return [t for t in tokens if len(t) >= 3 and t not in da.SEKTOR and t not in da.GENEL]


def _oran(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def _lev(a, b):
    """Normalize Levenshtein benzerliği 1 - d/max(len)."""
    if not a or not b:
        return 0.0
    if len(a) < len(b):
        a, b = b, a
    onceki = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        simdi = [i]
        for j, cb in enumerate(b, 1):
            simdi.append(min(onceki[j] + 1, simdi[j - 1] + 1, onceki[j - 1] + (ca != cb)))
        onceki = simdi
    return 1.0 - onceki[-1] / max(len(a), len(b))


def _jac(a, b):
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a and b else 0.0


def _m(a, b):
    """Metre (eşdikdörtgen yaklaşım; 100 m altında yeterli)."""
    dy = (a[0] - b[0]) * 111320.0
    dx = (a[1] - b[1]) * 111320.0 * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot(dx, dy)


# ---------------------------------------------------------------- bağlam (Claude'dan BAĞIMSIZ kaynaklar)
def baglam_yukle(klasor):
    """Öznitelik kaynakları: sunucu modeli okuması (varsa), SAM tespit özellikleri (nesneler.geojson), kırpıntı kutusu
    (kirp_kaynak.json). Hiçbiri Claude kararı içermez. Eksik dosya -> boş (öznitelik 'yok' bayrağı alır)."""
    def oku(ad):
        yol = os.path.join(klasor, ad)
        try:
            with open(yol, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}
    nes = {}
    for f in (oku("nesneler.geojson").get("features") or []):
        p = f.get("properties") or {}
        if p.get("kirp"):
            nes[p["kirp"]] = p
    return {"sunucu": oku("dukkan_okuma_sunucu.json"), "nesne": nes, "kutu": oku("kirp_kaynak.json")}


# ---------------------------------------------------------------- (B) kayıt öznitelikleri
OZ_B = ["ad_uzunluk", "ad_kelime", "ayirt_kelime", "ayirt_yok", "rakam_oran", "kisa_ad", "sektor_var", "genel_oran",
        "buyuk_harf", "kesik_oran", "metin_oran", "n_kanit", "n_dizi", "n_okuma_cesit", "kirp_ad_sayisi",
        "tur_kesin", "tur_belirsiz", "tur_dukkan_degil", "tur_riskli", "ilan", "konut", "fiyat", "menu_oran",
        "marka", "mahalle_adi", "sunucu_var", "sunucu_ayni", "sunucu_elenen", "sunucu_bos",
        "tespit_puan", "tespit_gozlem", "tespit_alan", "tespit_en_boy", "tespit_tam_kutu", "kutu_genislik",
        "komsu_30m", "f_okuma_farki", "f_kismi_okuma", "f_kucuk_kirpinti", "f_ayni_tabela", "f_mukerrer_aday"]
SUNUCU_OZ = {"sunucu_var", "sunucu_ayni", "sunucu_elenen", "sunucu_bos"}


def _dizi(kirp):
    return os.path.basename(kirp).split("_")[0]


def okumalar(b, kayit_dizin):
    """Kaydın tekil okumaları (kayit girdileri): kanıt kırpıntısında, anahtarı _okumalar'da olanlar."""
    oks = set(b.get("_okumalar") or [b.get("anahtar", "")])
    return [r for k in b["kanit"] for r in kayit_dizin.get(k, []) if r["anahtar"] in oks]


def kayit_ozellik(b, oks, baglam, komsu, mahalle_ad=frozenset()):
    """Kayıt -> {öznitelik: sayı}. b: tekil birleşik kaydı (ad, anahtar, kanit, _okumalar, kesik, supheli...)."""
    import isletme_hat as h
    da = _da()
    a = b.get("anahtar") or " ".join(da._norm(b["ad"]))
    t = a.split()
    ay = _ayirt(t)
    metin = " ".join(r.get("metin") or "" for r in oks) or b.get("metin") or b["ad"]
    mn = " ".join(da._norm(metin))
    harf = [c for c in b["ad"] if c.isalpha()]
    tk = h.tur_karar(metin, b["ad"])
    oz = {"ad_uzunluk": math.log1p(len(a)), "ad_kelime": len(t), "ayirt_kelime": len(ay), "ayirt_yok": float(not ay),
          "rakam_oran": sum(c.isdigit() for c in b["ad"]) / max(1, len(b["ad"])), "kisa_ad": float(len(a.replace(" ", "")) < 5),
          "sektor_var": float(any(w in da.SEKTOR for w in t)),
          "genel_oran": sum(1 for w in t if w in da.GENEL) / max(1, len(t)),
          "buyuk_harf": float(bool(harf) and all(c.isupper() for c in harf)),
          "kesik_oran": (sum(bool(r.get("kesik")) for r in oks) / len(oks)) if oks else float(bool(b.get("kesik"))),
          "metin_oran": math.log1p(len(mn) / max(1, len(a))),
          "n_kanit": math.log1p(len(b["kanit"])), "n_dizi": len({_dizi(k) for k in b["kanit"]}),
          "n_okuma_cesit": len(set(b.get("_okumalar") or [a])),
          "kirp_ad_sayisi": 0.0,
          "tur_kesin": float(tk["durum"] == "kesin"), "tur_belirsiz": float(tk["durum"] == "belirsiz"),
          "tur_dukkan_degil": float(tk["durum"] == "kesin" and tk["tur"] in h.DUKKAN_DEGIL),
          "tur_riskli": float(tk["durum"] == "kesin" and tk["tur"] in h.RISKLI_TURLER),
          "ilan": float(bool(da.ILAN.search(mn))), "konut": float(bool(set(mn.split()) & da.KONUT)),
          "fiyat": float(bool(da.FIYAT.search(metin))),
          "menu_oran": sum(1 for w in mn.split() if w in da.MENU) / max(1, len(mn.split())),
          "marka": float(bool(da._marka(a))), "mahalle_adi": float(a in mahalle_ad or a.replace(" ", "") in mahalle_ad)}
    # aynı kırpıntıdaki okuma sayısı (çok yazılı pano / reklam)
    say = [len(baglam.get("_kirp_okuma", {}).get(k, ())) for k in b["kanit"]]
    oz["kirp_ad_sayisi"] = (sum(say) / len(say)) if say else 0.0
    # sunucu modeli (aynı kırpıntıyı bağımsız okuyan ikinci model)
    su = baglam.get("sunucu") or {}
    var = [su[k] for k in b["kanit"] if k in su]
    oz["sunucu_var"] = float(bool(var))
    def _es(x):
        n = " ".join(da._norm(x.get("ad") or x.get("metin") or ""))
        return len(n) >= 2 and (da._ayni(a, n) or _oran(a.replace(" ", ""), n.replace(" ", "")) >= 0.7)
    oz["sunucu_ayni"] = (sum(any(_es(x) for x in v.get("dukkanlar") or []) for v in var) / len(var)) if var else 0.0
    oz["sunucu_elenen"] = (sum(any(_es(x) for x in v.get("elenen") or []) for v in var) / len(var)) if var else 0.0
    oz["sunucu_bos"] = (sum(not (v.get("dukkanlar") or []) for v in var) / len(var)) if var else 0.0
    # tespit (SAM) ve kutu
    ns = [baglam["nesne"][k] for k in b["kanit"] if k in (baglam.get("nesne") or {})]
    oz["tespit_puan"] = max((float(p.get("en_yuksek_puan") or 0) for p in ns), default=0.0)
    oz["tespit_gozlem"] = math.log1p(max((float(p.get("gozlem") or 0) for p in ns), default=0.0))
    oz["tespit_alan"] = math.log1p(max((float(p.get("alan_m2") or 0) for p in ns), default=0.0))
    eb = [float(p.get("en_m") or 0) / float(p.get("boy_m")) for p in ns if p.get("boy_m")]
    oz["tespit_en_boy"] = math.log1p(max(eb, default=0.0))
    tam = []
    for p in ns:
        try:
            x, y = str(p.get("tam_kutu_gozlem") or "").split("/")
            tam.append(int(x) / max(1, int(y)))
        except ValueError:
            pass
    oz["tespit_tam_kutu"] = max(tam, default=0.0)
    gen = [v["kutu"][2] - v["kutu"][0] for k in b["kanit"] for v in [(baglam.get("kutu") or {}).get(k)]
           if v and v.get("kutu")]
    oz["kutu_genislik"] = math.log1p(max(gen, default=0.0))
    oz["komsu_30m"] = math.log1p(komsu)
    fl = set(b.get("supheli") or [])
    for n in ("okuma_farki", "kismi_okuma", "kucuk_kirpinti", "ayni_tabela", "mukerrer_aday"):
        oz["f_" + n] = float(n in fl)
    return oz


# ---------------------------------------------------------------- DINOv2 (isteğe bağlı görüntü öznitelikleri)
def dino_yukle(yol=DINO_YOL):
    """siniflandirici'nin DINOv2 kırpıntı gömmeleri -> {"idx": {kırpıntı adı: satır}, "F": dizi} ya da None (dosya ya
    da numpy yoksa; o zaman görüntülü alt model seçilmez). Gömme çıkarılmaz, yalnız diskteki dosya okunur."""
    try:
        import numpy as np
        z = np.load(yol, allow_pickle=True)
        return {"idx": {os.path.normcase(os.path.basename(str(k))): i for i, k in enumerate(z["kirp"])},
                "F": z["kirpinti"]}
    except Exception:  # noqa: BLE001 — dosya/numpy yok, bozuk: görüntüsüz devam
        return None


def dino_vektor(b, dino):
    """Kaydın kanıt kırpıntılarının ortalama gömmesi ya da None."""
    if not dino:
        return None
    ix = [dino["idx"][n] for n in (os.path.normcase(os.path.basename(k)) for k in b["kanit"]) if n in dino["idx"]]
    return dino["F"][ix].mean(0) if ix else None


def dino_oz(v, pca):
    """Gömme -> PCA bileşenleri {dino_0..}. pca: {"ort": [...], "bilesen": [[...], ...]} (eğitim katından)."""
    import numpy as np
    z = (np.asarray(v, dtype="float64") - np.asarray(pca["ort"])) @ np.asarray(pca["bilesen"]).T
    return {f"dino_{k}": float(x) for k, x in enumerate(z)}


def alt_model_sec(mb, oz, dino_var):
    """Kayıt için alt model: model["dukkan_mi"]["secim"] sırasıyla, gereksinimi karşılanan ilk alt model (sunucu
    öznitelikli model sunucu okuması ister; görüntülü model gömme ister)."""
    for ad in mb.get("secim") or ("tam", "sunucusuz"):
        m = mb.get(ad)
        if not m:
            continue
        if any(n in SUNUCU_OZ for n in m["ozellik"]) and not oz.get("sunucu_var"):
            continue
        if m.get("pca") and not dino_var:
            continue
        return ad, m
    return None, None


# ---------------------------------------------------------------- (A) çift öznitelikleri
OZ_A = ["mesafe", "yakin15", "r_bitisik", "r_ayirt", "lev_bitisik", "jac_kelime", "jac_ayirt", "icerme", "onek",
        "ayni_kural", "ayni_kesin", "ortak_kirp", "ortak_yer", "uzunluk_oran", "kisa_min", "sektor_ayni",
        "sektor_farkli", "tur_farkli", "kesik_herhangi", "ayni_dizi"]


def _bitisik(s):
    return s.replace(" ", "")


def cift_ozellik(x, y, m, tx=None, ty=None):
    """İki kayıt (anahtar, kanit, kesik, yer kümesi) -> {öznitelik}. tx/ty: kural türü (kesin ise) ya da None."""
    da = _da()
    a, b = x["anahtar"], y["anahtar"]
    ba, bb = _bitisik(a), _bitisik(b)
    ta, tb = a.split(), b.split()
    aa, ab = _ayirt(ta), _ayirt(tb)
    k, u = sorted((ba, bb), key=len)
    ortak = 0
    for c1, c2 in zip(ba, bb):
        if c1 != c2:
            break
        ortak += 1
    sa, sb = {w for w in ta if w in da.SEKTOR}, {w for w in tb if w in da.SEKTOR}
    return {"mesafe": m / KOMSU_M, "yakin15": float(m <= 15), "r_bitisik": _oran(ba, bb),
            "r_ayirt": _oran(" ".join(aa), " ".join(ab)), "lev_bitisik": _lev(ba, bb),
            "jac_kelime": _jac(ta, tb), "jac_ayirt": _jac(aa, ab),
            "icerme": float(len(k) >= 4 and k in u), "onek": ortak / max(1, min(len(ba), len(bb))),
            "ayni_kural": float(da._ayni(a, b)), "ayni_kesin": float(da._ayni_kesin(a, b)),
            "ortak_kirp": float(bool(set(x["kanit"]) & set(y["kanit"]))),
            "ortak_yer": float(bool(x.get("_yer", set()) & y.get("_yer", set()))),
            "uzunluk_oran": len(k) / max(1, len(u)), "kisa_min": float(len(k) < 5),
            "sektor_ayni": float(bool(sa & sb)), "sektor_farkli": float(bool(sa) and bool(sb) and not (sa & sb)),
            "tur_farkli": float(bool(tx) and bool(ty) and tx != ty),
            "kesik_herhangi": float(bool(x.get("kesik")) or bool(y.get("kesik"))),
            "ayni_dizi": float(bool({_dizi(c) for c in x["kanit"]} & {_dizi(c) for c in y["kanit"]}))}


# ---------------------------------------------------------------- lojistik model (JSON)
def lojistik(model, oz):
    """-> (olasılık, [(öznitelik, katkı), ...] büyükten küçüğe). model: {ozellik, ort, olcek, katsayi, sabit}."""
    z = model["sabit"]
    katki = []
    for n, mu, s, w in zip(model["ozellik"], model["ort"], model["olcek"], model["katsayi"]):
        c = w * ((oz.get(n, 0.0) - mu) / (s or 1.0))
        z += c
        katki.append((n, c))
    katki.sort(key=lambda t: -abs(t[1]))
    return 1.0 / (1.0 + math.exp(-max(-35.0, min(35.0, z)))), katki


def bant(p, esik):
    return "kabul" if p >= esik["kabul"] else "ret" if p <= esik["ret"] else "supheli"


# ---------------------------------------------------------------- uygulama
def karar_dizini(karar):
    """claude_karar -> {kırpıntı: {normalize okunan ad}} (kararı olan okumalar)."""
    dz = {}
    for key in karar or {}:
        if "|" in key:
            kp, a0 = key.split("|", 1)
            dz.setdefault(kp, set()).add(" ".join(_da()._norm(a0)))
    return dz


def _claude_var(b, kdz, goz):
    """Kayıtta Claude/insan kararı var mı (onay, göz kaydı ya da herhangi bir okumasında claude_karar).
    kdz: karar_dizini(karar)."""
    if b.get("onay"):
        return True
    if goz and _da().goz_bul(goz, b["kanit"], b["ad"]) is not None:
        return True
    oks = set(b.get("_okumalar") or ()) | {b.get("anahtar") or " ".join(_da()._norm(b["ad"]))}
    return any(kdz.get(k, set()) & oks for k in b["kanit"])


def _kural_tur(b):
    import isletme_hat as h
    tk = h.tur_karar(b.get("metin") or b["ad"], b["ad"])
    return tk["tur"] if tk["durum"] == "kesin" else None


def birlestir(birlesik, model_a, esik, karar=None, goz=None, puanlayici=None):
    """(A) Ortalama bağlantılı kümeleme: aday çiftler (<= KOMSU_M) olasılığa göre sıralanır; iki küme yalnız tüm
    çapraz çiftlerin ORTALAMA olasılığı (aday olmayan çift = 0) >= esik ise ve hiçbir 'ayrı' kısıtı yoksa birleşir
    (zincirleme köprüyü önler: tekil'in "METRO SÜ" sorunu). Kısıtlar: __ayri__; Claude adı olan iki kayıt etkin adları
    aynı değilse. puanlayici(i, j, oz) verilirse (değerlendirme) model yerine o kullanılır. -> (yeni liste, günlük)"""
    da = _da()
    n = len(birlesik)
    if n < 2:
        return list(birlesik), []
    tur = [_kural_tur(b) for b in birlesik]
    claude_ad = []
    for b in birlesik:
        g = da.goz_bul(goz, b["kanit"], b["ad"]) if goz else None
        claude_ad.append(" ".join(da._norm((g or {}).get("ad") or b["ad"])) if (b.get("onay") or (g or {}).get("ad"))
                         else None)
    # hücre dizini
    hucre = {}
    for i, b in enumerate(birlesik):
        hucre.setdefault((int(b["lat"] / 0.0006), int(b["lon"] / 0.0008)), []).append(i)
    P = {}
    for i, b in enumerate(birlesik):
        hx, hy = int(b["lat"] / 0.0006), int(b["lon"] / 0.0008)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in hucre.get((hx + dx, hy + dy), ()):
                    if j <= i:
                        continue
                    c = birlesik[j]
                    m = _m((b["lat"], b["lon"]), (c["lat"], c["lon"]))
                    if m > KOMSU_M or len(b["anahtar"]) < 2 or len(c["anahtar"]) < 2:
                        continue
                    if da._ayri_mi(b.get("ayri", ()), c.get("ayri", ())):
                        continue
                    if claude_ad[i] and claude_ad[j] and claude_ad[i].replace(" ", "") != claude_ad[j].replace(" ", ""):
                        continue
                    oz = cift_ozellik(b, c, m, tur[i], tur[j])
                    p = puanlayici(i, j, oz) if puanlayici else lojistik(model_a, oz)[0]
                    if p >= 0.05:
                        P[(i, j)] = p
    kume = {i: [i] for i in range(n)}
    sahip = list(range(n))
    gunluk = []

    def ayri_kumeler(A, B):
        return any(da._ayri_mi(birlesik[x].get("ayri", ()), birlesik[y].get("ayri", ())) for x in A for y in B) or any(
            claude_ad[x] and claude_ad[y] and claude_ad[x].replace(" ", "") != claude_ad[y].replace(" ", "")
            for x in A for y in B)
    for (i, j), p in sorted(P.items(), key=lambda t: (-t[1], t[0])):
        if p < esik:
            break
        ki, kj = sahip[i], sahip[j]
        if ki == kj:
            continue
        A, B = kume[ki], kume[kj]
        ort = sum(P.get((min(x, y), max(x, y)), 0.0) for x in A for y in B) / (len(A) * len(B))
        if ort < esik or ayri_kumeler(A, B):
            continue
        kume[ki] = A + B
        for y in B:
            sahip[y] = ki
        del kume[kj]
        gunluk.append({"a": birlesik[i]["ad"], "b": birlesik[j]["ad"], "p": round(p, 3), "ort": round(ort, 3)})
    yeni = []
    for ki in sorted(kume):
        uy = [birlesik[x] for x in kume[ki]]
        if len(uy) == 1:
            yeni.append(uy[0])
            continue
        # kazanan: Claude adı/onayı > kesik değil > çok kanıt > uzun ad; kanit[0] ve konum kazananınki (claude_tur anahtarı)
        w = max(uy, key=lambda r: (bool(r.get("onay")), not r.get("kesik"), len(r["kanit"]), len(r["anahtar"]), r["ad"]))
        w = dict(w)
        diger = [k for r in uy for k in r["kanit"]]
        w["kanit"] = w["kanit"][:1] + sorted(set(diger) - {w["kanit"][0]})
        w["_okumalar"] = sorted({o for r in uy for o in (r.get("_okumalar") or [r["anahtar"]])})
        w["ayri"] = set().union(*(set(r.get("ayri") or ()) for r in uy))
        w["supheli"] = sorted({s for r in uy for s in (r.get("supheli") or [])} - {"mukerrer_aday"}) or None
        if w["supheli"] is None:
            w.pop("supheli")
        w["oto_birlesen"] = len(uy)
        if any("_uye" in r for r in uy):       # değerlendirme izleme alanı (üretimde yok)
            w["_uye"] = sorted(x for r in uy for x in r.get("_uye", ()))
        yeni.append(w)
    return yeni, gunluk


def uygula(birlesik, kayit, karar, goz, model, klasor, mahalle_ad=frozenset(), adimlar=("A", "B"),
           puan_b=None, puan_a=None):
    """Tekil sonrası katman. -> yeni birlesik listesi. Ret alan kayıtlar listeden çıkar ve SON['ret']'e yazılır;
    şüpheli bantta 'oto_supheli' bayrağı eklenir (teyit adımı gözle bakılmamış şüpheliyi 'supheli' yapar).
    puan_b(b, oz) / puan_a(i, j, oz): değerlendirmede dışarıdan (çapraz doğrulama) olasılık vermek için."""
    baglam = baglam_yukle(klasor)
    kd = {}
    for r in kayit:
        kd.setdefault(r["kirp"], []).append(r)
    baglam["_kirp_okuma"] = kd
    mb = model["dukkan_mi"]
    dino = dino_yukle() if "B" in adimlar and any(isinstance(v, dict) and v.get("pca") for v in mb.values()) else None
    for b in birlesik:
        b["_yer"] = {r.get("yer") for r in okumalar(b, kd)}
        if "anahtar" not in b:
            b["anahtar"] = " ".join(_da()._norm(b["ad"]))
    gunluk_a = []
    if "A" in adimlar:
        birlesik, gunluk_a = birlestir(birlesik, model["birlestir"], model["birlestir"]["esik"], karar, goz, puan_a)
    sonuc, ret, bantlar = [], [], {"kabul": 0, "supheli": 0, "ret": 0, "claude": 0}
    if "B" in adimlar:
        hucre = {}
        for i, b in enumerate(birlesik):
            hucre.setdefault((int(b["lat"] / 0.0006), int(b["lon"] / 0.0008)), []).append(i)
        kdz = karar_dizini(karar)
        for i, b in enumerate(birlesik):
            if _claude_var(b, kdz, goz):
                bantlar["claude"] += 1
                sonuc.append(b)
                continue
            hx, hy = int(b["lat"] / 0.0006), int(b["lon"] / 0.0008)
            komsu = sum(1 for dx in (-1, 0, 1) for dy in (-1, 0, 1) for j in hucre.get((hx + dx, hy + dy), ())
                        if j != i and _m((b["lat"], b["lon"]), (birlesik[j]["lat"], birlesik[j]["lon"])) <= 30)
            oz = kayit_ozellik(b, okumalar(b, kd), baglam, komsu, mahalle_ad)
            v = dino_vektor(b, dino)
            ad, alt = alt_model_sec(mb, oz, v is not None)
            if alt is None:                       # uygun alt model yok -> dokunma (şüpheli say)
                bantlar["supheli"] += 1
                sonuc.append(b)
                continue
            if alt.get("pca"):
                oz.update(dino_oz(v, alt["pca"]))
            if puan_b:
                p, katki = puan_b(b, oz), []
            else:
                p, katki = lojistik(alt, oz)
            bt = bant(p, alt["esik"])
            bantlar[bt] += 1
            b = dict(b)
            b["oto_puan"] = round(p, 4)
            b["oto_bant"] = bt
            b["oto_neden"] = [f"{n}{'+' if c > 0 else '-'}" for n, c in katki[:3]]
            b["oto_model"] = ad
            if bt == "ret":
                ret.append(b)
                continue
            if bt == "supheli":
                b["supheli"] = list(b.get("supheli") or []) + ["oto_supheli"]
            sonuc.append(b)
    else:
        sonuc = birlesik
    for b in sonuc:
        b.pop("_yer", None)
    SON.clear()
    SON.update({"birlesen": gunluk_a, "ret": ret, "bant": bantlar})
    return sonuc


def tekil_kancasi(birlesik, kayit, karar, goz):
    """dukkan_tekil.tekil() içinden çağrılır. Kapalıysa (varsayılan) birlesik'i HİÇ DEĞİŞTİRMEDEN döndürür."""
    if not acik():
        return birlesik
    model = model_yukle()
    if model is None:
        print("otomatik süzme: model yok (_modeller/otomatik_suzme/model.json) -> katman kapalı; "
              "üretmek için: python otomatik_suzme_egit.py egit")
        return birlesik
    import dukkan_oku as _o
    mah = {" ".join(t for t in _da()._norm(a) if t not in ("mahallesi", "mahellesi", "mehallesi"))
           for a, _ in _o.ilce_ayar.sinir()[1]}
    once = len(birlesik)
    yeni = uygula(birlesik, kayit, karar, goz, model, _o.KLASOR, mah)
    _o._yaz_json(os.path.join(_o.KLASOR, "oto_suzme.json"), {
        "_aciklama": "otomatik_suzme.py günlüğü (Claude'u damıtma modeli; gölge/açık istekle). ret: otomatik "
                     "ret alan kayıtlar (envantere girmedi; gözle bakılabilir). Ham okuma içerir: dışarı verilmez.",
        "model": {k: model.get(k) for k in ("surum", "tarih", "veri_sha256")},
        "bant": SON["bant"], "birlesen": SON["birlesen"],
        "ret": [{"ad": b["ad"], "kanit": b["kanit"], "puan": b["oto_puan"], "neden": b["oto_neden"],
                 "lat": b["lat"], "lon": b["lon"]} for b in SON["ret"]]})
    print(f"otomatik süzme: {once} -> {len(yeni)} kayıt (birleşen {len(SON['birlesen'])}, bant {SON['bant']})")
    return yeni
