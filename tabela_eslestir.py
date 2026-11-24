# -*- coding: utf-8 -*-
#
# Tabela <-> ilan-reklam BEYANI eşleştirme: KONUM + İSİM, sonra ALAN kıyası
# ------------------------------------------------------------------------
# Kullanıcı kuralı (2026-11-03): tabela, beyanla konumu aşağı yukarı ve ADI
# benzeşiyorsa eşleşir; eşleşen çiftte ölçülen alan beyan edilen alanla kıyaslanır.
#
#   Tabela  : Mapillary konumu, tabela_metin.py okuması (işletme adı / metin),
#             tabela_boyut.py alanı (m², ±%20-30)
#   Beyan   : Yakın API ilan_reklam_yakin (konum, en, boy, adet, alan) +
#             ilan_reklam_detay (aktif mi, işletme adı = mükellef/unvan)
#   Konum   : beyan konumu parsel/kapı eşleştirmesinden gelir; tabelanın en yakın
#             kapısının (adres_yakin) ada/parseli beyanın parseliyle aynıysa güçlü.
#   İsim    : yasal ekler (LTD ŞTİ, SAN TİC, A.Ş. …) atılır, sözcük + harf benzerliği.
#
# KİŞİSEL VERİ: mükellef adı YALNIZ bellekte eşleştirme için kullanılır; hiçbir
# dosyaya / çıktıya yazılmaz. Çıktıda beyan_id + puanlar + alanlar vardır.
#
# Kullanım: python tabela_eslestir.py --mahalle=Erikli      (pilot)
# Çıktı   : _egitim/tabela_eslestir_<mahalle>.json, ekrana özet
# Önbellek: _mly_onbellek/beyan_liste.json (mevcut), beyan_detay.json (yalnız aktiflik),
#           _mly_onbellek/adres_tabela.json, _mly_onbellek/beyan_parsel.json

import difflib
import json
import os
import re
import sqlite3
import sys
import unicodedata

import tabela_beyan as tb

_KOKIN = os.path.dirname(os.path.abspath(__file__))
ONBELLEK = os.path.join(_KOKIN, "_mly_onbellek")
ADRES_YOL = os.path.join(ONBELLEK, "adres_tabela.json")
PARSEL_YOL = os.path.join(ONBELLEK, "beyan_parsel.json")
METIN_YOL = os.path.join(ONBELLEK, "tabela_metin.json")

BEYAN_YARICAP_M = 80       # tabelanın çevresinde aranan beyanlar
ISIM_ESIK = 0.6            # bu benzerliğin altı isim eşleşmesi sayılmaz
YASAL_EKLER = r"\b(ltd|limited|sti|şti|san|sanayi|tic|ticaret|ve|a\.?ş|as|anonim|şirketi|sirketi|" \
              r"inş|ins|insaat|inşaat|gıda|gida|paz|pazarlama|ith|ihr|itha?lat|ihracat|tur|turizm|" \
              r"hiz|hizmetleri|ltd\.?)\b"


def _oku(yol):
    if os.path.exists(yol):
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _yaz(yol, veri):
    gecici = yol + ".tmp"
    with open(gecici, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False)
    os.replace(gecici, yol)


def isim_norm(s):
    s = (s or "").replace("İ", "i").replace("I", "ı").lower()
    s = re.sub(YASAL_EKLER, " ", s)
    s = unicodedata.normalize("NFKD", s.translate(str.maketrans("çğıöşü", "cgiosu")))
    return " ".join(re.findall(r"[a-z0-9]{2,}", s))


def isim_benzerlik(tabela, beyan):
    """0-1: sözcük örtüşmesi ile harf benzerliğinin büyüğü. Tabela metni uzun olabilir
    (sloganlar, telefon), bu yüzden beyan adının sözcükleri tabelada aranır."""
    a, b = isim_norm(tabela), isim_norm(beyan)
    if not a or not b:
        return 0.0
    bs = b.split()
    sozcuk = sum(1 for w in bs if any(difflib.SequenceMatcher(None, w, x).ratio() >= 0.8
                                      for x in a.split())) / len(bs)
    harf = difflib.SequenceMatcher(None, a, b).ratio()
    return round(max(sozcuk, harf), 2)


class Kaynak(tb.Yakin):
    """tabela_beyan.Yakin + adres/parsel önbelleği + bellek içi mükellef adı."""

    def __init__(self):
        super().__init__()
        self.adres = _oku(ADRES_YOL)
        self.parsel = _oku(PARSEL_YOL)
        self._ad = {}                       # beyan_id -> mükellef adı (YALNIZ bellek)

    def kaydet(self):
        super().kaydet()
        _yaz(ADRES_YOL, self.adres)
        _yaz(PARSEL_YOL, self.parsel)

    def tabela_parsel(self, tid, lon, lat):
        if tid not in self.adres:
            a = self._get("adres_yakin", lon=lon, lat=lat, yaricap_m=40, adet=1)
            self.adres[tid] = ({"ada": a[0]["ada"], "parsel": a[0]["parsel"],
                                "mesafe_m": a[0]["mesafe_m"]} if a else None)
        return self.adres[tid]

    def beyan_parsel(self, b):
        anahtar = f"{b['boylam']:.6f},{b['enlem']:.6f}"
        if anahtar not in self.parsel:
            p = self._get("parsel_nokta", lon=b["boylam"], lat=b["enlem"])
            self.parsel[anahtar] = {"ada": p[0]["ada"], "parsel": p[0]["parsel"]} if p else None
        return self.parsel[anahtar]

    def beyan_ad_aktif(self, beyan_id):
        a = str(beyan_id)
        if a not in self._ad or a not in self.detay:
            d = self._get("ilan_reklam_detay", beyan_id=beyan_id)
            r = d[0] if d else {}
            self.detay[a] = {"aktif": bool(r.get("aktif")) and not r.get("bitis_tarihi"),
                             "tarife_yili": r.get("tarife_yili")}
            self._ad[a] = r.get("mukellef") or ""
        return self._ad[a], self.detay[a]["aktif"]


