# -*- coding: utf-8 -*-
#
# OTOMATİK SÜZME — EĞİTİM + DEĞERLENDİRME (2026-11-30, Opus). Çalışma anı modülü: otomatik_suzme.py.
#   python otomatik_suzme_egit.py egit         -> _modeller/otomatik_suzme/model.json (+ ozet.json: veri sha256, metrik)
#   python otomatik_suzme_egit.py degerlendir  -> _egitim/otomatik_suzme_rapor.{json,md}
#                                                 + _egitim/otomatik_suzme_denetim_20261130.json (etiketsiz örnek)
# CANLI DOSYAYA YAZMAZ: open()/os.replace yazma kipi yalnız _modeller/otomatik_suzme, _egitim/otomatik_suzme_* ve
# geçici klasöre izinli (aksi PermissionError). Sunucuya/Ollama'ya istek ATMAZ (yalnız diskteki çıktılar okunur).
#
# YÖNTEM (kısa): Claude'suz hat bellekte çalıştırılır (claude_karar/claude_tur/kova_karar boş, claude_ek okumaları
# çıkarılmış; deneme/claudesuz_olcum.py ile aynı) ve dukkan_tekil'in kanca noktasında katman öncesi kayıtlar yakalanır.
# ETİKET = CLAUDE'LU ÇIKTI (bu bir "Claude'u damıtma" modelidir): her okuma (kırpıntı|ad), Claude'lu son listedeki
# (envanter_cikti.kayitlar) bir dükkâna eşlenir ya da "yok" (Claude sildi / listede yok) olur. Kayıt etiketi: en az
# bir okuması bir referans dükkâna eşleniyorsa 1. Çift etiketi (A): iki kaydın referansı aynı.
# SIZINTI ÖNLEMİ: (1) DİZİ bazlı iç içe çapraz doğrulama: dış 5 kat (dizi grupları) -> her katın eşikleri yalnız
# eğitim katlarının iç 4-kat OOF tahminlerinden seçilir; tahmin ve bant tamamen örnek dışıdır. (2) Altın setteki
# (insan etiketli) kayıtların kırpıntısını taşıyan kayıtlar HİÇBİR eğitime girmez; yalnız test referansıdır.
# (3) dukkan_ad_puan (tüm etiketlerle eğitilmiş) ve dukkan_tur/okuma_v2 (kapsamı Claude seçimine bağlı) öznitelik
# DEĞİLDİR.
import builtins
import copy
import datetime
import difflib
import hashlib
import io
import json
import math
import os
import random
import sys
from collections import Counter, defaultdict

if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
KOK = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, KOK)
import otomatik_suzme as oto  # noqa: E402

TMP = os.path.join(KOK, "_egitim", "otomatik_suzme_tmp")
RAPOR_YOL = os.path.join(KOK, "_egitim", "otomatik_suzme_rapor")
DENETIM_YOL = os.path.join(KOK, "_egitim", "otomatik_suzme_denetim_20261130.json")
TOHUM = 20261130
KAT = 5
HEDEF_KAYIP = 0.02          # gerçek dükkân (pozitif kayıt) kaybı üst sınırı (otomatik ret)
HEDEF_KABUL_HATA = 0.05     # otomatik kabul bandında sahte payı üst sınırı
HEDEF_BIRLESME_KESINLIK = 0.97   # (A) yanlış birleşme = gerçek dükkân kaybı -> yüksek kesinlik
C_ADAY = (0.03, 0.1, 0.3, 1.0)

_IZIN = (os.path.normcase(TMP), os.path.normcase(oto.MODEL_KL),
         os.path.normcase(os.path.join(KOK, "_egitim", "otomatik_suzme")))
_open, _replace = builtins.open, os.replace


def _yazma_izni(f):
    return os.path.normcase(os.path.abspath(str(f))).startswith(_IZIN)


def _guvenli_open(f, mode="r", *a, **k):
    if any(c in mode for c in "wax+") and not _yazma_izni(f):
        raise PermissionError(f"OTOMATİK SÜZME YAZMA ENGELİ: {f}")
    return _open(f, mode, *a, **k)


def _guvenli_replace(a, b):
    if not _yazma_izni(b):
        raise PermissionError(f"OTOMATİK SÜZME YAZMA ENGELİ: {b}")
    return _replace(a, b)


def koruma_ac():
    builtins.open, os.replace = _guvenli_open, _guvenli_replace
    os.makedirs(TMP, exist_ok=True)


# ============================================================ 1) benzetim (Claude'suz / Claude'lu)
CLAUDE = {"claude_karar.json", "claude_tur.json", "kova_karar.json"}


class Benzetim:
    def __init__(self):
        import dukkan_oku as d
        self.d = d
        self.ham = d._oku_json
        self.durum = {"claude": True, "teyit": None}
        self.yazilan = {}
        d._oku_json, d._yaz_json = self._oku, self._yaz

    def _oku(self, yol):
        b = os.path.basename(yol)
        if b == "dukkanlar_teyit.geojson" and self.durum["teyit"] is not None:
            return self.durum["teyit"]
        if not self.durum["claude"]:
            if b in CLAUDE:
                return {}
            if os.path.normcase(yol) == os.path.normcase(self.d.OKUMA_YOL):
                o = copy.deepcopy(self.ham(yol))
                for v in o.values():
                    v["dukkanlar"] = [x for x in v["dukkanlar"] if not x.get("claude_ek")]
                return o
        return self.ham(yol)

    def _yaz(self, yol, veri):
        self.yazilan[os.path.basename(yol)] = veri

    def tekil(self, claude):
        """dukkan_tekil.tekil() -> (katman öncesi birlesik, kayit, karar, goz). Kanca yakalanır; dosya yazılmaz."""
        import dukkan_tekil
        yakala = {}

        def kanca(birlesik, kayit, karar, goz):
            yakala.update(birlesik=copy.deepcopy(birlesik), kayit=copy.deepcopy(kayit), karar=karar, goz=goz)
            return birlesik
        self.durum["claude"] = claude
        eski_g, eski_k = self.d.GEOJSON_YOL, oto.tekil_kancasi
        self.d.GEOJSON_YOL = os.path.join(TMP, "dukkanlar_benzetim.geojson")
        oto.tekil_kancasi = kanca
        try:
            dukkan_tekil.tekil()
        finally:
            self.d.GEOJSON_YOL, oto.tekil_kancasi = eski_g, eski_k
            self.durum["claude"] = True
        return yakala["birlesik"], yakala["kayit"], yakala["karar"], yakala["goz"]

    def envanter(self, birlesik, claude=False):
        """Katman sonrası kayıtlar -> teyit benzeri alanlar -> envanter_cikti.kayitlar() (tür, dükkân dışı türü atma).
        -> [(dükkân satırı, birlesik indeksi)]."""
        import envanter_cikti as ec
        feats = []
        for i, b in enumerate(birlesik):
            p = {k: v for k, v in b.items() if k not in ("lat", "lon", "anahtar", "metin", "onay", "ayri")
                 and not k.startswith("_")}
            p.update({"teyit": "tek_goruntu", "teyit_ad": [], "mapillary_foto_sayisi": None, "mapillary": [],
                      "google_maps": f"IDX:{i}", "guven": "dusuk", "guven_neden": ""})
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [b["lon"], b["lat"]]},
                          "properties": p})
        self.durum["claude"], self.durum["teyit"] = claude, {"type": "FeatureCollection", "features": feats}
        try:
            dk, _kv, atilan = ec.kayitlar()
        finally:
            self.durum["claude"], self.durum["teyit"] = True, None
        return [(r, int(r["google_maps"].split(":")[1])) for r in dk], atilan

    def referans(self):
        """Claude'lu son liste: dukkanlar_teyit + envanter_cikti.kayitlar (göz ile atılanlar hariç)."""
        import envanter_cikti as ec
        g = copy.deepcopy(self.ham(os.path.join(self.d.KLASOR, "dukkanlar_teyit.geojson")))
        for i, f in enumerate(g["features"]):
            f["properties"]["google_maps"] = f"IDX:{i}"
        self.durum["teyit"] = g
        try:
            dk, _kv, _a = ec.kayitlar()
        finally:
            self.durum["teyit"] = None
        ref = []
        for r in dk:
            p = g["features"][int(r["google_maps"].split(":")[1])]["properties"]
            ref.append({"ad": r["ad"], "ad0": p["ad"], "kanit": list(p["kanit"]), "lat": r["lat"], "lon": r["lon"]})
        return ref


