# -*- coding: utf-8 -*-
#
# DÜKKÂN AD SINIFLANDIRICISI (2026-11-17; kullanıcı: "1. yolu yap"). Görüntü tek başına yetmedi (AUC 0.70):
# karar YAZIYA bağlı (Castrol logo mu, "Yıldız Market" dükkân adı mı). Birim = okunan HER AD (kırpıntı|ad).
# Doğru cevap: Claude'un Mapillary fotoğraflarından verdiği kararlar (sil / ad düzelt / doğru) + son listenin kanıtı.
# Özellikler:
#   yazı    : karakter 2-4 gram TF-IDF (ad + tabela metni)
#   kurallar: uzunluk, kelime sayısı, rakam, genel/sektör kelime oranı, ATM, ilan/konut, fiyat, kesik, mahalle adı,
#             tamamı büyük harf mi, aynı kırpıntıdaki ad sayısı
#   çoklu görüntü: aynı ad 60 m içinde KAÇ AYRI kırpıntıda okundu (tek fotoğraf hatası mı, sağlam ad mı)
#   görüntü : DINOv2 kırpıntı + geniş görüntü gömmesi (PCA 48)
# Model: lojistik regresyon (seyrek + yoğun). Test: DİZİ bazında ayrılmış (siniflandirici.py ile aynı test dizileri).
# Bant: puan >= kabul -> otomatik kabul, <= ret -> otomatik ret, arası -> şüpheli (gözle kontrol).
#   C:\yv\Scripts\python.exe dukkan_model.py egit      -> _modeller/siniflandirici/dukkan_ad.joblib + rapor
#   C:\yv\Scripts\python.exe dukkan_model.py puanla    -> <ilçe>/dukkan_ad_puan.json {kirp|ad: p}

import json
import os
import sys
from collections import Counter, defaultdict

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import dukkan_oku as d  # noqa: E402

MK = os.path.join(_KOKIN, "_modeller", "siniflandirici")
MODEL_YOL = os.path.join(MK, "dukkan_ad.joblib")
PUAN_YOL = os.path.join(d.KLASOR, "dukkan_ad_puan.json")
YAKIN_M = 60.0
# KAPALI DEVRE (2026-12-01, Aşama A bulgusu A4-1): etiketler Claude kararından (claude_karar.json + Claude'lu son
# liste) gelir -> bu model ve çıktısı (dukkan_ad_puan.json) "legacy_claude"dır. Claude'lu hatta kontrol SIRASI için
# okunur; Claude'suz/otomatik karara GİRMEZ (otomatik_mod.CLAUDE_SIZAN_DOSYALAR). Claude'suz yeniden eğitim yok:
# kural-kesin türler bu modelin özniteliği (döngüsel etiket) ve adın doğru okunup okunmadığını söylemez; insan altın
# seti (294 kayıt, 2 dükkân_değil) bağımsız ölçüm kümesidir, eğitime harcanamaz.
ETIKET_KAYNAK = "claude_offline"
LEGACY_CLAUDE = True
OTOMATIK_EK = "_otomatik"


def _otomatik_klasor_mu():
    return os.path.normcase(os.path.abspath(d.KLASOR)).rstrip("\\/").endswith(OTOMATIK_EK)


def _ad(x):
    return x["ad"] or x["metin"] or ""


