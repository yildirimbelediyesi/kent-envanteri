# -*- coding: utf-8 -*-
# HAIKU ÖLÇÜM BETİĞİ (2026-12-02): altın set (dükkân türü) + kova için Haiku doğruluğunu ÖLÇMEK üzere hazırlanmıştır.
# VARSAYILAN = KURU ÇALIŞTIRMA: istek atmaz, anahtar okumaz, istemci kurmaz; yalnız kapsam + istek/jeton/maliyet tahmini basar.
# Gerçek ölçüm AYRI KULLANICI ONAYI ister (--gercek --haiku --haiku-onay); 500K jeton sınırı (haiku_sinyal.Sayac) burada da geçerlidir:
# sınırda DUR ve kullanıcıya haber ver. Bu görevde ÇALIŞTIRILMADI (yalnız kuru + sahte test).
#   python haiku_olcum.py [dukkan|kova] [--gercek --haiku --haiku-onay] [--en-cok=N]
# Sonuçlar canlı karar dosyalarına YAZILMAZ: _egitim/haiku_olcum_<tarih>.json (yalnız --gercek ile).
# İstatistik: Wilson %95 GA; GA'ları örtüşen / n küçük -> "ayırt edilemiyor". Altın set eşlemesi eksik (kapsam raporda).
import json
import math
import os
import sys
import time

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import dukkan_oku as d  # noqa: E402
import haiku_sinyal as hs  # noqa: E402
import model_ayar as ma  # noqa: E402

ALTIN = os.path.join(d.KLASOR, "altin_set")
CIKTI_DIZIN = os.path.join(_KOKIN, "_egitim")


def wilson(k, n, z=1.96):
    if not n:
        return (0.0, 1.0)
    p = k / n
    pay = 1 + z * z / n
    m = (p + z * z / (2 * n)) / pay
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / pay
    return (round(max(0.0, m - h), 3), round(min(1.0, m + h), 3))


def altin_dukkan():
    """Altın set kayıtları: {anahtar(kirp|ad): etiket_türü}; yalnız tek dükkânlı, 'dukkan' durumlu etiketler. -> (eslesen, toplam_etiket)"""
    yol = os.path.join(ALTIN, "etiket.json")
    if not (os.path.exists(yol) and os.path.exists(os.path.join(ALTIN, "secim.json"))):
        return {}, 0
    secim = {r["id"]: r for r in json.load(open(os.path.join(ALTIN, "secim.json"), encoding="utf-8"))}
    etiket = json.load(open(yol, encoding="utf-8"))
    out = {}
    for i, e in etiket.items():
        r = secim.get(i)
        dl = (e or {}).get("dukkanlar") or []
        if r and e.get("durum") == "dukkan" and len(dl) == 1 and dl[0].get("tur"):
            out[r["kanit"][0] + "|" + r["ad"]] = dl[0]["tur"]
    return out, len(etiket)


def plan(tip="dukkan", en_cok=None):
    """Kuru plan: hangi kayıt Haiku'ya sorulur, kaç istek, tahmini jeton/maliyet. Hiçbir ağ/anahtar işlemi yok."""
    hedef, riskli, toplam = hs.hedef_kume(tip)
    r = {"tip": tip, "hedef_kume": len(hedef), "toplam_kayit": toplam, "riskli_atlanan": len(riskli)}
    anahtarlar = list(hedef)
    if tip == "dukkan":
        altin, n_etiket = altin_dukkan()
        eslesen = [k for k in anahtarlar if k in altin]
        r.update(altin_etiket=n_etiket, altin_eslesen_hedef=len(eslesen),
                 not_="altın set ∩ hedef küme küçük olabilir: kapsam raporda; küçük n'de doğruluk iddiası yok")
        anahtarlar = eslesen or anahtarlar
    if en_cok:
        anahtarlar = anahtarlar[:en_cok]
    istek = len(anahtarlar) * hs.ISTEK_KAYIT[tip]
    tahmin = len(anahtarlar) * hs.TAHMIN_JETON[tip]
    r.update(sorulacak=len(anahtarlar), istek=istek, tahmini_jeton=tahmin,
             tahmini_dolar=round(tahmin * 0.8 / 1e6 * ma.HAIKU_FIYAT_GIRDI + tahmin * 0.2 / 1e6 * ma.HAIKU_FIYAT_CIKTI, 4),
             jeton_sinir=ma.HAIKU_TOKEN_TAVAN, sinirda_mi=tahmin <= ma.HAIKU_TOKEN_TAVAN, fiyat="DOĞRULA (ölçülmedi)")
    r["_anahtarlar"] = anahtarlar
    return r, hedef, riskli