# ============================================================ 2) etiketler (Claude'lu çıktıya eşleme)
def _n(s):
    import dukkan_ad as da
    return " ".join(da._norm(s or ""))


def _benz(a, b):
    import dukkan_ad as da
    if not a or not b:
        return 0.0
    if a.replace(" ", "") == b.replace(" ", "") or da._ayni(a, b):
        return 1.0
    return difflib.SequenceMatcher(None, a.replace(" ", ""), b.replace(" ", "")).ratio()


def okuma_esle(B, ref):
    """{(kırpıntı, normalize ad): referans indeksi ya da None} + neden sayacı. Claude kararı (sil/ad) ve Claude'lu
    son listenin kanıtı kullanılır. Kırpıntı birden çok referansa kanıtsa ad benzerliği en yüksek olan seçilir."""
    import dukkan_ad as da
    karar = B.ham(os.path.join(B.d.KLASOR, "claude_karar.json"))
    okuma = B.ham(B.d.OKUMA_YOL)
    rk = defaultdict(list)
    for i, r in enumerate(ref):
        for k in r["kanit"]:
            rk[k].append(i)
    esle, neden = {}, Counter()
    for k, o in okuma.items():
        xs = [x for x in o["dukkanlar"] if not x.get("claude_ek")]
        ham = []
        for x in xs:
            raw = x["ad"] or x["metin"] or ""
            kr = karar.get(k + "|" + raw)
            st = da.FIYAT.sub("", x["ad"]).strip(" -·") if da.FIYAT.search(x["ad"] or "") else (x["ad"] or "")
            if not kr and st != raw:
                kr = karar.get(k + "|" + st)
            ham.append((_n(st or x["metin"]), kr))
        sil_degil = [h for h in ham if not (h[1] and h[1].get("sil"))]
        for an, kr in ham:
            if kr and kr.get("sil"):
                esle[(k, an)] = None
                neden["claude_sil"] += 1
                continue
            adaylar = rk.get(k, [])
            if not adaylar:
                esle[(k, an)] = None
                neden["listede_yok"] += 1
                continue
            adlar = {an} | ({_n(kr["ad"])} if kr and kr.get("ad") else set())
            puan = [(max(_benz(a, b) for a in adlar for b in (_n(ref[i]["ad"]), _n(ref[i]["ad0"]))), i)
                    for i in adaylar]
            s, i = max(puan)
            if s >= 0.4 or (len(adaylar) == 1 and len(sil_degil) == 1):
                esle[(k, an)] = i
                neden["eslendi"] += 1
            else:
                esle[(k, an)] = None
                neden["baska_okuma"] += 1
    return esle, neden


def kayit_hedef(b, kd, esle):
    """Kaydın referansı (okumalarının çoğunluğu) ve saflık. -> (hedef ya da None, eşlenen referans sayacı)."""
    say = Counter()
    for r in oto.okumalar(b, kd):
        i = esle.get((r["kirp"], r["anahtar"]))
        if i is not None:
            say[i] += 1
    return (say.most_common(1)[0][0] if say else None), say


def _grup(b):
    return Counter(oto._dizi(k) for k in b["kanit"]).most_common(1)[0][0]


# ============================================================ 3) model yardımcıları
def _lr_fit(X, y, C):
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    import numpy as np
    sc = StandardScaler().fit(X)
    s = np.where(sc.scale_ > 0, sc.scale_, 1.0)
    lr = LogisticRegression(C=C, max_iter=5000).fit((X - sc.mean_) / s, y)
    return {"ort": sc.mean_.tolist(), "olcek": s.tolist(), "katsayi": lr.coef_[0].tolist(),
            "sabit": float(lr.intercept_[0]), "C": C}


def _lr_p(m, X):
    import numpy as np
    z = ((X - np.array(m["ort"])) / np.array(m["olcek"])) @ np.array(m["katsayi"]) + m["sabit"]
    return 1.0 / (1.0 + np.exp(-np.clip(z, -35, 35)))


def _katlar(gruplar, k=KAT, tohum=TOHUM):
    """Dizi grupları -> kat; büyükten küçüğe en boş kata (dengeli, tekrarlanabilir)."""
    say = Counter(gruplar)
    sirali = sorted(say, key=lambda g: (-say[g], g))
    rnd = random.Random(tohum)
    yuk, kat = [0] * k, {}
    for g in sirali:
        en = min(range(k), key=lambda i: (yuk[i], rnd.random()))
        kat[g] = en
        yuk[en] += say[g]
    return kat


def _auc(y, p):
    from sklearn.metrics import roc_auc_score
    return float(roc_auc_score(y, p)) if len(set(y)) == 2 else float("nan")