def kayitlar():
    """Bütün okunan adlar + bağlam (etiketsiz). [{anahtar, kirp, dizi, ad, metin, kesik, n_kirp, lat, lon}]"""
    yer, okuma = d._oku_json(d.YER_YOL), d._oku_json(d.OKUMA_YOL)
    out = []
    for k, o in okuma.items():
        y = yer.get(o.get("yer") or "")
        if not y:
            continue
        for x in o["dukkanlar"]:
            if not _ad(x):
                continue
            out.append({"anahtar": k + "|" + _ad(x), "kirp": k, "dizi": os.path.basename(k).split("_")[0],
                        "ad": _ad(x), "metin": x.get("metin") or "", "kesik": bool(x.get("kesik")),
                        "n_kirp": len(o["dukkanlar"]), "lat": y["lat"], "lon": y["lon"],
                        "norm": " ".join(d._norm(_ad(x)))})
    # çoklu görüntü: aynı/benzer ad 60 m içinde kaç AYRI kırpıntıda okundu
    hucre = defaultdict(list)
    for i, r in enumerate(out):
        hucre[(round(r["lat"] / 0.0006), round(r["lon"] / 0.0008))].append(i)
    for r in out:
        hx, hy = round(r["lat"] / 0.0006), round(r["lon"] / 0.0008)
        kirps = set()
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in hucre.get((hx + dx, hy + dy), []):
                    s = out[j]
                    if s["kirp"] != r["kirp"] and d._m((r["lat"], r["lon"]), (s["lat"], s["lon"])) <= YAKIN_M \
                            and len(r["norm"]) >= 3 and d._ayni(r["norm"], s["norm"]):
                        kirps.add(s["kirp"])
        r["coklu"] = len(kirps)
    return out


def etiketler():
    """{anahtar: 0/1} yalnız Claude'un karar verdiği ya da son listede kanıt olan adlar.
    KAYNAK: ETIKET_KAYNAK ("claude_offline") — kapalı devre etiket; otomatik/Claude'suz karar için kullanılmaz."""
    karar = d._oku_json(os.path.join(d.KLASOR, "claude_karar.json"))
    dk = d._oku_json(os.path.join(d.KLASOR, "dukkanlar_teyit.geojson"))["features"]
    okuma = d._oku_json(d.OKUMA_YOL)
    et = {}
    for k, v in karar.items():
        if isinstance(v, dict) and "|" in k:
            et[k] = 0 if v.get("sil") else 1
    for f in dk:                                           # son listedeki adın kanıt kırpıntılarındaki okuması
        a = " ".join(d._norm(f["properties"]["ad"]))
        for k in f["properties"]["kanit"]:
            for x in okuma.get(k, {}).get("dukkanlar", []):
                if d._ayni(a, " ".join(d._norm(_ad(x)))):
                    et.setdefault(k + "|" + _ad(x), 1)
    return et


def _yogun(r, mahalle_ad):
    import re
    a, m = r["norm"], " ".join(d._norm(r["metin"]))
    t = a.split()
    genel = sum(1 for w in t if w in d.GENEL) / max(1, len(t))
    sektor = sum(1 for w in t if w in d.SEKTOR) / max(1, len(t))
    harf = [c for c in r["ad"] if c.isalpha()]
    try:
        from okuma_v2 import ATM
    except Exception:
        ATM = re.compile(r"\b(atm|bankamatik)\b")
    return [len(a), len(t), sum(c.isdigit() for c in r["ad"]) / max(1, len(r["ad"])), genel, sektor,
            float(bool(ATM.search(a) or ATM.search(m))), float(d._dukkan_degil(a, r["metin"])),
            float(bool(d.FIYAT.search(r["ad"]))), float(r["kesik"]), float(a in mahalle_ad),
            float(bool(harf) and all(c.isupper() for c in harf)), float(len(a) < 5), r["n_kirp"],
            min(r["coklu"], 6), float(r["coklu"] == 0), len(m) / max(1, len(a))] + _v2_ozellik(r)


_V2 = None


def _v2_ozellik(r):
    """Qwen v2 (kırpıntı + geniş görüntü) cevabı: nesne türü (one-hot) + bu adın rolü + v2 kabul etti mi.
    v2 okuması yoksa hepsi 0 ve 'yok' bayrağı 1."""
    global _V2
    import okuma_v2 as v2
    if _V2 is None:
        _V2 = d._oku_json(v2.SONUC_YOL)
    c = _V2.get(r["kirp"])
    nes = [0.0] * len(v2.NESNE)
    rol = [0.0] * len(v2.ROL)
    if not c:
        return nes + rol + [0.0, 0.0, 1.0]
    nes[v2.NESNE.index(c["nesne"])] = 1.0
    es = [x for x in c["yazilar"] if d._ayni(r["norm"], " ".join(d._norm(x["metin"])))]
    for x in es:
        rol[v2.ROL.index(x["rol"])] = 1.0
    kabul = any(d._ayni(r["norm"], " ".join(d._norm(x["metin"]))) for x in v2.karar(c))
    return nes + rol + [float(bool(es)), float(kabul), 0.0]


