# -*- coding: utf-8 -*-
#
# Tabela ↔ ilan-reklam BEYANI karşılaştırması (kaçak / eksik beyan ADAYLARI)
# --------------------------------------------------------------------------
# Mapillary'nin bulduğu ve tabela_boyut.py'nin ölçtüğü tabelalar, aynı binada
# (birbirine GRUP_M içinde) olanlar bir grupta toplanır. Her grubun BEYAN_M
# çevresindeki AKTİF ilan-reklam beyanları Yakın API'den alınır ve
#   ölçülen toplam alan  <->  beyan edilen toplam alan (alan_m2 × adet)
# karşılaştırılır:
#   beyan_yok      : grupta tabela var, çevrede aktif beyan yok
#   beyandan_buyuk : ölçülen alan > beyanın FAZLA_KAT katı + FAZLA_PAY_M2
#   uyumlu         : diğerleri
#   olculemedi     : gruptaki tabelaların hiçbiri güvenilir ölçülemedi
#                    (beyan_yok yine de işaretlenir; alan karşılaştırılmaz)
#
# Bu bir ADAY listesidir, hüküm değildir: beyan konumu kapı adresinden gelir,
# tabela ölçümü ±%20-30'dur. Saha kontrolü için öncelik sırası verir.
#
# Kişisel veri: detay ucu mükellef adı / vergi no döner. Bunlar YALNIZ aktiflik
# için okunur, hiçbir çıktıya yazılmaz; çıktıda beyan_id vardır, yetkili personel
# kaydı oradan açar.
#
# Girdi : mapillary_envanter.sqlite
# Çıktı : tabela_beyan.xlsx, _mly_onbellek/tabela_beyan.json
# Önbellek: _mly_onbellek/beyan_liste.json, beyan_detay.json (Yakın API
#           günde 10.000 istek; yarıda kalırsa ertesi gün kaldığı yerden sürer)

import json
import math
import os
import sqlite3
import sys
import time
from collections import Counter, defaultdict

import requests
from dotenv import load_dotenv

_KOKIN = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(_KOKIN, ".env"))

YAKIN_BASE_URL = os.getenv("YAKIN_BASE_URL", "https://api.yildirim.city/yakin/v1").rstrip("/")
YAKIN_API_KEY = os.getenv("YAKIN_API_KEY", "").strip()
DB_YOL = os.path.join(_KOKIN, "mapillary_envanter.sqlite")
ONBELLEK = os.path.join(_KOKIN, "_mly_onbellek")
LISTE_YOL = os.path.join(ONBELLEK, "beyan_liste.json")
DETAY_YOL = os.path.join(ONBELLEK, "beyan_detay.json")
SONUC_YOL = os.path.join(ONBELLEK, "tabela_beyan.json")
XLSX_YOL = os.path.join(_KOKIN, "tabela_beyan.xlsx")

GRUP_M = 10.0            # aynı binanın tabelaları
BEYAN_M = 20.0           # grubun bu kadar çevresindeki beyanlar sayılır
FAZLA_KAT = 1.5
FAZLA_PAY_M2 = 1.0
GUVENILIR = ("iyi", "orta")
# sabit tabelaya karşılık gelen beyan türleri (broşür, taşıt, afiş hariç)
TABELA_BEYAN_TURLERI = ("levha", "cam", "isikli", "işıklı", "totem")


def _yerel(lon, lat, lat0):
    return lon * 111320.0 * math.cos(math.radians(lat0)), lat * 110540.0


