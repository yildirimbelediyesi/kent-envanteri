# -*- coding: utf-8 -*-
#
# KOVA SON LİSTESİ (2026-11-13; Claude'un 69 kova çifti gözle kontrolünden çıkan kurallar)
#   1 ilçe sınırı dışı atılır (ilce_ayar)
#   2 Claude kararı (kova_karar.json): sil -> atılır; dogru -> Qwen ne derse desin kalır; birlestir -> tek kayıt
#   3 Qwen (kova_yerel.py): baska_nesne -> atılır (elektrik panosu, durak, tabela direği, billboard, palet...)
#                           goremiyorum -> "supheli" işaretiyle kalır (Claude bakar)
#   4 TEKRAR SAYIM: aynı nesne farklı çekimlerden birkaç metre kaymış konumla gelir (gözle: 3-6 m çiftlerinin
#     yaklaşık yarısı aynı kova). Aynı biçim (ya da biçimi bilinmeyen) kovalar BIRLESTIR_M içinde zincirle tek
#     kayda iner; farklı biçimler (ör. mavi geri dönüşüm kutusu + metal konteyner) yan yana olsa da ayrı kalır.
# Çıktı: <ilçe klasörü>/kovalar.geojson  (biçim, kategori, teyit, mahalle, Mapillary + Google Maps bağlantısı)
#   python kova_son.py

import os
import sys
from collections import Counter

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import dukkan_oku as d  # noqa: E402

CIKTI = os.path.join(d.KLASOR, "kovalar.geojson")
# 2026-11-17 Claude'un 58 kova çifti etiketiyle seçildi (doğruluk %52 -> %81): 10 m içinde, biçim aynı ya da
# bilinmiyor VE görünüş (DINOv2 kırpıntı+geniş) benzerliği >= BENZERLIK -> aynı kova. Gömme yoksa eski kural.
BIRLESTIR_M = 10.0
BELIRSIZ_M = 10.0
BENZERLIK = 0.4
ESKI_BIRLESTIR_M, ESKI_BELIRSIZ_M = 6.0, 2.5


def _gommeler():
    """{kirp: birim vektör} — eğitim özellikleri + ilçe puanlama gömmeleri (siniflandirici.py puanla)."""
    import numpy as np
    out = {}
    for yol, a in ((os.path.join(_KOKIN, "_modeller", "siniflandirici", "ozellik.npz"), ("kirpinti", "genis")),
                   (os.path.join(d.KLASOR, "kova_gomme.npz"), ("kirpinti", "genis"))):
        if os.path.exists(yol):
            z = dict(np.load(yol, allow_pickle=True))
            E = np.concatenate([z[a[0]], z[a[1]]], 1)
            E = E / np.linalg.norm(E, axis=1, keepdims=True)
            out.update({str(k): e for k, e in zip(z["kirp"], E)})
    return out


