# -*- coding: utf-8 -*-
# Ad düzeltme testi (2026-11-24): Qwen'in yanlış/kesik okuduğu adların hattın SONUNDA (tekil + teyit +
# envanter_cikti.kayitlar) doğru ve TEK kayıt olarak çıkıp çıkmadığını ölçer. Test kümesi:
# <ilçe klasörü>/ad_duzeltme_testi.json. Qwen/sunucu ÇALIŞTIRMAZ; yalnız mevcut dosyaları okur.
#   python ad_duzeltme_test.py            -> testleri ölç (biri kalırsa çıkış 1; envanter_cikti çıktı kapısı da bunu çalıştırır)
# Her test bir HATA SINIFI temsilcisidir ("sinif": marka_logo, ortak_kirpinti, tasarruf_banka, mukerrer_birlestirme...).
#   python ad_duzeltme_test.py dok X.json -> son dükkân listesini (ad, mahalle, lat, lon) X.json'a yaz (önce/sonra farkı için)
#   python ad_duzeltme_test.py fark A.json B.json -> iki listenin farkı
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dukkan_oku as d  # noqa: E402


def _n(s):
    return " ".join(d._norm(s))


def olc(dukkan=None):
    if dukkan is None:
        import envanter_cikti as ec
        dukkan = ec.kayitlar()[0]
    T = d._oku_json(os.path.join(d.KLASOR, "ad_duzeltme_testi.json"))["testler"]
    yer, okuma = d._oku_json(d.YER_YOL), d._oku_json(d.OKUMA_YOL)
    gecen = 0
    for t in T:
        y = yer[okuma[t["kirp"]]["yer"]]
        yakin = [r for r in dukkan if d._m((y["lat"], y["lon"]), (r["lat"], r["lon"])) <= t["yaricap_m"]]
        hata = []
        for b in t["beklenen"]:
            es = [r for r in yakin if _n(r["ad"]) == _n(b["ad"])]
            if len(es) != b["adet"]:
                hata.append(f"'{b['ad']}' {len(es)} kez (beklenen {b['adet']})")
            # 2026-11-25: isteğe bağlı tür denetimi ("tur": beklenen tür kodu, "yasak_tur": olmaması gereken türler)
            for r in es:
                if b.get("tur") and r["tur"] != b["tur"]:
                    hata.append(f"'{b['ad']}' türü {r['tur']} (beklenen {b['tur']})")
                if r["tur"] in b.get("yasak_tur", []):
                    hata.append(f"'{b['ad']}' yasak türde: {r['tur']}")
                # 2026-11-25: isteğe bağlı konum denetimi ("konum": [lat, lon] Mapillary'de görülen yer,
                # "konum_tol_m": izin verilen sapma) — yanlış kırpıntı bağlanınca kayıt ortalamayla kayar (#8 ZEYNEP)
                if b.get("konum"):
                    sap = d._m(tuple(b["konum"]), (r["lat"], r["lon"]))
                    if sap > b.get("konum_tol_m", 12):
                        hata.append(f"'{b['ad']}' konumu {sap:.0f} m kaymış (izin {b.get('konum_tol_m', 12)} m)")
        for a in t["yasak"]:
            if any(_n(r["ad"]) == _n(a) for r in yakin):
                hata.append(f"yasak ad var: '{a}'")
        gecen += not hata
        print(f"  [{'GEÇTİ' if not hata else 'KALDI'}] {t['no']}. ({t.get('sinif', '-')}) {t['qwen']} -> {t['dogru']}"
              + ("" if not hata else "  :: " + "; ".join(hata)))
    # 2026-11-25 (Opus): kural birim testleri (banka_markalari.json / isletme_hat; dosyaya bağlı değil).
    # {"ad", "tur", "guven"} -> banka_karar(ad); {"kural": true, "ad", "metin"?, "tur"?, "durum"?, "yasak_tur"?} -> kural_karar(metin|ad, ad)
    import isletme_hat as h
    K = d._oku_json(os.path.join(d.KLASOR, "ad_duzeltme_testi.json")).get("kural_testleri", [])
    for i, k in enumerate(K, 1):
        karar = None
        if k.get("kural"):   # 2026-11-27 (Opus, tür v2): isteğe bağlı "metin" (tabela metni) ve "durum" (kesin/belirsiz/yok)
            karar = h.tur_karar(k.get("metin") or k["ad"], k["ad"])
            tur, guven = h.kural_karar(k.get("metin") or k["ad"], k["ad"])[0], None
        else:
            tur, _alt, guven = h.banka_karar(k["ad"])
        hata = []
        if "tur" in k and tur != k["tur"]:
            hata.append(f"tür {tur} (beklenen {k['tur']})")
        if k.get("guven") and guven != k["guven"]:
            hata.append(f"güven {guven} (beklenen {k['guven']})")
        if karar and k.get("durum") and karar["durum"] != k["durum"]:
            hata.append(f"durum {karar['durum']} (beklenen {k['durum']}; {karar['gerekce']})")
        if tur in k.get("yasak_tur", []):
            hata.append(f"yasak tür {tur}")
        gecen += not hata
        print(f"  [{'GEÇTİ' if not hata else 'KALDI'}] K{i}. (kural) {k['ad']} -> {k.get('tur', '-')}"
              + ("" if not hata else "  :: " + "; ".join(hata)))
    print(f"SONUÇ: {gecen}/{len(T) + len(K)} geçti")
    return gecen, len(T) + len(K)


def dok(yol):
    import envanter_cikti as ec
    dukkan = ec.kayitlar()[0]
    with open(yol, "w", encoding="utf-8") as f:
        json.dump([{"ad": r["ad"], "mahalle": r["mahalle"], "lat": r["lat"], "lon": r["lon"], "kirp": r["kirp"],
                    "tur": r["tur"]} for r in dukkan], f, ensure_ascii=False)
    print(len(dukkan), "dükkân ->", yol)
    olc(dukkan)


def fark(a_yol, b_yol):
    from collections import Counter
    A, B = (json.load(open(p, encoding="utf-8")) for p in (a_yol, b_yol))
    ca, cb = Counter((_n(r["ad"]), r["mahalle"]) for r in A), Counter((_n(r["ad"]), r["mahalle"]) for r in B)
    print(f"önce {len(A)} · sonra {len(B)}")
    for baslik, c in (("KAYBOLAN", ca - cb), ("EKLENEN", cb - ca)):
        print(f"--- {baslik} ({sum(c.values())})")
        for (ad, m), n in sorted(c.items(), key=lambda x: x[0][1]):
            r = next(x for x in (A if baslik == "KAYBOLAN" else B) if (_n(x["ad"]), x["mahalle"]) == (ad, m))
            print(f"  {m:28s} {r['ad']}  x{n}  ({r['kirp']})")


if __name__ == "__main__":
    a = sys.argv[1:]
    r = {"dok": lambda: dok(a[1]), "fark": lambda: fark(a[1], a[2])}.get(a[0] if a else "", olc)()
    if isinstance(r, tuple) and r[0] != r[1]:        # 2026-11-25: başarısız test -> çıkış 1 (betik/CI için)
        sys.exit(1)