def grupla(tabelalar):
    """Birbirine GRUP_M içindeki tabelaları birleştir (birleşim-bul)."""
    lat0 = tabelalar[0]["lat"]
    xy = [_yerel(t["lon"], t["lat"], lat0) for t in tabelalar]
    ata = list(range(len(tabelalar)))

    def kok(i):
        while ata[i] != i:
            ata[i] = ata[ata[i]]
            i = ata[i]
        return i

    izgara = defaultdict(list)
    for i, (x, y) in enumerate(xy):
        izgara[(int(x // GRUP_M), int(y // GRUP_M))].append(i)
    for i, (x, y) in enumerate(xy):
        cx, cy = int(x // GRUP_M), int(y // GRUP_M)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in izgara.get((cx + dx, cy + dy), ()):
                    if j > i and math.hypot(x - xy[j][0], y - xy[j][1]) <= GRUP_M:
                        ata[kok(i)] = kok(j)
    gruplar = defaultdict(list)
    for i, t in enumerate(tabelalar):
        gruplar[kok(i)].append(t)
    return list(gruplar.values())


class Yakin:
    def __init__(self):
        self.liste, self.detay = {}, {}
        for yol, hedef in ((LISTE_YOL, self.liste), (DETAY_YOL, self.detay)):
            if os.path.isfile(yol):
                with open(yol, encoding="utf-8") as f:
                    hedef.update(json.load(f))
        self.kalan_gun = None
        self.istek = 0

    def kaydet(self):
        for yol, veri in ((LISTE_YOL, self.liste), (DETAY_YOL, self.detay)):
            with open(yol, "w", encoding="utf-8") as f:
                json.dump(veri, f, ensure_ascii=False)

    def _get(self, uc, **p):
        if self.kalan_gun is not None and self.kalan_gun < 50:
            raise RuntimeError("Yakın API günlük hakkı bitmek üzere")
        for deneme in range(5):
            try:
                r = requests.get(f"{YAKIN_BASE_URL}/rpc/{uc}", params=p, timeout=25,
                                 headers={"X-API-Key": YAKIN_API_KEY, "Accept": "application/json"})
            except requests.RequestException:
                time.sleep(5 * (deneme + 1))
                continue
            if r.status_code == 429:
                time.sleep(60)
                continue
            if r.status_code in (401, 403):
                raise RuntimeError(f"Yakın API {r.status_code}: anahtar ya da IP izni yok")
            r.raise_for_status()
            self.istek += 1
            k = r.headers.get("X-RateLimit-Remaining-Day")
            self.kalan_gun = int(k) if k is not None else None
            time.sleep(1.05)                              # dakikada 60
            return r.json()
        raise RuntimeError("Yakın API'ye ulaşılamıyor")

    def yakin_beyanlar(self, anahtar, lon, lat):
        if anahtar not in self.liste:
            self.liste[anahtar] = self._get("ilan_reklam_yakin", lon=lon, lat=lat, adet=40)
        return self.liste[anahtar]

    def aktif_mi(self, beyan_id):
        a = str(beyan_id)
        if a not in self.detay:
            d = self._get("ilan_reklam_detay", beyan_id=beyan_id)
            # kişisel alanlar (mükellef, vergi no, adres) bilinçli olarak saklanmaz
            self.detay[a] = {"aktif": bool(d and d[0].get("aktif")) and not (d and d[0].get("bitis_tarihi")),
                             "tarife_yili": d[0].get("tarife_yili") if d else None}
        return self.detay[a]["aktif"]


def _tabela_beyani_mi(tur):
    t = (tur or "").lower().replace("ı", "i")
    return any(s.replace("ı", "i") in t for s in TABELA_BEYAN_TURLERI)


def grup_degerlendir(grup, yakin):
    lon = sum(t["lon"] for t in grup) / len(grup)
    lat = sum(t["lat"] for t in grup) / len(grup)
    anahtar = f"{lon:.5f},{lat:.5f}"
    beyanlar = [b for b in yakin.yakin_beyanlar(anahtar, lon, lat)
                if b.get("mesafe_m", 1e9) <= BEYAN_M and _tabela_beyani_mi(b.get("reklam_tur"))]
    aktif = [b for b in beyanlar if yakin.aktif_mi(b["beyan_id"])]
    beyan_m2 = sum((b.get("alan_m2") or 0) * (b.get("reklam_adet") or 1) for b in aktif)
    olcumlu = [t for t in grup if t["alan"] and t["guven"] in GUVENILIR]
    olculen_m2 = sum(t["alan"] for t in olcumlu)

    if not aktif:
        durum = "beyan_yok"
    elif not olcumlu:
        durum = "olculemedi"
    elif olculen_m2 > beyan_m2 * FAZLA_KAT + FAZLA_PAY_M2:
        durum = "beyandan_buyuk"
    else:
        durum = "uyumlu"
    return {
        "lon": round(lon, 7), "lat": round(lat, 7),
        "mahalle": Counter(t["mahalle"] for t in grup).most_common(1)[0][0],
        "sokak": Counter(t["sokak"] for t in grup if t["sokak"]).most_common(1)[0][0]
        if any(t["sokak"] for t in grup) else None,
        "tabela_adet": len(grup), "olculen_adet": len(olcumlu),
        "olculen_m2": round(olculen_m2, 1),
        "aktif_beyan_adet": len(aktif), "beyan_m2": round(beyan_m2, 1),
        "fark_m2": round(olculen_m2 - beyan_m2, 1) if olcumlu else None,
        "durum": durum,
        "beyan_idler": ",".join(str(b["beyan_id"]) for b in aktif),
        "tabela_idler": ",".join(t["id"] for t in grup),
        "mapillary_url": grup[0]["mapillary_url"],
        "google_url": f"https://www.google.com/maps/search/?api=1&query={lat:.7f},{lon:.7f}",
    }


def excel_yaz(gruplar):
    from openpyxl import Workbook
    from openpyxl.styles import Font

    sira = {"beyandan_buyuk": 0, "beyan_yok": 1, "olculemedi": 2, "uyumlu": 3}
    gruplar = sorted(gruplar, key=lambda g: (sira[g["durum"]], -(g["fark_m2"] or g["olculen_m2"])))
    sutunlar = ["durum", "mahalle", "sokak", "tabela_adet", "olculen_adet", "olculen_m2",
                "aktif_beyan_adet", "beyan_m2", "fark_m2", "mapillary_url", "google_url",
                "beyan_idler", "lat", "lon", "tabela_idler"]
    wb = Workbook()
    ws = wb.active
    ws.title = "Tabela-Beyan"
    ws.append(sutunlar)
    for h in ws[1]:
        h.font = Font(bold=True)
    for r, g in enumerate(gruplar, start=2):
        ws.append([g[c] for c in sutunlar])
        for c, ad in enumerate(sutunlar, start=1):
            if ad.endswith("_url"):
                h = ws.cell(row=r, column=c)
                h.hyperlink, h.value, h.style = h.value, "aç", "Hyperlink"
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = ws.dimensions

    oz = wb.create_sheet("Mahalle Özeti")
    durumlar = list(sira)
    oz.append(["mahalle", "grup"] + durumlar + ["olculen_m2", "beyan_m2"])
    for h in oz[1]:
        h.font = Font(bold=True)
    mah = defaultdict(list)
    for g in gruplar:
        mah[g["mahalle"]].append(g)
    for ad in sorted(mah):
        gs = mah[ad]
        c = Counter(g["durum"] for g in gs)
        oz.append([ad, len(gs)] + [c.get(d, 0) for d in durumlar]
                  + [round(sum(g["olculen_m2"] for g in gs), 1), round(sum(g["beyan_m2"] for g in gs), 1)])
    wb.save(XLSX_YOL)


def main():
    limit = next((int(a.split("=", 1)[1]) for a in sys.argv if a.startswith("--limit=")), None)
    if not YAKIN_API_KEY:
        sys.exit("YAKIN_API_KEY .env içinde yok.")
    db = sqlite3.connect(DB_YOL)
    satirlar = db.execute(
        "SELECT id, lon, lat, mahalle, sokak, tabela_alan_m2, tabela_olcum_guven, mapillary_url "
        "FROM nesneler WHERE tur IN ('magaza_tabelasi','reklam_tabelasi')").fetchall()
    db.close()
    tabelalar = [dict(zip(("id", "lon", "lat", "mahalle", "sokak", "alan", "guven", "mapillary_url"), s))
                 for s in satirlar]
    gruplar = grupla(tabelalar)
    print(f"{len(tabelalar)} tabela -> {len(gruplar)} bina grubu", flush=True)

    yakin = Yakin()
    sonuc = []
    try:
        for i, g in enumerate(gruplar[:limit], 1):
            sonuc.append(grup_degerlendir(g, yakin))
            if i % 100 == 0:
                yakin.kaydet()
                print(f"  {i}/{len(gruplar[:limit])} grup · {yakin.istek} istek · "
                      f"günlük kalan {yakin.kalan_gun}", flush=True)
    except RuntimeError as e:
        print(f"  durdu: {e} — {len(sonuc)} grup değerlendirildi, yarın kaldığı yerden sürer")
    yakin.kaydet()

    with open(SONUC_YOL, "w", encoding="utf-8") as f:
        json.dump(sonuc, f, ensure_ascii=False)
    excel_yaz(sonuc)
    c = Counter(g["durum"] for g in sonuc)
    print("\ndurum:", dict(c))
    print(f"{yakin.istek} Yakın API isteği · -> {XLSX_YOL}")


if __name__ == "__main__":
    main()