def esik_sec_b(y, p):
    """ret: pozitiflerin <= HEDEF_KAYIP'i altında kalan en yüksek eşik; kabul: üstünde sahte payı <= HEDEF_KABUL_HATA
    olan en düşük eşik. y: 1 = gerçek (Claude'lu listede)."""
    import numpy as np
    y, p = np.asarray(y), np.asarray(p)
    poz = max(1, int(y.sum()))
    ret = 0.0
    for t in np.unique(np.round(p, 4)):
        if ((p <= t) & (y == 1)).sum() / poz <= HEDEF_KAYIP:
            ret = float(t)
        else:
            break
    kabul = 1.0
    for t in sorted(np.unique(np.round(p, 4)), reverse=True):
        m = p >= t
        if m.sum() and ((y[m] == 0).sum() / m.sum()) <= HEDEF_KABUL_HATA:
            kabul = float(t)
        else:
            break
    return {"ret": ret, "kabul": max(kabul, ret + 1e-4)}


def esik_sec_a(y, p, en_az=10):
    """Birleşme eşiği: üstündeki (>= en_az) çiftlerin kesinliği >= HEDEF_BIRLESME_KESINLIK olan EN DÜŞÜK eşik. Hiçbir
    eşik hedefe ulaşmıyorsa 0.99 (pratikte kapalı: yanlış birleşme = gerçek dükkân kaybı)."""
    import numpy as np
    y, p = np.asarray(y), np.asarray(p)
    en = 0.99
    for t in sorted(np.unique(np.round(p, 3)), reverse=True):
        m = p >= t
        if m.sum() >= en_az and y[m].mean() >= HEDEF_BIRLESME_KESINLIK:
            en = float(t)
    return max(en, 0.5)


# ============================================================ 4) veri kümesi
def veri_kur():
    koruma_ac()
    B = Benzetim()
    import dukkan_oku as d
    import altin_set as A
    print("Claude'suz tekil (bellekte)...")
    bir, kayit, karar_s, goz_s = B.tekil(claude=False)
    print("  kayıt:", len(bir))
    ref = B.referans()
    print("  Claude'lu referans (envanter):", len(ref))
    esle, neden = okuma_esle(B, ref)
    kd = defaultdict(list)
    for r in kayit:
        kd[r["kirp"]].append(r)
    mah = {" ".join(t for t in d._norm(a) if t not in ("mahallesi", "mahellesi", "mehallesi"))
           for a, _ in d.ilce_ayar.sinir()[1]}
    # altın set (insan etiketi): yalnız test
    sec = A._oku(A.SECIM, [])
    altin_kirp = {k for s in sec for k in s["kanit"]} | {s["kirp"] for s in sec}
    hedef, saf = [], []
    for b in bir:
        h, say = kayit_hedef(b, kd, esle)
        hedef.append(h)
        saf.append(len(say) <= 1)
    gr = [_grup(b) for b in bir]
    altin = [bool(set(b["kanit"]) & altin_kirp) for b in bir]
    # öznitelikler (B)
    baglam = oto.baglam_yukle(d.KLASOR)
    import numpy as np
    dino = oto.dino_yukle()
    emb = np.zeros((len(bir), dino["F"].shape[1] if dino else 1))
    emb_var = np.zeros(len(bir), dtype=bool)
    for i, b in enumerate(bir):
        v = oto.dino_vektor(b, dino)
        if v is not None:
            emb[i], emb_var[i] = v, True
    print(f"  DINOv2 gömme kapsamı: {emb_var.mean():.3f}")
    baglam["_kirp_okuma"] = kd
    hucre = defaultdict(list)
    for i, b in enumerate(bir):
        hucre[(int(b["lat"] / 0.0006), int(b["lon"] / 0.0008))].append(i)
    OZ = []
    for i, b in enumerate(bir):
        b.setdefault("anahtar", _n(b["ad"]))
        hx, hy = int(b["lat"] / 0.0006), int(b["lon"] / 0.0008)
        komsu = sum(1 for dx in (-1, 0, 1) for dy in (-1, 0, 1) for j in hucre.get((hx + dx, hy + dy), ())
                    if j != i and oto._m((b["lat"], b["lon"]), (bir[j]["lat"], bir[j]["lon"])) <= 30)
        OZ.append(oto.kayit_ozellik(b, oto.okumalar(b, kd), baglam, komsu, mah))
    # çiftler (A)
    for b in bir:
        b["_yer"] = {r.get("yer") for r in oto.okumalar(b, kd)}
    tur = [oto._kural_tur(b) for b in bir]
    cift = []
    for i, b in enumerate(bir):
        hx, hy = int(b["lat"] / 0.0006), int(b["lon"] / 0.0008)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in hucre.get((hx + dx, hy + dy), ()):
                    if j <= i:
                        continue
                    m = oto._m((b["lat"], b["lon"]), (bir[j]["lat"], bir[j]["lon"]))
                    if m > oto.KOMSU_M or len(b["anahtar"]) < 2 or len(bir[j]["anahtar"]) < 2:
                        continue
                    cift.append((i, j, oto.cift_ozellik(b, bir[j], m, tur[i], tur[j])))
    for b in bir:
        b.pop("_yer", None)
    return {"B": B, "bir": bir, "kayit": kayit, "kd": kd, "ref": ref, "esle": esle, "neden": neden, "hedef": hedef,
            "saf": saf, "grup": gr, "altin": altin, "oz": OZ, "cift": cift, "mah": mah, "sec": sec,
            "baglam": baglam, "dino": dino, "emb": emb, "emb_var": emb_var}


def veri_sha():
    import dukkan_oku as d
    h = hashlib.sha256()
    for ad in ("dukkan_okuma.json", "dukkan_yerleri.json", "claude_karar.json", "claude_tur.json",
               "dukkanlar_teyit.geojson", "dukkan_okuma_sunucu.json", "nesneler.geojson", "kirp_kaynak.json"):
        yol = os.path.join(d.KLASOR, ad)
        if os.path.exists(yol):
            with _open(yol, "rb") as f:
                h.update(ad.encode() + hashlib.sha256(f.read()).digest())
    return h.hexdigest()


def _matris(V, adlar):
    import numpy as np
    return np.array([[o[n] for n in adlar] for o in V], dtype="float64")


# ============================================================ 5) iç içe çapraz doğrulama
SUNUCUSUZ = [n for n in oto.OZ_B if n not in oto.SUNUCU_OZ]
# alt modeller: (öznitelikler, DINOv2 kullanır mı). Üretimde kayıt başına SECIM sırasıyla gereksinimi karşılanan ilki.
ALT_B = {"goruntu_tam": (oto.OZ_B, True), "tam": (oto.OZ_B, False), "goruntu": (SUNUCUSUZ, True),
         "sunucusuz": (SUNUCUSUZ, False)}
SECIM = ["goruntu_tam", "tam", "goruntu", "sunucusuz"]
DINO_D = 16


