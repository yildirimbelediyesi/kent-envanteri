# -*- coding: utf-8 -*-
#
# ENVANTER ÖZ DENETİMİ — her çalıştırmanın sonunda (envanter.py son adımı). 2026-11-13 Claude gözle
# kontrolünde bulunan HER hata türü burada bir denetime dönüştü; başka ilçede de aynı denetimler çalışır.
#   PASS: sorun yok · WARN: insan/Claude bakmalı (liste rapora yazılır) · FAIL: çıktı kullanılmamalı
# Çıktı: <ilçe klasörü>/denetim.json
#   python envanter_kontrol.py [--ilce=... --il=...]

import json
import os
import re
import sys
from collections import Counter

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import dukkan_oku as d  # noqa: E402

TELEFON = re.compile(r"(\+?90|0)?\s?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{2}[\s.-]?\d{2}")


def main():
    sonuc, liste = [], {}

    def kayit(kod, durum, mesaj, ornek=None):
        sonuc.append({"kod": kod, "durum": durum, "mesaj": mesaj})
        if ornek:
            liste[kod] = ornek[:200]
        print(f"  [{durum}] {kod}: {mesaj}")

    print(f"{d.ilce_ayar.IL}/{d.ilce_ayar.ILCE} — {d.KLASOR}")
    dk_yol = os.path.join(d.KLASOR, "dukkanlar_teyit.geojson")
    dk = d._oku_json(dk_yol).get("features", []) if os.path.exists(dk_yol) else []
    kv_yol = os.path.join(d.KLASOR, "kovalar.geojson")
    kv = d._oku_json(kv_yol).get("features", []) if os.path.exists(kv_yol) else []

    # ---------- DÜKKÂN ----------
    if not dk:
        kayit("D0", "FAIL", "dukkanlar_teyit.geojson yok ya da boş")
    else:
        dis = [f["properties"]["ad"] for f in dk if not d.ilce_ayar.icinde(*f["geometry"]["coordinates"])]
        kayit("D1 sınır", "FAIL" if dis else "PASS", f"ilçe dışı dükkân {len(dis)}", dis)
        P = [(f["geometry"]["coordinates"][1], f["geometry"]["coordinates"][0],
              " ".join(d._norm(f["properties"]["ad"])), f["properties"]["ad"]) for f in dk]
        cift = [(a[3], b[3], round(d._m(a[:2], b[:2]))) for i, a in enumerate(P) for b in P[i + 1:]
                if abs(a[0] - b[0]) < 0.0003 and d._m(a[:2], b[:2]) <= 30 and d._ayni(a[2], b[2])]
        kayit("D2 mükerrer", "FAIL" if cift else "PASS", f"30 m içinde aynı ad çifti {len(cift)}", cift)
        kisisel = [f["properties"]["ad"] for f in dk if "metin" in f["properties"] or TELEFON.search(f["properties"]["ad"])]
        kayit("D3 kişisel veri", "FAIL" if kisisel else "PASS",
              f"ham metin alanı / telefonlu ad {len(kisisel)}", kisisel)
        degil = [f["properties"]["ad"] for f in dk if d._dukkan_degil(" ".join(d._norm(f["properties"]["ad"])), "")]
        kayit("D4 dükkân değil", "FAIL" if degil else "PASS", f"ilan/konut/ürün reklamı adı {len(degil)}", degil)
        yer, ok = d._oku_json(d.YER_YOL), d._oku_json(d.OKUMA_YOL)
        okunmamis = [k for v in yer.values() for k in v["kirpintilar"] if k not in ok]
        kayit("D5 okuma", "WARN" if okunmamis else "PASS", f"okunmamış tabela kırpıntısı {len(okunmamis)}",
              okunmamis)
        t = Counter(f["properties"]["teyit"] for f in dk)
        tek = [f["properties"]["ad"] for f in dk if f["properties"]["teyit"] == "tek_goruntu"]
        kayit("D6 teyit", "WARN" if len(tek) > 0.02 * len(dk) else "PASS",
              f"{len(dk)} dükkân {dict(t)} — tek görüntü (Claude bakmalı) {len(tek)}", tek)
        kesik = [f["properties"]["ad"] for f in dk if f["properties"].get("kesik")]
        kayit("D7 kesik ad", "WARN" if len(kesik) > 0.05 * len(dk) else "PASS", f"kesik okunmuş ad {len(kesik)}",
              kesik)

    # ---------- KOVA ----------
    if not kv:
        kayit("K0", "WARN", "kovalar.geojson yok (kova_yerel + kova_son çalışmadı)")
    else:
        dis = [f["properties"]["kanit"][0] for f in kv if not d.ilce_ayar.icinde(*f["geometry"]["coordinates"])]
        kayit("K1 sınır", "FAIL" if dis else "PASS", f"ilçe dışı kova {len(dis)}", dis)
        P = [(f["geometry"]["coordinates"][1], f["geometry"]["coordinates"][0], f["properties"]["bicim"],
              f["properties"]["kanit"][0]) for f in kv]
        cift = [(a[3], b[3]) for i, a in enumerate(P) for b in P[i + 1:]
                if abs(a[0] - b[0]) < 0.0001 and a[2] == b[2] and d._m(a[:2], b[:2]) <= 3]
        kayit("K2 mükerrer", "FAIL" if cift else "PASS", f"3 m içinde aynı biçim kova çifti {len(cift)}", cift)
        t = Counter(f["properties"]["teyit"] for f in kv)
        sorulmadi = [f["properties"]["kanit"][0] for f in kv if f["properties"]["teyit"] == "sorulmadi"]
        kayit("K3 doğrulama", "FAIL" if len(sorulmadi) > 0.05 * len(kv) else "PASS",
              f"{len(kv)} kova {dict(t)} — Qwen'e sorulmamış {len(sorulmadi)}", sorulmadi)
        sup = [f["properties"]["kanit"][0] for f in kv if f["properties"]["teyit"] == "supheli"]
        kayit("K4 şüpheli", "WARN" if sup else "PASS", f"Qwen 'göremiyorum' (Claude bakmalı) {len(sup)}", sup)
        kayit("K5 biçim", "PASS", str(dict(Counter(f["properties"]["bicim"] for f in kv))))

    # ---------- KAPSAMA ----------
    mah = [a for a, _ in d.ilce_ayar.sinir()[1]]
    dolu = Counter(d.ilce_ayar.mahalle(*f["geometry"]["coordinates"]) for f in dk + kv)
    bos = [a for a in mah if not dolu.get(a)]
    kayit("M1 kapsama", "WARN" if bos else "PASS",
          f"{len(mah)} mahalleden {len(mah) - len(bos)}'inde kayıt var; kayıtsız {len(bos)} (görüntü yok olabilir)", bos)

    genel = "FAIL" if any(s["durum"] == "FAIL" for s in sonuc) else (
        "WARN" if any(s["durum"] == "WARN" for s in sonuc) else "PASS")
    d._yaz_json(os.path.join(d.KLASOR, "denetim.json"), {"genel": genel, "denetimler": sonuc, "listeler": liste})
    print(f"GENEL: {genel}  ->  {os.path.join(d.KLASOR, 'denetim.json')}")
    return genel


if __name__ == "__main__":
    sys.exit(1 if main() == "FAIL" else 0)