def _goruntu(kirplar):
    import numpy as np
    oz = dict(np.load(os.path.join(MK, "ozellik.npz"), allow_pickle=True))
    idx = {str(k): i for i, k in enumerate(oz["kirp"])}
    dim = oz["kirpinti"].shape[1] + oz["genis"].shape[1]
    X = np.zeros((len(kirplar), dim), dtype="float32")
    var = np.zeros(len(kirplar), dtype=bool)
    for j, k in enumerate(kirplar):
        if k in idx:
            X[j] = np.concatenate([oz["kirpinti"][idx[k]], oz["genis"][idx[k]]])
            var[j] = True
    return X, var


def _mahalle_ad():
    return {" ".join(t for t in d._norm(a) if t not in ("mahallesi", "mahellesi", "mehallesi"))
            for a, _ in d.ilce_ayar.sinir()[1]}


class Model:
    """TF-IDF (yazı) + yoğun (kurallar, çoklu görüntü) + PCA(görüntü) -> lojistik regresyon."""

    def __init__(self, C=1.0, goruntu=True):
        self.C, self.goruntu = C, goruntu

    def _X(self, R, img, fit=False):
        import numpy as np
        from scipy import sparse
        metin = [r["norm"] + " | " + " ".join(d._norm(r["metin"]))[:200] for r in R]
        Y = np.array([_yogun(r, self.mah) for r in R], dtype="float32")
        if fit:
            from sklearn.feature_extraction.text import TfidfVectorizer
            from sklearn.preprocessing import StandardScaler
            self.tf = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), min_df=2, sublinear_tf=True)
            self.tf.fit(metin)
            self.sc = StandardScaler().fit(Y)
        parca = [self.tf.transform(metin), sparse.csr_matrix(self.sc.transform(Y))]
        if self.goruntu:
            X, var = img
            if fit:
                from sklearn.decomposition import PCA
                from sklearn.preprocessing import StandardScaler
                self.pca = PCA(48, random_state=0).fit(X[var])
                self.sc2 = StandardScaler().fit(self.pca.transform(X[var]))
            Z = self.sc2.transform(self.pca.transform(X)) * var[:, None]
            parca.append(sparse.csr_matrix(Z.astype("float32")))
        return sparse.hstack(parca).tocsr()

    def fit(self, R, img, y):
        from sklearn.linear_model import LogisticRegression
        self.mah = _mahalle_ad()
        X = self._X(R, img, fit=True)
        self.lr = LogisticRegression(C=self.C, max_iter=5000, class_weight="balanced").fit(X, y)
        return self

    def proba(self, R, img):
        return self.lr.predict_proba(self._X(R, img))[:, 1]