def main():
    mahalle = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--mahalle=")), "Erikli")
    db = sqlite3.connect(tb.DB_YOL)
    db.row_factory = sqlite3.Row
    tabelalar = [dict(r) for r in db.execute(
        "SELECT id, lon, lat, tur, tabela_alan_m2, tabela_olcum_guven, tabela_isletme_adi, tabela_metin "
        "FROM nesneler WHERE tur IN ('magaza_tabelasi','reklam_tabelasi') AND mahalle = ?", (mahalle,))]
    db.close()
    print(f"{mahalle}: {len(tabelalar)} tabela")
    k = Kaynak()
    sonuc = []
    try:
        for n, t in enumerate(tabelalar, 1):
            ad = t["tabela_isletme_adi"] or t["tabela_metin"] or ""
            tp = k.tabela_parsel(t["id"], t["lon"], t["lat"])
            anahtar = f"{t['lon']:.4f},{t['lat']:.4f}"           # ~10 m ızgara: komşu tabelalar paylaşır
            beyanlar = [b for b in k.yakin_beyanlar(anahtar, t["lon"], t["lat"])
                        if b.get("mesafe_m", 1e9) <= BEYAN_YARICAP_M
                        and tb._tabela_beyani_mi(b.get("reklam_tur"))]
            adaylar = []
            for b in beyanlar:
                bp = k.beyan_parsel(b)
                ayni_parsel = bool(tp and bp and tp["ada"] == bp["ada"] and tp["parsel"] == bp["parsel"])
                benz = 0.0
                if ad.strip():
                    mukellef, aktif = k.beyan_ad_aktif(b["beyan_id"])
                    benz = isim_benzerlik(ad, mukellef)
                else:
                    _, aktif = k.beyan_ad_aktif(b["beyan_id"])
                if not aktif:
                    continue
                adaylar.append({"beyan_id": b["beyan_id"], "ayni_parsel": ayni_parsel,
                                "mesafe_m": b["mesafe_m"], "isim": benz,
                                "beyan_en": b.get("en"), "beyan_boy": b.get("boy"),
                                "beyan_adet": b.get("reklam_adet") or 1,
                                "beyan_m2": round((b.get("alan_m2") or 0) * (b.get("reklam_adet") or 1), 2)})
            # en iyi aday: önce isim, sonra aynı parsel, sonra yakınlık
            adaylar.sort(key=lambda a: (-a["isim"], not a["ayni_parsel"], a["mesafe_m"]))
            en = adaylar[0] if adaylar else None
            eslesme = ("isim+parsel" if en and en["isim"] >= ISIM_ESIK and en["ayni_parsel"] else
                       "isim" if en and en["isim"] >= ISIM_ESIK else
                       "yok")
            sonuc.append({"tabela_id": t["id"], "okuma_var": bool(ad.strip()),
                          "tabela_parsel_bulundu": bool(tp),
                          "aday_beyan": len(adaylar), "eslesme": eslesme,
                          "olculen_m2": t["tabela_alan_m2"], "olcum_guven": t["tabela_olcum_guven"],
                          **({k2: en[k2] for k2 in ("beyan_id", "ayni_parsel", "mesafe_m", "isim",
                                                    "beyan_en", "beyan_boy", "beyan_adet", "beyan_m2")}
                             if en and eslesme != "yok" else {})})
            if n % 25 == 0:
                k.kaydet()
                print(f"  {n}/{len(tabelalar)} · Yakın API isteği {k.istek} · kalan günlük {k.kalan_gun}")
    finally:
        k.kaydet()

    from collections import Counter
    _yaz(os.path.join(_KOKIN, "_egitim", f"tabela_eslestir_{mahalle}.json"), sonuc)
    print("\nokuma var:", sum(s["okuma_var"] for s in sonuc), "/", len(sonuc),
          "· en yakın kapı/parsel bulundu:", sum(s["tabela_parsel_bulundu"] for s in sonuc))
    print("çevrede aktif tabela beyanı olan:", sum(1 for s in sonuc if s["aday_beyan"]))
    print("eşleşme:", dict(Counter(s["eslesme"] for s in sonuc)))
    es = [s for s in sonuc if s["eslesme"] != "yok" and s["olculen_m2"]]
    if es:
        oran = sorted(s["olculen_m2"] / s["beyan_m2"] for s in es if s["beyan_m2"])
        print(f"alanı ölçülmüş eşleşme: {len(es)} · ölçülen/beyan oranı ortanca "
              f"{oran[len(oran) // 2]:.2f} (alt çeyrek {oran[len(oran) // 4]:.2f}, "
              f"üst çeyrek {oran[3 * len(oran) // 4]:.2f})")
    print("Yakın API isteği:", k.istek, "· kalan günlük:", k.kalan_gun)


if __name__ == "__main__":
    main()