def _pca_fit(E, maske, d=DINO_D):
    """Yalnız eğitim satırlarıyla PCA (SVD; işaret sabitlenir -> tekrarlanabilir)."""
    import numpy as np
    mu = E[maske].mean(0)
    _u, _s, vt = np.linalg.svd(E[maske] - mu, full_matrices=False)
    vt = vt[:d]
    vt *= np.sign(vt[np.arange(d), np.abs(vt).argmax(1)])[:, None]
    return {"ort": mu.tolist(), "bilesen": vt.tolist()}


def _X(V, oz, pca):
    import numpy as np
    X = _matris(V["oz"], oz)
    if pca is None:
        return X, list(oz)
    Z = (V["emb"] - np.asarray(pca["ort"])) @ np.asarray(pca["bilesen"]).T
    Z[~V["emb_var"]] = 0.0
    return np.hstack([X, Z]), list(oz) + [f"dino_{k}" for k in range(Z.shape[1])]


def _b_fit(V, y, tr, kat, oz, dino):
    """Eğitim maskesi tr içinde: (PCA) + iç dizi-katlarıyla C seçimi ve OOF'tan eşik + son uyum.
    PCA dış eğitim katının tamamına uyar (denetimsiz; iç katlarda yeniden uydurulmaz — yalnız eşik seçimini etkiler)."""
    import numpy as np
    pca = _pca_fit(V["emb"], tr & V["emb_var"]) if dino else None
    X, adlar = _X(V, oz, pca)
    ic = kat[tr]
    en = None
    for C in C_ADAY:
        q = np.zeros(tr.sum())
        for g in sorted(set(ic.tolist())):
            m = _lr_fit(X[tr][ic != g], y[tr][ic != g], C)
            q[ic == g] = _lr_p(m, X[tr][ic == g])
        a = _auc(y[tr], q)
        if en is None or a > en[0]:
            en = (a, C, q)
    m = _lr_fit(X[tr], y[tr], en[1])
    m.update({"ozellik": adlar, "esik": esik_sec_b(y[tr], en[2]), "ic_auc": round(en[0], 4)})
    if pca:
        m["pca"] = pca
    return m, X


def capraz(V):
    """-> OOF olasılıklar + kat modelleri/eşikleri (B alt modelleri; A) ve karşılaştırmalar."""
    import numpy as np
    y = np.array([h is not None for h in V["hedef"]], dtype=int)
    gr = V["grup"]
    altin = np.array(V["altin"])
    kat_g = _katlar(gr)
    kat = np.array([kat_g[g] for g in gr])
    sonuc = {"y": y, "kat": kat, "kat_g": kat_g}
    for ad, (oz, dino) in ALT_B.items():
        p = np.zeros(len(y))
        modeller = {}
        for f in range(KAT):
            tr = (kat != f) & ~altin
            m, X = _b_fit(V, y, tr, kat, oz, dino)
            modeller[f] = m
            p[kat == f] = _lr_p(m, X[kat == f])
        sonuc[ad] = {"p": p, "model": modeller, "esik": {f: m["esik"] for f, m in modeller.items()},
                     "C": {f: m["C"] for f, m in modeller.items()}, "auc": _auc(y, p),
                     "auc_altin_disi": _auc(y[~altin], p[~altin])}
        print(f"  B[{ad}] OOF AUC {sonuc[ad]['auc']:.3f} · C {sonuc[ad]['C']} · eşik {sonuc[ad]['esik']}")
    # karşılaştırma: gradyan artırma (açıklanabilirlik için seçilmedi; yalnız ölçü)
    try:
        from sklearn.ensemble import HistGradientBoostingClassifier
        X = _matris(V["oz"], oto.OZ_B)
        p = np.zeros(len(y))
        for f in range(KAT):
            tr = (kat != f) & ~altin
            gb = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=300, l2_regularization=1.0,
                                                random_state=TOHUM).fit(X[tr], y[tr])
            p[kat == f] = gb.predict_proba(X[kat == f])[:, 1]
        sonuc["gb_auc"] = _auc(y, p)
        print(f"  karşılaştırma: gradyan artırma OOF AUC {sonuc['gb_auc']:.3f}")
    except Exception as e:  # noqa: BLE001
        sonuc["gb_auc"] = None
        print("  gradyan artırma ölçülemedi:", e)
    # (A) çiftler
    H = V["hedef"]
    ci = [(i, j, o) for i, j, o in V["cift"]]
    yc = np.array([H[i] is not None and H[i] == H[j] for i, j, _ in ci], dtype=int)
    etiketli = np.array([H[i] is not None and H[j] is not None for i, j, _ in ci])
    Xc = _matris([o for _, _, o in ci], oto.OZ_A)
    kc = np.array([min(kat[i], kat[j]) for i, j, _ in ci])
    dokunan = lambda f: np.array([kat[i] == f or kat[j] == f for i, j, _ in ci])  # noqa: E731
    ca = np.array([altin[i] or altin[j] for i, j, _ in ci])
    pc = np.zeros(len(ci))
    esik_a = {}
    for f in range(KAT):
        tr = ~dokunan(f) & etiketli & ~ca
        ic = kc[tr]
        q = np.zeros(tr.sum())
        for g in set(ic.tolist()):
            m = _lr_fit(Xc[tr][ic != g], yc[tr][ic != g], 1.0)
            q[ic == g] = _lr_p(m, Xc[tr][ic == g])
        esik_a[f] = esik_sec_a(yc[tr], q)
        m = _lr_fit(Xc[tr], yc[tr], 1.0)
        pc[kc == f] = _lr_p(m, Xc[kc == f])
    sonuc["A"] = {"p": pc, "y": yc, "etiketli": etiketli, "esik": esik_a,
                  "auc": _auc(yc[etiketli], pc[etiketli]), "cift": [(i, j) for i, j, _ in ci]}
    print(f"  A çift OOF AUC {sonuc['A']['auc']:.3f} · etiketli çift {int(etiketli.sum())} (aynı {int(yc[etiketli].sum())})"
          f" · eşik {esik_a}")
    return sonuc


# ============================================================ 6) uçtan uca ölçüm
def _wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    dd = 1 + z * z / n
    m = (p + z * z / (2 * n)) / dd
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / dd
    return (max(0.0, m - h), min(1.0, m + h))