def olc(tip="dukkan", gercek=False, haiku=False, onay=False, en_cok=None, istemci_fabrika=None, cikti=print):
    r, hedef, riskli = plan(tip, en_cok)
    anahtarlar = r.pop("_anahtarlar")
    cikti(f"Haiku ölçüm [{tip}]: hedef {r['hedef_kume']}/{r['toplam_kayit']}, sorulacak {r['sorulacak']}, istek {r['istek']}, "
          f"tahmini jeton {r['tahmini_jeton']:,} (sınır {ma.HAIKU_TOKEN_TAVAN:,}), tahmini ≈${r['tahmini_dolar']} (fiyat DOĞRULA)")
    if not gercek:
        cikti("KURU ÇALIŞTIRMA: istek atılmadı, anahtar okunmadı, istemci kurulmadı (gerçek ölçüm AYRI onay ister)")
        r["durum"] = "kuru"
        return r
    if not r["sinirda_mi"] or r["istek"] > ma.HAIKU_ISTEK_TAVAN or (r["istek"] > ma.HAIKU_ONAY_ESIK and not onay) or not haiku:
        r["durum"] = "durdu"
        cikti("DURDU: jeton sınırı / istek tavanı / onay / --haiku koşulu sağlanmadı (parçala: --en-cok=N)")
        return r
    anahtar = ma.haiku_anahtar()
    if not anahtar:
        r["durum"] = "devre_disi"
        cikti("Haiku devre dışı (anahtar yok)")
        return r
    istemci = (istemci_fabrika or hs.istemci_kur)(anahtar)
    sayac = hs.Sayac()
    altin = altin_dukkan()[0] if tip == "dukkan" else {}
    sor = hs._sor_dukkan if tip == "dukkan" else hs._sor_kova
    sonuc, dogru, yanlis, belirsiz = {}, 0, 0, 0
    for k in anahtarlar:
        try:
            kayit = sor(istemci, sayac, anahtar, k, hedef, riskli, cikti)
        except hs.TokenTavani:
            cikti(hs.token_haber(sayac))
            r["durum"], r["token_tavani"] = "durdu_token_tavani", True
            break
        sonuc[k] = kayit
        if tip == "dukkan" and k in altin:
            if kayit.get("tur") is None:
                belirsiz += 1
            elif kayit["tur"] == altin[k]:
                dogru += 1
            else:
                yanlis += 1
    n_karar = dogru + yanlis
    r.update(dogru=dogru, yanlis=yanlis, belirsiz=belirsiz, karar_n=n_karar, dogru_ga95=wilson(dogru, n_karar),
             yorum=("n küçük: ayırt edilemiyor" if n_karar < 30 else "GA'ya bak; eski hatla örtüşüyorsa ayırt edilemiyor"),
             sayac={"istek": sayac.istek, "jeton": sayac.toplam})
    r.setdefault("durum", "tamam")
    os.makedirs(CIKTI_DIZIN, exist_ok=True)
    json.dump({"ozet": r, "kayitlar": sonuc}, open(os.path.join(CIKTI_DIZIN, f"haiku_olcum_{time.strftime('%Y%m%d')}.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    return r


def main():
    a = sys.argv[1:]
    tip = a[0] if a and a[0] in ("dukkan", "kova") else "dukkan"
    en_cok = next((int(x.split("=", 1)[1]) for x in a if x.startswith("--en-cok=")), None)
    r = olc(tip, gercek="--gercek" in a, haiku="--haiku" in a, onay="--haiku-onay" in a, en_cok=en_cok)
    sys.exit(3 if r.get("token_tavani") else 0)


if __name__ == "__main__":
    main()