def main():
    g = d._oku_json(os.path.join(d.KLASOR, "nesneler.geojson"))["features"]
    karar = d._oku_json(os.path.join(d.KLASOR, "kova_karar.json"))
    qwen = d._oku_json(os.path.join(d.KLASOR, "kova_qwen_yerel.json"))
    puan_v = d._oku_json(os.path.join(d.KLASOR, "siniflandirici_puan.json"))
    puan, esik = puan_v.get("kova", {}), (puan_v.get("esik") or {}).get("kova", {})
    say = Counter()
    kayit = []
    import haiku_sinyal                       # yalnız dosyayı okur; HAIKU_ACIK=1 değilse {}
    haiku_kova = haiku_sinyal.kova_oku_sinyal()
    for f in g:
        p = f["properties"]
        if p["sinif"] != "kova":
            continue
        lon, lat = f["geometry"]["coordinates"]
        if not d.ilce_ayar.icinde(lon, lat):
            say["ilce_disi"] += 1
            continue
        k = p["kirp"]
        haiku_not = False
        kr, q = karar.get(k) or {}, qwen.get(k) or {}
        if kr.get("sil"):
            say["claude_sildi"] += 1
            continue
        # 2026-11-13 birleşik karar (kova_test.py: hata %10 -> %3): sınıflandırıcı emin -> karar; arası Qwen;
        # çelişki / Qwen göremiyorum -> şüpheli. Claude kararı her şeyin önündedir.
        if kr.get("dogru"):
            teyit = "claude_gozle"
        elif k in puan:
            from kova_test import birlesik
            b = birlesik(puan[k], q, esik.get("kabul", 0.92), esik.get("ret", 0.01))
            if b == 0:
                say["model_kova_degil"] += 1
                continue
            teyit = "model_kova" if b == 1 else "supheli"
        elif q.get("sonuc") == "baska_nesne":
            say["qwen_kova_degil"] += 1
            continue
        elif q.get("sonuc") == "cop_kovasi":
            teyit = "qwen_kova"
        elif q:
            teyit = "supheli"                      # goremiyorum / bozuk yanıt
            haiku_not = haiku_sinyal.kova_pozitif(haiku_kova.get(k))   # üçüncü sinyal NOTU (tek kare tek başına kabul/atma YAPMAZ)
        else:
            teyit = "sorulmadi"
        kayit.append({"kirp": k, "lat": lat, "lon": lon, "gozlem": int(p.get("gozlem") or 1),
                      "foto_id": p.get("foto_id"), "bicim": kr.get("bicim") or q.get("bicim"),
                      "kategori": q.get("category"), "teyit": teyit, "birlestir": kr.get("birlestir"),
                      "haiku": haiku_not})

    # tekrar sayım: Claude birleştirmesi + aynı biçim BIRLESTIR_M içinde (union-find)
    gom = _gommeler()
    ana = list(range(len(kayit)))

    def bul(i):
        while ana[i] != i:
            ana[i] = ana[ana[i]]
            i = ana[i]
        return i
    sira = {r["kirp"]: i for i, r in enumerate(kayit)}
    for i, r in enumerate(kayit):
        if r["birlestir"] in sira:
            ana[bul(i)] = bul(sira[r["birlestir"]])
    for i, a in enumerate(kayit):
        for j in range(i + 1, len(kayit)):
            b = kayit[j]
            if abs(a["lat"] - b["lat"]) > 0.0001:
                continue
            m = d._m((a["lat"], a["lon"]), (b["lat"], b["lon"]))
            belirsiz = a["bicim"] in (None, "diger") or b["bicim"] in (None, "diger")
            ea, eb = gom.get(a["kirp"]), gom.get(b["kirp"])
            if ea is not None and eb is not None:
                if (belirsiz or a["bicim"] == b["bicim"]) and m <= BIRLESTIR_M and float(ea @ eb) >= BENZERLIK:
                    ana[bul(i)] = bul(j)
                continue
            # 2026-11-13 gözle kontrol: biçimi belirsiz nesne 6 m'de farklı kovaya katılıyordu (mavi kumbara +
            # konteyner, direk kovası + kutu) -> belirsizse yalnız BELIRSIZ_M; aynı biçim BIRLESTIR_M
            if (not belirsiz and a["bicim"] == b["bicim"] and m <= ESKI_BIRLESTIR_M) or (belirsiz and m <= ESKI_BELIRSIZ_M):
                ana[bul(i)] = bul(j)
    gruplar = {}
    for i, r in enumerate(kayit):
        gruplar.setdefault(bul(i), []).append(r)
    oncelik = {"claude_gozle": 0, "model_kova": 1, "qwen_kova": 1, "supheli": 2, "haiku_coklu_kare": 2, "sorulmadi": 3}
    ozellik = []
    for grp in gruplar.values():
        en = min(grp, key=lambda r: (oncelik[r["teyit"]], -r["gozlem"]))
        # 2026-12-02 haiku_coklu_kare: DINOv2+konum grubunda >= 2 FARKLI Mapillary foto_id'de Haiku "çöp kovası" dediyse
        # (güven >= 0.6) ve grup başka kanıtla teyitli değilse. Tek kare = yalnız not (teyit "supheli" kalır).
        if en["teyit"] == "supheli" and len({r["foto_id"] for r in grp if r.get("haiku") and r["foto_id"]}) >= 2:
            en = dict(en, teyit="haiku_coklu_kare")
        lat = sum(r["lat"] for r in grp) / len(grp)
        lon = sum(r["lon"] for r in grp) / len(grp)
        bicim = Counter(r["bicim"] for r in grp if r["bicim"] not in (None, "diger")).most_common(1)
        ozellik.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": {
            "bicim": bicim[0][0] if bicim else en["bicim"], "kategori": en["kategori"], "teyit": en["teyit"],
            "mahalle": d.ilce_ayar.mahalle(lon, lat), "gozlem": sum(r["gozlem"] for r in grp),
            "kanit": sorted(r["kirp"] for r in grp),
            "mapillary": f"https://www.mapillary.com/app/?pKey={en['foto_id']}&focus=photo" if en["foto_id"] else None,
            "google_maps": f"https://www.google.com/maps/search/?api=1&query={lat:.6f},{lon:.6f}"}})
    d._yaz_json(CIKTI, {"type": "FeatureCollection", "features": ozellik})
    print(f"{len(kayit)} kova adayı -> {len(ozellik)} kova (tekrar birleşen {len(kayit) - len(ozellik)}) · "
          f"atılan {dict(say)} · teyit {dict(Counter(f['properties']['teyit'] for f in ozellik))} · "
          f"biçim {dict(Counter(f['properties']['bicim'] for f in ozellik))}")


if __name__ == "__main__":
    main()
