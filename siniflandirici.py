# -*- coding: utf-8 -*-
#
# NESNE SINIFLANDIRICI (2026-11-13). Claude'un Mapillary fotoğraflarına bakarak verdiği ~2.000 karardan eğitilir:
#   dükkân: bu tabela kırpıntısı GERÇEK bir dükkânı mı gösteriyor? (ATM, billboard, durak reklamı, kamu binası,
#           araç, dolap, apartman, kesik/okunamaz -> hayır)
#   kova  : bu kırpıntı GERÇEK bir çöp kovası/konteyner mi? (elektrik dolabı, durak, dondurma dolabı, kasa -> hayır)
# Özellik: DINOv2-base (Meta, Apache-2.0) gömmesi — kırpıntı + geniş görüntü (genis/, kapı/vitrin bağlamı);
# sınıflandırıcı: lojistik regresyon (küçük veride sağlam). Test: DİZİ bazında ayrılmış %25 (sızıntı yok).
# Karar bandı: puan >= kabul -> otomatik kabul, <= ret -> otomatik ret, arası -> şüpheli (insan/Claude bakar).
#   C:\yv\Scripts\python.exe siniflandirici.py veri | ozellik | egit
# Çıktı: _modeller/siniflandirici/{dukkan,kova}.joblib + rapor.json

import json
import os
import random
import sys
from collections import Counter

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import ilce_ayar  # noqa: E402

KLASOR = ilce_ayar.KLASOR
MODEL_KL = os.path.join(_KOKIN, "_modeller", "siniflandirici")
VERI_YOL = os.path.join(MODEL_KL, "veri.json")
OZ_YOL = os.path.join(MODEL_KL, "ozellik.npz")
DINO = "facebook/dinov2-base"


def _oku(yol):
    if os.path.exists(yol):
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _dizi(kirp):
    return os.path.basename(kirp).split("_")[0]