def senaryo(V, CV, adimlar, secim=None):
    """OOF ile katmanı uygular ve envanter_cikti.kayitlar() ile envanteri üretir. (A) çift olasılıkları OOF; (B)
    birleşme SONRASI kaydın öznitelikleri yeniden hesaplanır (üretimdeki gibi), alt model otomatik_suzme.alt_model_sec
    ile seçilir ve kaydın dizisinin dış katında eğitilmemiş kat modeliyle + o katın eşikleriyle puanlanır."""
    import numpy as np
    bir = copy.deepcopy(V["bir"])
    for i, b in enumerate(bir):
        b["_uye"] = [i]
    PA = {(i, j): p for (i, j), p in zip(CV["A"]["cift"], CV["A"]["p"])}
    esik_a = float(np.median(list(CV["A"]["esik"].values())))

    def puan_a(i, j, oz):
        x, y = bir[i]["_uye"][0], bir[j]["_uye"][0]
        return PA.get((min(x, y), max(x, y)), 0.0)
    yeni = bir
    if "A" in adimlar:
        yeni, _g = oto.birlestir(bir, None, esik_a, None, None, puan_a)
    bant, son, ret, secilen = Counter(), [], [], Counter()
    if "B" in adimlar:
        kd = V["kd"]
        hucre = defaultdict(list)
        for i, b in enumerate(yeni):
            hucre[(int(b["lat"] / 0.0006), int(b["lon"] / 0.0008))].append(i)
        for i, b in enumerate(yeni):
            hx, hy = int(b["lat"] / 0.0006), int(b["lon"] / 0.0008)
            komsu = sum(1 for dx in (-1, 0, 1) for dy in (-1, 0, 1) for j in hucre.get((hx + dx, hy + dy), ())
                        if j != i and oto._m((b["lat"], b["lon"]), (yeni[j]["lat"], yeni[j]["lon"])) <= 30)
            oz = oto.kayit_ozellik(b, oto.okumalar(b, kd), V["baglam"], komsu, V["mah"])
            f = int(CV["kat_g"][_grup(b)])
            mb = {ad: CV[ad]["model"][f] for ad in ALT_B}
            mb["secim"] = secim or SECIM
            v = oto.dino_vektor(b, V["dino"])
            ad, m = oto.alt_model_sec(mb, oz, v is not None)
            secilen[ad] += 1
            if m.get("pca"):
                oz.update(oto.dino_oz(v, m["pca"]))
            p = oto.lojistik(m, oz)[0]
            bt = oto.bant(p, m["esik"])
            bant[bt] += 1
            b = dict(b)
            b["oto_bant"], b["oto_puan"] = bt, p
            (ret if bt == "ret" else son).append(b)
    else:
        son = list(yeni)
    env, atilan = V["B"].envanter(son)
    return {"kalan": son, "ret_liste": ret, "env": env, "atilan": atilan, "bant": dict(bant), "esik_a": esik_a,
            "alt_model": dict(secilen)}


def olc(V, S):
    """Senaryo -> metrikler: envanter sayısı; referans kapsamı (gerçek dükkân kaybı); fazlalık türleri; birleşme
    saflığı; altın set (insan) metrikleri."""
    kd, esle = V["kd"], V["esle"]
    env_i = {i for _r, i in S["env"]}
    son = [S["kalan"][i] for i in sorted(env_i)]
    hedef_son = [kayit_hedef(b, kd, esle) for b in son]
    kapsanan = Counter(h for h, _ in hedef_son if h is not None)
    birincil = len(kapsanan)
    mukerrer = sum(v - 1 for v in kapsanan.values())
    ek = sum(1 for h, _ in hedef_son if h is None)
    # saflık: birleşmiş kayıtlarda farklı referans sayısı
    birlesen = [(b, s) for b, (h, s) in zip(son, hedef_son) if b.get("oto_birlesen")]
    kirli = sum(1 for _b, s in birlesen if len(s) > 1)
    return {"envanter": len(son), "kapsanan_ref": birincil, "mukerrer": mukerrer, "ek_kayit": ek,
            "birlesen_kume": len(birlesen), "birlesen_kirli": kirli, "atilan_tur": dict(S["atilan"]),
            "bant": S.get("bant", {}), "_kapsam": set(kapsanan), "_son": son, "_ret": S["ret_liste"]}


def altin_olc(V, S):
    """Altın set (insan etiketi; tekrar hariç): dükkân etiketlilerin kaydı hâlâ üretiliyor mu, ad doğruluğu."""
    import altin_set as A
    et = A._oku(A.ETIKET, {})
    HARIC = A.tekrar_haric()
    son = S["_son"] if "_son" in S else S
    out = Counter()
    adlar = []
    for k in V["sec"]:
        e = et.get(k["id"])
        if not e or k["id"] in HARIC:
            continue
        c = [b for b in son if k["kirp"] in b["kanit"]] or [b for b in son if set(k["kanit"]) & set(b["kanit"])]
        c.sort(key=lambda b: (b["kanit"][0] != k["kirp"], oto._m((k["lat"], k["lon"]), (b["lat"], b["lon"]))))
        out[(e["durum"], bool(c))] += 1
        if e["durum"] == "dukkan" and c:
            ds = A._dukkanlar(e)
            r = max((_ad_puan(c[0]["ad"], x["ad"]) for x in ds), default=0.0)
            adlar.append(r)
    return {"dukkan_n": out[("dukkan", True)] + out[("dukkan", False)], "dukkan_uretildi": out[("dukkan", True)],
            "okunmuyor_n": out[("okunmuyor", True)] + out[("okunmuyor", False)],
            "okunmuyor_uretildi": out[("okunmuyor", True)],
            "degil_n": out[("dukkan_degil", True)] + out[("dukkan_degil", False)],
            "degil_uretildi": out[("dukkan_degil", True)],
            "ad_tam": sum(1 for r in adlar if r == 1.0), "ad_benzer": sum(1 for r in adlar if r >= 0.8),
            "ad_n": len(adlar)}


def _ad_puan(a, b):
    import altin_set as A
    a, b = A._norm(a), A._norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    r = difflib.SequenceMatcher(None, a, b).ratio()
    if len(min(a, b, key=len)) >= 4 and (a in b or b in a):
        r = max(r, 0.85)
    return r


def bootstrap(V, temel, sonra, n=1000):
    """Dizi küme bootstrap'ı: referans kaybı oranı ve envanter azalması için %95 aralık."""
    import numpy as np
    rnd = np.random.default_rng(TOHUM)
    ref = V["ref"]
    rg = [Counter(oto._dizi(k) for k in r["kanit"]).most_common(1)[0][0] for r in ref]
    diziler = sorted(set(rg) | set(V["grup"]))
    tb = temel["_kapsam"]
    kay = [int(i in tb and i not in sonra["_kapsam"]) for i in range(len(ref))]
    tg = Counter(_grup(b) for b in temel["_son"])
    sg = Counter(_grup(b) for b in sonra["_son"])
    kayip, azal = [], []
    for _ in range(n):
        s = Counter(rnd.choice(diziler, len(diziler)).tolist())
        pay = sum(kay[i] * s[rg[i]] for i in range(len(ref)) if i in tb)
        payda = sum(s[rg[i]] for i in range(len(ref)) if i in tb)
        kayip.append(pay / max(1, payda))
        t = sum(tg[g] * s[g] for g in s)
        azal.append(1 - sum(sg[g] * s[g] for g in s) / max(1, t))
    q = lambda a: (float(np.percentile(a, 2.5)), float(np.percentile(a, 97.5)))  # noqa: E731
    return {"kayip_oran_ga": q(kayip), "azalma_oran_ga": q(azal)}