def egit():
    import joblib
    import numpy as np
    from sklearn.metrics import roc_auc_score
    if _otomatik_klasor_mu():
        raise SystemExit("dukkan_model: Claude etiketli (claude_offline) model otomatik mod klasöründe eğitilmez")
    R = kayitlar()
    et = etiketler()
    test_dizi = set(d._oku_json(os.path.join(MK, "veri.json")).get("test_dizi", []))
    L = [r for r in R if r["anahtar"] in et]
    y = np.array([et[r["anahtar"]] for r in L])
    t = np.array([r["dizi"] in test_dizi for r in L])
    img = _goruntu([r["kirp"] for r in L])
    print(f"etiketli ad {len(L)} · {dict(Counter(y.tolist()))} · test {t.sum()} (dizi bazlı)")
    tr = [r for r, tt in zip(L, t) if not tt]
    te = [r for r, tt in zip(L, t) if tt]
    img_tr, img_te = (img[0][~t], img[1][~t]), (img[0][t], img[1][t])
    sonuc = []
    for gor in (False, True):
        for C in (0.1, 0.3, 1.0, 3.0):
            m = Model(C, gor).fit(tr, img_tr, y[~t])
            p = m.proba(te, img_te)
            sonuc.append((roc_auc_score(y[t], p), C, gor, p))
            print(f"  görüntü={gor} C={C}: AUC {sonuc[-1][0]:.3f}")
    auc, C, gor, p = max(sonuc, key=lambda s: s[0])
    yt = y[t]
    # temel çizgi: eski kurallar (tekil filtreleri) = hepsini kabul edip kuralla atmak
    kural = np.array([0.0 if (len(r["norm"]) < 3 or set(r["norm"].split()) <= d.GENEL
                              or d._dukkan_degil(r["norm"], r["metin"])) else 1.0 for r in te])
    def bant(p, hedef=0.05):
        kabul = next((th for th in np.arange(0.5, 1.0, 0.01)
                      if ((p >= th) & (yt == 0)).sum() <= hedef * max(1, (p >= th).sum())), 0.99)
        ret = next((th for th in np.arange(0.5, 0.0, -0.01)
                    if ((p <= th) & (yt == 1)).sum() <= hedef * max(1, (p <= th).sum())), 0.01)
        return float(kabul), float(ret)
    kabul, ret = bant(p)
    ak, ar = p >= kabul, p <= ret
    rapor = {"etiketli": len(L), "test": int(t.sum()), "test_dogru_dukkan": int(yt.sum()), "C": C, "goruntu": gor,
             "auc": round(auc, 3), "esik_kabul": round(kabul, 2), "esik_ret": round(ret, 2),
             "otomatik_kabul": int(ak.sum()), "kabul_hata": int((ak & (yt == 0)).sum()),
             "otomatik_ret": int(ar.sum()), "ret_hata": int((ar & (yt == 1)).sum()),
             "supheli": int((~(ak | ar)).sum()),
             "eski_kural_dogruluk": round(float((kural == yt).mean()), 3),
             "eski_kural_kabul_edilenlerde_dogru": round(float(yt[kural == 1].mean()), 3),
             "model_dogruluk_0.5": round(float(((p >= 0.5) == yt).mean()), 3),
             "etiket_kaynak": ETIKET_KAYNAK, "legacy_claude": LEGACY_CLAUDE}
    print(json.dumps(rapor, ensure_ascii=False, indent=1))
    son = Model(C, gor).fit(L, img, y)
    joblib.dump({"model": son, "kabul": kabul, "ret": ret, "etiket_kaynak": ETIKET_KAYNAK,
                 "legacy_claude": LEGACY_CLAUDE}, MODEL_YOL)
    r0 = d._oku_json(os.path.join(MK, "rapor.json"))
    r0["dukkan_ad"] = rapor
    with open(os.path.join(MK, "rapor.json"), "w", encoding="utf-8") as f:
        json.dump(r0, f, ensure_ascii=False, indent=1)
    with open(os.path.join(MK, "dukkan_ad_test.json"), "w", encoding="utf-8") as f:
        json.dump({r["anahtar"]: [round(float(pp), 4), int(yy)] for r, pp, yy in zip(te, p, yt)}, f,
                  ensure_ascii=False)


def puanla():
    import joblib
    if _otomatik_klasor_mu():
        raise SystemExit("dukkan_model: Claude etiketli (claude_offline) model otomatik mod klasörünü puanlamaz")
    m = joblib.load(MODEL_YOL)
    R = kayitlar()
    p = m["model"].proba(R, _goruntu([r["kirp"] for r in R]))
    # eski joblib'lerde alan yok: hepsi Claude etiketlidir (legacy_claude)
    out = {"esik": {"kabul": m["kabul"], "ret": m["ret"]},
           "kaynak": m.get("etiket_kaynak", ETIKET_KAYNAK), "legacy_claude": m.get("legacy_claude", LEGACY_CLAUDE),
           "puan": {r["anahtar"]: round(float(pp), 4) for r, pp in zip(R, p)}}
    with open(PUAN_YOL, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    print("puanlanan ad", len(R))


if __name__ == "__main__":
    {"egit": egit, "puanla": puanla}[sys.argv[1]]()