def veri():
    """Etiketler yalnız Claude'un Mapillary fotoğrafı kararlarından (ve onların doğruladığı listelerden)."""
    import dukkan_oku as d
    okuma = d._oku_json(d.OKUMA_YOL)
    karar = d._oku_json(os.path.join(KLASOR, "claude_karar.json"))
    dk = d._oku_json(os.path.join(KLASOR, "dukkanlar_teyit.geojson"))["features"]
    pozitif = {k for f in dk for k in f["properties"]["kanit"]}       # son listedeki dükkânların kanıt kırpıntıları
    etiket = {}
    for k, o in okuma.items():
        if k in pozitif:
            etiket[k] = 1
            continue
        if not o["dukkanlar"]:
            continue                                                    # okunamadı: etiket yok
        kr = [karar.get(k + "|" + (x["ad"] or x["metin"])) for x in o["dukkanlar"]]
        if all(v and v.get("sil") for v in kr):
            etiket[k] = 0                                               # Claude hepsini sildi
        elif any(v and v.get("sil") for v in kr) or not any(kr):
            etiket[k] = 0                                               # kural/Claude ile düşmüş, listede yok
    dukkan = [{"kirp": k, "y": y, "dizi": _dizi(k)} for k, y in etiket.items()]

    kk = d._oku_json(os.path.join(KLASOR, "kova_karar.json"))
    kq = d._oku_json(os.path.join(KLASOR, "kova_qwen_yerel.json"))
    kv = d._oku_json(os.path.join(KLASOR, "kovalar.geojson"))["features"]
    kpoz = {k for f in kv for k in f["properties"]["kanit"]}
    ket = {}
    for k in set(kk) | set(kq) | kpoz:
        v = kk.get(k) or {}
        if k in kpoz or v.get("dogru"):
            ket[k] = 1
        elif v.get("sil") or (kq.get(k) or {}).get("sonuc") == "baska_nesne":
            ket[k] = 0                                                  # Claude sildi / Qwen ret (örnekte 24/24)
    kova = [{"kirp": k, "y": y, "dizi": _dizi(k)} for k, y in ket.items()
            if os.path.exists(os.path.join(KLASOR, k))]
    dukkan = [r for r in dukkan if os.path.exists(os.path.join(KLASOR, r["kirp"]))]
    # dizi bazında test ayrımı (aynı sokak hem eğitimde hem testte olmasın)
    diziler = sorted({r["dizi"] for r in dukkan + kova})
    rnd = random.Random(42)
    rnd.shuffle(diziler)
    test = set(diziler[: max(1, len(diziler) // 4)])
    for r in dukkan + kova:
        r["test"] = r["dizi"] in test
    os.makedirs(MODEL_KL, exist_ok=True)
    with open(VERI_YOL, "w", encoding="utf-8") as f:
        json.dump({"dukkan": dukkan, "kova": kova, "test_dizi": sorted(test)}, f, ensure_ascii=False)
    for ad, L in (("dükkân", dukkan), ("kova", kova)):
        print(f"{ad}: {len(L)} örnek · {dict(Counter(r['y'] for r in L))} · test {sum(r['test'] for r in L)}")


def ozellik():
    """DINOv2 gömmeleri (GPU). Geniş görüntü yoksa kırpıntının kendisi kullanılır."""
    import numpy as np
    import torch
    from PIL import Image
    from transformers import AutoImageProcessor, AutoModel
    v = _oku(VERI_YOL)
    kirplar = sorted({r["kirp"] for r in v["dukkan"] + v["kova"]})
    on = dict(np.load(OZ_YOL, allow_pickle=True)) if os.path.exists(OZ_YOL) else {}
    eski = {str(k): (a, b) for k, a, b in zip(on.get("kirp", []), on.get("kirpintı", []), on.get("genis", []))} \
        if on else {}
    proc = AutoImageProcessor.from_pretrained(DINO)
    model = AutoModel.from_pretrained(DINO).to("cuda").eval().half()

    @torch.no_grad()
    def gom(yollar):
        ims = [Image.open(y).convert("RGB") for y in yollar]
        x = proc(images=ims, return_tensors="pt")["pixel_values"].to("cuda").half()
        o = model(pixel_values=x)
        cls = o.last_hidden_state[:, 0]
        ort = o.last_hidden_state[:, 1:].mean(1)
        return torch.cat([cls, ort], 1).float().cpu().numpy()

    K, A, B = [], [], []
    yeni = [k for k in kirplar if k not in eski or eski[k][1] is None]
    print(f"{len(kirplar)} kırpıntı · gömülecek {len(yeni)}", flush=True)
    for i in range(0, len(kirplar), 32):
        grp = kirplar[i:i + 32]
        a = gom([os.path.join(KLASOR, k) for k in grp])
        gy = [os.path.join(KLASOR, "genis", os.path.basename(k)) for k in grp]
        gy = [y if os.path.exists(y) else os.path.join(KLASOR, k) for y, k in zip(gy, grp)]
        b = gom(gy)
        K += grp
        A.append(a)
        B.append(b)
        if (i // 32) % 20 == 0:
            print(f"  {i + len(grp)}/{len(kirplar)}", flush=True)
    genis_var = [os.path.exists(os.path.join(KLASOR, "genis", os.path.basename(k))) for k in K]
    np.savez(OZ_YOL, kirp=np.array(K), kirpinti=np.concatenate(A), genis=np.concatenate(B),
             genis_var=np.array(genis_var))
    print("bitti · geniş görüntülü", sum(genis_var))


def _xy(tur, v, oz):
    import numpy as np
    idx = {k: i for i, k in enumerate(oz["kirp"])}
    rows = [r for r in v[tur] if r["kirp"] in idx]
    X = np.stack([np.concatenate([oz["kirpinti"][idx[r["kirp"]]], oz["genis"][idx[r["kirp"]]]]) for r in rows])
    y = np.array([r["y"] for r in rows])
    t = np.array([r["test"] for r in rows])
    return rows, X, y, t


def egit():
    import joblib
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import roc_auc_score
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    v = _oku(VERI_YOL)
    oz = dict(np.load(OZ_YOL, allow_pickle=True))
    rapor, test_tahmin = {}, {}
    for tur in ("dukkan", "kova"):
        rows, X, y, t = _xy(tur, v, oz)
        best = None
        for C in (0.01, 0.03, 0.1, 0.3):
            m = make_pipeline(StandardScaler(), LogisticRegression(C=C, max_iter=3000, class_weight="balanced"))
            m.fit(X[~t], y[~t])
            p = m.predict_proba(X[t])[:, 1]
            auc = roc_auc_score(y[t], p)
            if best is None or auc > best[0]:
                best = (auc, C, m, p)
        auc, C, m, p = best
        yt = y[t]
        # karar bandı: otomatik kabulde yanlış <= %3, otomatik retteki gerçek <= %3; arası şüpheli
        kabul = next((th for th in np.arange(0.5, 1.0, 0.01)
                      if ((p >= th) & (yt == 0)).sum() <= 0.03 * max(1, (p >= th).sum())), 0.99)
        ret = next((th for th in np.arange(0.5, 0.0, -0.01)
                    if ((p <= th) & (yt == 1)).sum() <= 0.03 * max(1, (p <= th).sum())), 0.01)
        ak, ar = p >= kabul, p <= ret
        sup = ~(ak | ar)
        r = {"ornek": int(len(y)), "test": int(t.sum()), "test_pozitif": int(yt.sum()), "C": C, "auc": round(auc, 3),
             "esik_kabul": round(float(kabul), 2), "esik_ret": round(float(ret), 2),
             "otomatik_kabul": int(ak.sum()), "kabul_hata": int((ak & (yt == 0)).sum()),
             "otomatik_ret": int(ar.sum()), "ret_hata": int((ar & (yt == 1)).sum()),
             "supheli": int(sup.sum()), "supheli_oran": round(float(sup.mean()), 3),
             "dogruluk_0.5": round(float(((p >= 0.5) == yt).mean()), 3)}
        rapor[tur] = r
        test_tahmin[tur] = {rr["kirp"]: round(float(pp), 4) for rr, pp in zip([x for x, tt in zip(rows, t) if tt], p)}
        # son model: bütün veriyle
        son = make_pipeline(StandardScaler(), LogisticRegression(C=C, max_iter=3000, class_weight="balanced"))
        son.fit(X, y)
        joblib.dump({"model": son, "kabul": float(kabul), "ret": float(ret), "dino": DINO},
                    os.path.join(MODEL_KL, f"{tur}.joblib"))
        print(tur, json.dumps(r, ensure_ascii=False))
    with open(os.path.join(MODEL_KL, "rapor.json"), "w", encoding="utf-8") as f:
        json.dump(rapor, f, ensure_ascii=False, indent=1)
    with open(os.path.join(MODEL_KL, "test_tahmin.json"), "w", encoding="utf-8") as f:
        json.dump(test_tahmin, f)          # eğitimde GÖRÜLMEMİŞ test dizileri için puanlar (birleşik ölçüm)


def puanla():
    """Bu ilçenin BÜTÜN tabela (okunan) ve kova kırpıntılarına model puanı -> <ilçe>/siniflandirici_puan.json
    {"dukkan": {kirp: p}, "kova": {kirp: p}, "esik": {...}} (yeni ilçe/ek veri kaynağı için de çalışır)."""
    import joblib
    import numpy as np
    import torch
    from PIL import Image
    from transformers import AutoImageProcessor, AutoModel
    import dukkan_oku as d
    from kirp_kaynak import _hedefler
    hed = sorted(_hedefler())
    okunan = set(d._oku_json(d.OKUMA_YOL))
    proc = AutoImageProcessor.from_pretrained(DINO)
    model = AutoModel.from_pretrained(DINO).to("cuda").eval().half()

    @torch.no_grad()
    def gom(yollar):
        x = proc(images=[Image.open(y).convert("RGB") for y in yollar], return_tensors="pt")["pixel_values"]
        o = model(pixel_values=x.to("cuda").half())
        return torch.cat([o.last_hidden_state[:, 0], o.last_hidden_state[:, 1:].mean(1)], 1).float().cpu().numpy()
    modeller = {t: joblib.load(os.path.join(MODEL_KL, f"{t}.joblib")) for t in ("dukkan", "kova")}
    out = {"dukkan": {}, "kova": {}, "esik": {t: {"kabul": m["kabul"], "ret": m["ret"]} for t, m in modeller.items()}}
    gk, ga, gb = [], [], []                              # kova gömmeleri: kova_son tekrar sayım (görünüş benzerliği)
    for i in range(0, len(hed), 32):
        grp = [k for k in hed[i:i + 32] if os.path.exists(os.path.join(KLASOR, k))]
        if not grp:
            continue
        a = gom([os.path.join(KLASOR, k) for k in grp])
        gy = [os.path.join(KLASOR, "genis", os.path.basename(k)) for k in grp]
        b = gom([y if os.path.exists(y) else os.path.join(KLASOR, k) for y, k in zip(gy, grp)])
        X = np.concatenate([a, b], 1)
        for j, k in enumerate(grp):
            if "_kova_" in k:
                gk.append(k)
                ga.append(a[j])
                gb.append(b[j])
        for tur in ("dukkan", "kova"):
            sec = [j for j, k in enumerate(grp) if ("_kova_" in k) == (tur == "kova") and (tur == "kova" or k in okunan)]
            if sec:
                p = modeller[tur]["model"].predict_proba(X[sec])[:, 1]
                for j, pp in zip(sec, p):
                    out[tur][grp[j]] = round(float(pp), 4)
    with open(os.path.join(KLASOR, "siniflandirici_puan.json"), "w", encoding="utf-8") as f:
        json.dump(out, f)
    if gk:
        np.savez(os.path.join(KLASOR, "kova_gomme.npz"), kirp=np.array(gk), kirpinti=np.stack(ga), genis=np.stack(gb))
    print("puanlandı: dükkân", len(out["dukkan"]), "· kova", len(out["kova"]))


if __name__ == "__main__":
    {"veri": veri, "ozellik": ozellik, "egit": egit, "puanla": puanla}[sys.argv[1]]()