# ============================================================ 7) komutlar
def _karma(V, CV):
    """Kayıt başına üretimdeki alt model seçimiyle (katman öncesi kayıtlar) OOF olasılık ve kat eşiği."""
    import numpy as np
    p, E, adlar = np.zeros(len(V["oz"])), [], []
    for i, oz in enumerate(V["oz"]):
        f = int(CV["kat"][i])
        mb = {ad: CV[ad]["model"][f] for ad in ALT_B}
        mb["secim"] = SECIM
        ad, m = oto.alt_model_sec(mb, oz, bool(V["emb_var"][i]))
        p[i] = CV[ad]["p"][i]
        adlar.append(ad)
        E.append(m["esik"])
    return p, E, adlar


def _yuzde(k, n):
    lo, hi = _wilson(k, n)
    return {"k": int(k), "n": int(n), "oran": round(k / n, 4) if n else None, "ga95": [round(lo, 4), round(hi, 4)]}


def _dizi_boot(gr, f, n=1000):
    """Dizi küme bootstrap'ı: f(kayıt ağırlıkları) -> oran; %95 aralık."""
    import numpy as np
    rnd = np.random.default_rng(TOHUM)
    gs = sorted(set(gr))
    gi = defaultdict(list)
    for i, g in enumerate(gr):
        gi[g].append(i)
    out = []
    for _ in range(n):
        w = np.zeros(len(gr))
        for g, c in Counter(rnd.choice(gs, len(gs)).tolist()).items():
            w[gi[g]] += c
        out.append(f(w))
    return [round(float(np.percentile(out, 2.5)), 4), round(float(np.percentile(out, 97.5)), 4)]


def degerlendir():
    import numpy as np
    V = veri_kur()
    y = np.array([h is not None for h in V["hedef"]], dtype=int)
    print(f"etiket: pozitif {int(y.sum())} / {len(y)} · okuma eşleme {dict(V['neden'])} · altın kırpıntılı kayıt "
          f"{sum(V['altin'])} · çift {len(V['cift'])}")
    CV = capraz(V)
    sen = {}
    for ad, adim, secim in (("temel", (), None), ("A", ("A",), None), ("B", ("B",), None), ("A+B", ("A", "B"), None),
                            ("A+B görüntüsüz", ("A", "B"), ["tam", "sunucusuz"]),
                            ("A+B sunucusuz", ("A", "B"), ["goruntu", "sunucusuz"])):
        S = senaryo(V, CV, adim, secim)
        M = olc(V, S)
        M["altin"] = altin_olc(V, M)
        M["alt_model"] = S["alt_model"]
        sen[ad] = M
        print(f"  {ad:<15} envanter {M['envanter']:>5} · kapsanan ref {M['kapsanan_ref']} · mükerrer {M['mukerrer']}"
              f" · ek {M['ek_kayit']} · birleşen {M['birlesen_kume']} (kirli {M['birlesen_kirli']}) · bant {M['bant']}"
              f" · altın dükkân {M['altin']['dukkan_uretildi']}/{M['altin']['dukkan_n']} ad tam {M['altin']['ad_tam']}")
    T = sen["temel"]
    for ad in sen:
        if ad == "temel":
            continue
        sen[ad]["bootstrap"] = bootstrap(V, T, sen[ad])
        sen[ad]["kayip_ref"] = len(T["_kapsam"] - sen[ad]["_kapsam"])
    # ---- B kayıt düzeyi (Claude etiketi, dizi-bazlı OOF): bant tablosu, PR eğrisi, hedef nokta
    p, E, adlar = _karma(V, CV)
    gr = V["grup"]
    bt = np.array([oto.bant(p[i], E[i]) for i in range(len(y))])
    pos, neg = y == 1, y == 0
    ret, kab = bt == "ret", bt == "kabul"
    hedef = {
        "gercek_kayit_kaybi": _yuzde((ret & pos).sum(), pos.sum()),
        "gercek_kayit_kaybi_ga_dizi": _dizi_boot(gr, lambda w: (w * (ret & pos)).sum() / max(1e-9, (w * pos).sum())),
        "sahte_elenen": _yuzde((ret & neg).sum(), neg.sum()),
        "sahte_elenen_ga_dizi": _dizi_boot(gr, lambda w: (w * (ret & neg)).sum() / max(1e-9, (w * neg).sum())),
        "ret_kesinligi": _yuzde((ret & neg).sum(), ret.sum()),
        "kabul_sahte_payi": _yuzde((kab & neg).sum(), kab.sum()),
        "bant": {b_: {"gercek": int(((bt == b_) & pos).sum()), "sahte": int(((bt == b_) & neg).sum())}
                 for b_ in ("kabul", "supheli", "ret")},
        "alt_model": dict(Counter(adlar))}
    pr = []
    for t in np.round(np.linspace(0.0, 0.5, 26), 3):
        r_ = p <= t
        pr.append({"esik_ret": float(t), "gercek_kayip_oran": round(float((r_ & pos).sum() / pos.sum()), 4),
                   "sahte_elenen_oran": round(float((r_ & neg).sum() / neg.sum()), 4),
                   "ret_kesinligi": round(float((r_ & neg).sum() / max(1, r_.sum())), 4)})

    def sahte_at(q, kay):       # aynı (kâhin) kayıp düzeyinde elenen sahte: alt model karşılaştırması
        t = np.quantile(q[pos], kay)
        return int(((q <= t) & neg).sum())
    abl = {ad: {"auc": round(CV[ad]["auc"], 4), **{f"sahte_elenen_kayip_%{int(k * 100)}": sahte_at(CV[ad]["p"], k)
                                                   for k in (0.01, 0.02, 0.03)}} for ad in ALT_B}
    abl["gradyan_artirma (tam; yalnız karşılaştırma)"] = {"auc": round(CV["gb_auc"], 4) if CV["gb_auc"] else None}
    # ---- A çift düzeyi
    A_ = CV["A"]
    ea = float(np.median(list(A_["esik"].values())))
    et = A_["etiketli"]
    a_pr = []
    for t in (0.99, 0.95, 0.9, 0.85, 0.8, 0.7, 0.5):
        m = et & (A_["p"] >= t)
        a_pr.append({"esik": t, "secilen": int(m.sum()), "dogru": int(A_["y"][m].sum()),
                     "kesinlik": round(float(A_["y"][m].mean()), 3) if m.sum() else None})
    rap = {
        "tarih": datetime.date.today().isoformat(), "veri_sha256": veri_sha(), "tohum": TOHUM, "kat": KAT,
        "hedef": {"kayip": HEDEF_KAYIP, "kabul_hata": HEDEF_KABUL_HATA, "birlesme_kesinlik": HEDEF_BIRLESME_KESINLIK},
        "n_kayit": len(y), "n_pozitif": int(y.sum()), "n_ref": len(V["ref"]), "okuma_esleme": dict(V["neden"]),
        "altin_kayit_egitim_disi": int(sum(V["altin"])), "dino_kapsam": round(float(V["emb_var"].mean()), 4),
        "kat_dizi": {g: int(k) for g, k in CV["kat_g"].items()},
        "B": {"hedef_nokta": hedef, "pr": pr, "ablasyon": abl,
              "esik_kat": {ad: {str(k): v for k, v in CV[ad]["esik"].items()} for ad in ALT_B}},
        "A": {"auc": round(A_["auc"], 4), "esik_kat": {str(k): v for k, v in A_["esik"].items()}, "esik": ea,
              "etiketli_cift": int(et.sum()), "ayni_cift": int(A_["y"][et].sum()), "pr": a_pr},
        "senaryo": {k: {kk: vv for kk, vv in v.items() if not kk.startswith("_")} for k, v in sen.items()},
    }
    os.makedirs(os.path.dirname(RAPOR_YOL), exist_ok=True)
    with _guvenli_open(RAPOR_YOL + ".json", "w", encoding="utf-8") as f:
        json.dump(rap, f, ensure_ascii=False, indent=1,
                  default=lambda o: list(o) if isinstance(o, (set, tuple)) else str(o))
    with _guvenli_open(RAPOR_YOL + ".md", "w", encoding="utf-8") as f:
        f.write(rapor_md(rap))
    denetim_ornegi(V, sen["A+B"], CV)
    print("yazıldı:", RAPOR_YOL + ".json / .md")
    return rap


