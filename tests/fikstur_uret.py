# -*- coding: utf-8 -*-
"""Uçtan uca test fikstürünü CANLI veriden bir kez üretir (tests/veri/mini + tests/veri/onbellek).

Yalnız bilinçli yenilemede çalıştırılır; çıktısı git'e girer. Test (uctan_uca_test.py) canlı veriye DOKUNMAZ.
Seçim: ad_duzeltme_testi.json'daki her hata sınıfından en çok 1 test; her testin yerinden (yaricap_m + 40 m)
içindeki bütün yerler (kümeleme komşuları korunur) + 8 kova. Ağ yok, görüntü yok.
  python tests/fikstur_uret.py
"""
import json
import math
import os
import shutil
import sys

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CANLI = os.path.join(KOK, "_canli", "yildirim_v2")
ONB = os.path.join(KOK, "_mly_onbellek")
HEDEF = os.path.join(KOK, "tests", "veri", "mini")
HEDEF_ONB = os.path.join(KOK, "tests", "veri", "onbellek")
SINIF_BASINA = 1
KENAR_M = 40
KOVA_ADET = 8


def oku(yol, varsayilan=None):
    if not os.path.exists(yol):
        return varsayilan
    with open(yol, encoding="utf-8") as f:
        return json.load(f)


def yaz(yol, v):
    os.makedirs(os.path.dirname(yol), exist_ok=True)
    with open(yol, "w", encoding="utf-8", newline="\n") as f:
        json.dump(v, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")


def mesafe(a, b):
    dy = (a[0] - b[0]) * 111320
    dx = (a[1] - b[1]) * 111320 * math.cos(math.radians(a[0]))
    return math.hypot(dx, dy)


def main():
    c = lambda n: os.path.join(CANLI, n)
    T = oku(c("ad_duzeltme_testi.json"))
    yer, okuma = oku(c("dukkan_yerleri.json")), oku(c("dukkan_okuma.json"))
    sayac, secili = {}, []
    for t in T["testler"]:
        s = t.get("sinif")
        if sayac.get(s, 0) < SINIF_BASINA:
            sayac[s] = sayac.get(s, 0) + 1
            secili.append(t)
    yy = set()
    for t in secili:
        y0 = yer[okuma[t["kirp"]]["yer"]]
        for k, v in yer.items():
            if mesafe((y0["lat"], y0["lon"]), (v["lat"], v["lon"])) <= t["yaricap_m"] + KENAR_M:
                yy.add(k)
    kirp = {k for k, o in okuma.items() if o.get("yer") in yy}
    # yerlerin kırpıntıları da (okuması olmayanlar) listede kalsın
    yer_k = {k: v for k, v in yer.items() if k in yy}
    okuma_k = {k: o for k, o in okuma.items() if k in kirp}

    def anahtar_kirp(k):
        return k.split("|")[0]
    if os.path.isdir(HEDEF):
        shutil.rmtree(HEDEF)
    yaz(os.path.join(HEDEF, "dukkan_yerleri.json"), yer_k)
    yaz(os.path.join(HEDEF, "dukkan_okuma.json"), okuma_k)
    for n in ("claude_karar.json", "claude_tur.json", "dukkan_tur.json", "dukkan_tur_cephe.json", "kanit_kirp.json"):
        v = oku(c(n), {})
        yaz(os.path.join(HEDEF, n), {k: x for k, x in v.items() if anahtar_kirp(k) in kirp or k.startswith("__")})
    puan = oku(c("dukkan_ad_puan.json"), {})
    yaz(os.path.join(HEDEF, "dukkan_ad_puan.json"),
        {**{k: v for k, v in puan.items() if k != "puan"},
         "puan": {k: x for k, x in puan.get("puan", {}).items() if anahtar_kirp(k) in kirp}})
    # kovalar
    kv = oku(c("kovalar.geojson"))
    kv["features"] = sorted(kv["features"], key=lambda f: f["properties"]["kanit"][0])[:: max(1, len(kv["features"]) // KOVA_ADET)][:KOVA_ADET]
    kovakirp = {k for f in kv["features"] for k in f["properties"]["kanit"]}
    yaz(os.path.join(HEDEF, "kovalar.geojson"), kv)
    kk = oku(c("kova_karar.json"), {})
    yaz(os.path.join(HEDEF, "kova_karar.json"), {k: v for k, v in kk.items() if k in kovakirp})
    # diziler (teyit: kırpıntı -> fotoğraf)
    for f in sorted(os.listdir(c("diziler"))):
        v = oku(os.path.join(c("diziler"), f))
        v["nesneler"] = [n for n in v.get("nesneler", []) if n.get("kirp") in kirp | kovakirp]
        if v["nesneler"]:
            yaz(os.path.join(HEDEF, "diziler", f), v)
    # test seti
    T["testler"] = secili
    yaz(os.path.join(HEDEF, "ad_duzeltme_testi.json"), T)
    # önbellek: sınır (tam, 123 KB) + 120 m içindeki Overture/OSM kayıtları
    os.makedirs(HEDEF_ONB, exist_ok=True)
    shutil.copyfile(os.path.join(ONB, "osm_mahalleler.json"), os.path.join(HEDEF_ONB, "osm_mahalleler.json"))
    nok = [(v["lat"], v["lon"]) for v in yer_k.values()]
    for n in ("overture_places.json", "osm_dukkanlar.json"):
        v = oku(os.path.join(ONB, n), [])
        yaz(os.path.join(HEDEF_ONB, n), [r for r in v if any(abs(r["lat"] - a) < 0.0012 and mesafe((a, b), (r["lat"], r["lon"])) <= 120 for a, b in nok)])
    print(f"fikstür: {len(secili)} test, {len(yer_k)} yer, {len(okuma_k)} kırpıntı, {len(kv['features'])} kova")


if __name__ == "__main__":
    sys.exit(main())