def _ws(d):
    return f"{d['k']}/{d['n']} = %{100 * (d['oran'] or 0):.1f} [GA95 %{100 * d['ga95'][0]:.1f}-{100 * d['ga95'][1]:.1f}]"


def rapor_md(r):
    S, H = r["senaryo"], r["B"]["hedef_nokta"]
    t, ab = S["temel"], S["A+B"]
    L = [f"# Otomatik süzme değerlendirmesi ({r['tarih']})", "",
         "Bu bir **Claude'u damıtma** modelidir: etiket = Claude'lu son liste. Doğrulama dizi bazlı (5 dış kat, eşikler "
         "iç katlarda); altın set (insan) kırpıntılı kayıtlar hiçbir eğitime girmedi. `python otomatik_suzme_egit.py "
         f"degerlendir` (tohum {r['tohum']}, veri sha256 `{r['veri_sha256'][:16]}...`).", "",
         "## Envanter (Claude'suz hat)", "",
         "| senaryo | envanter | Claude'lu ref kapsamı | kaybedilen ref | mükerrer | karşılıksız | altın dükkân üretildi "
         "| altın ad tam |", "|---|---|---|---|---|---|---|---|"]
    for k, v in S.items():
        a = v["altin"]
        L.append(f"| {k} | {v['envanter']} | {v['kapsanan_ref']} | {v.get('kayip_ref', 0)} | {v['mukerrer']} | "
                 f"{v['ek_kayit']} | {a['dukkan_uretildi']}/{a['dukkan_n']} | {a['ad_tam']}/{a['ad_n']} |")
    b = ab["bootstrap"]
    L += ["", f"A+B: {t['envanter']} -> {ab['envanter']} (azalma GA95 dizi bootstrap %{100 * b['azalma_oran_ga'][0]:.1f}"
          f"-{100 * b['azalma_oran_ga'][1]:.1f}); Claude'lu referans ({r['n_ref']}) kaybı {ab['kayip_ref']}/"
          f"{t['kapsanan_ref']} (GA95 %{100 * b['kayip_oran_ga'][0]:.2f}-{100 * b['kayip_oran_ga'][1]:.2f}).", "",
          "## (B) dükkân mı: kayıt düzeyi, Claude etiketi, dizi-bazlı OOF", "",
          f"- gerçek (Claude'lu listede) kayıt kaybı: {_ws(H['gercek_kayit_kaybi'])}; dizi bootstrap "
          f"{H['gercek_kayit_kaybi_ga_dizi']}",
          f"- elenen sahte: {_ws(H['sahte_elenen'])}; dizi bootstrap {H['sahte_elenen_ga_dizi']}",
          f"- ret bandının kesinliği: {_ws(H['ret_kesinligi'])}; kabul bandında sahte: {_ws(H['kabul_sahte_payi'])}",
          f"- bantlar: {H['bant']}; alt model: {H['alt_model']}", "",
          "| alt model | OOF AUC | %1 kayıpta elenen sahte | %2 | %3 |", "|---|---|---|---|---|"]
    for k, v in r["B"]["ablasyon"].items():
        L.append(f"| {k} | {v['auc']} | {v.get('sahte_elenen_kayip_%1', '')} | {v.get('sahte_elenen_kayip_%2', '')} | "
                 f"{v.get('sahte_elenen_kayip_%3', '')} |")
    L += ["", "PR (ret eşiği: gerçek kayıp / sahte elenen / ret kesinliği):", ""]
    L += [f"- {x['esik_ret']:.2f}: %{100 * x['gercek_kayip_oran']:.1f} / %{100 * x['sahte_elenen_oran']:.1f} / "
          f"%{100 * x['ret_kesinligi']:.1f}" for x in r["B"]["pr"][:13]]
    A = r["A"]
    L += ["", "## (A) birleştirme: çift düzeyi", "",
          f"OOF AUC {A['auc']}; etiketli çift {A['etiketli_cift']} (aynı {A['ayni_cift']}); seçilen eşik {A['esik']} "
          f"(hedef kesinlik {r['hedef']['birlesme_kesinlik']}).", ""]
    L += [f"- p >= {x['esik']}: {x['secilen']} çift, doğru {x['dogru']}, kesinlik {x['kesinlik']}" for x in A["pr"]]
    a0, a1 = t["altin"], ab["altin"]
    L += ["", "## Altın set (insan etiketi, yalnız test; tekrar hariç)", "",
          f"- dükkân etiketli kaydı üretilen: temel {_ws(_yuzde(a0['dukkan_uretildi'], a0['dukkan_n']))} -> A+B "
          f"{_ws(_yuzde(a1['dukkan_uretildi'], a1['dukkan_n']))}",
          f"- ad tam: {_ws(_yuzde(a0['ad_tam'], a0['ad_n']))} -> {_ws(_yuzde(a1['ad_tam'], a1['ad_n']))}; ad >=0.8: "
          f"{a0['ad_benzer']} -> {a1['ad_benzer']}",
          f"- okunmuyor etiketli kaydı üretilen: {a0['okunmuyor_uretildi']}/{a0['okunmuyor_n']} -> "
          f"{a1['okunmuyor_uretildi']}/{a1['okunmuyor_n']}; dükkân_değil: {a0['degil_uretildi']}/{a0['degil_n']} -> "
          f"{a1['degil_uretildi']}/{a1['degil_n']}",
          "- SINIR: altın set seçimi Claude'lu listeden (dükkân kayıtları) yapıldı; sahte/okunmuyor örneği az, gerçek "
          "dükkân oranı Claude'suz çıktıdakinden çok yüksek: yanlış-pozitif (kalan sahte) ölçmez. Bunun için "
          "denetim örneği: `_egitim/otomatik_suzme_denetim_20261130.json` (etiketsiz).", ""]
    return "\n".join(L) + "\n"


def denetim_ornegi(V, S, CV, tohum=TOHUM):
    """Yanlış-pozitif ölçümü için ETİKETSİZ, rastgele, tabakalı örnek (etiketleme yapılmaz): A+B sonrası
    (1) Claude'lu listede karşılığı olmayan kalan kayıtlar 40, (2) tüm kalan kayıtlar 30, (3) otomatik ret 20."""
    rnd = random.Random(tohum)
    kd, esle = V["kd"], V["esle"]
    son = S["_son"]
    ek = [b for b in son if kayit_hedef(b, kd, esle)[0] is None]
    tabaka = [("kalan_claudelu_karsiligi_yok", ek, 40), ("kalan_tum", son, 30)]
    satir = []
    for ad, havuz, n in tabaka:
        sec = rnd.sample(havuz, min(n, len(havuz)))
        for b in sec:
            satir.append({"tabaka": ad, "havuz": len(havuz), "ad": b["ad"], "kanit": b["kanit"][:6],
                          "lat": round(b["lat"], 6), "lon": round(b["lon"], 6), "oto_bant": b.get("oto_bant"),
                          "oto_puan": round(float(b.get("oto_puan") or 0), 4),
                          "etiket": None, "etiket_secenek": ["dukkan", "dukkan_degil", "okunmuyor", "mukerrer"]})
    ret_havuz = S.get("_ret", [])
    for b in rnd.sample(ret_havuz, min(20, len(ret_havuz))):
        satir.append({"tabaka": "otomatik_ret", "havuz": len(ret_havuz), "ad": b["ad"], "kanit": b["kanit"][:6],
                      "lat": round(b["lat"], 6), "lon": round(b["lon"], 6), "oto_bant": "ret",
                      "oto_puan": round(float(b.get("oto_puan") or 0), 4), "etiket": None,
                      "etiket_secenek": ["dukkan", "dukkan_degil", "okunmuyor", "mukerrer"]})
    for i, s in enumerate(satir):
        s["id"] = f"D{i + 1:03d}"
    with _guvenli_open(DENETIM_YOL, "w", encoding="utf-8") as f:
        json.dump({"_aciklama": "Otomatik süzme yanlış-pozitif DENETİM ÖRNEĞİ (2026-11-30). ETİKETLENMEDİ. Her satıra "
                                "Mapillary fotoğrafına bakıp 'etiket' yazın. Tabaka ağırlığı = havuz / örnek. "
                                "Ham okuma içerir: dışarı verilmez.", "tohum": tohum, "satir": satir},
                  f, ensure_ascii=False, indent=1)
    print("denetim örneği:", DENETIM_YOL, len(satir), "satır")


def egit():
    """Son model: tüm kayıtlar (altın kırpıntılılar HARİÇ); C ve eşikler dizi-bazlı OOF'tan. -> model.json"""
    import numpy as np
    V = veri_kur()
    y = np.array([h is not None for h in V["hedef"]], dtype=int)
    altin = np.array(V["altin"])
    kat_g = _katlar(V["grup"])
    kat = np.array([kat_g[g] for g in V["grup"]])
    out = {"surum": oto.SURUM, "tarih": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
           "veri_sha256": veri_sha(), "tohum": TOHUM, "kaynak": "python otomatik_suzme_egit.py egit",
           "etiket": "Claude'lu son liste (Claude'u damıtma); altın set kırpıntılı kayıtlar eğitim dışı",
           "etiket_kaynak": oto.ETIKET_KAYNAK, "legacy_claude": oto.LEGACY_CLAUDE,   # K1 (2026-12-01)
           "dukkan_mi": {"secim": SECIM}}
    tr = ~altin
    for ad, (oz, dino) in ALT_B.items():
        m, _x = _b_fit(V, y, tr, kat, oz, dino)
        m.update({"n": int(tr.sum()), "pozitif": int(y[tr].sum())})
        out["dukkan_mi"][ad] = m
        print(f"B[{ad}] C={m['C']} iç OOF AUC {m['ic_auc']} eşik {m['esik']}")
    H = V["hedef"]
    ci = V["cift"]
    yc = np.array([H[i] is not None and H[i] == H[j] for i, j, _ in ci], dtype=int)
    et = np.array([H[i] is not None and H[j] is not None and not (altin[i] or altin[j]) for i, j, _ in ci])
    Xc = _matris([o for _, _, o in ci], oto.OZ_A)
    kc = np.array([min(kat[i], kat[j]) for i, j, _ in ci])
    q = np.zeros(et.sum())
    for f in range(KAT):
        mm = _lr_fit(Xc[et][kc[et] != f], yc[et][kc[et] != f], 1.0)
        q[kc[et] == f] = _lr_p(mm, Xc[et][kc[et] == f])
    ma = _lr_fit(Xc[et], yc[et], 1.0)
    ma.update({"ozellik": oto.OZ_A, "esik": esik_sec_a(yc[et], q), "oof_auc": round(_auc(yc[et], q), 4),
               "n": int(et.sum()), "pozitif": int(yc[et].sum())})
    out["birlestir"] = ma
    print(f"A OOF AUC {ma['oof_auc']} eşik {ma['esik']}")
    rp = RAPOR_YOL + ".json"
    if os.path.exists(rp):
        with _open(rp, encoding="utf-8") as f:
            r = json.load(f)
        out["metrik"] = {"rapor": "_egitim/otomatik_suzme_rapor.json", "rapor_veri_sha256": r.get("veri_sha256"),
                         "B_hedef_nokta": r["B"]["hedef_nokta"], "A": {k: r["A"][k] for k in ("auc", "esik")},
                         "envanter": {k: v["envanter"] for k, v in r["senaryo"].items()}}
    os.makedirs(oto.MODEL_KL, exist_ok=True)
    with _guvenli_open(oto.MODEL_YOL, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    print("yazıldı:", oto.MODEL_YOL)


if __name__ == "__main__":
    {"egit": egit, "degerlendir": degerlendir}[sys.argv[1] if len(sys.argv) > 1 else "degerlendir"]()
