# -*- coding: utf-8 -*-
#
# TABELA ENVANTERİ çıktısı — beyanla kıyas için tabela tarafı
# ----------------------------------------------------------
# Her tabela için: KONUM (koordinat, mahalle, sokak, kapı no, UAVT, ada/parsel),
# OKUNAN AD (tabela_metin.py: işletme adı + tabela yazısı), ALAN (tabela_boyut.py:
# en × boy = m², ölçüm sayısı ve güveni), kanıt fotoğrafı ve harita linkleri.
# Kullanıcının vereceği beyan verisi (işletme adı + konum + alan) bu tabloyla
# KONUM + İSİM üzerinden eşleştirilip alanlar kıyaslanacak.
#
# Girdi : mapillary_envanter.sqlite (mapillary_envanter.py --adres=...tabela... ile)
#         _mly_onbellek/tabela_boyut.json (ölçüm sayısı)
# Çıktı : tabela_envanteri.xlsx (Tabelalar + Mahalle özeti), tabela_envanteri.csv
#
# Kullanım: python tabela_cikti.py

import csv
import json
import os
import sqlite3
from collections import defaultdict

_KOKIN = os.path.dirname(os.path.abspath(__file__))
DB_YOL = os.path.join(_KOKIN, "mapillary_envanter.sqlite")
BOYUT_YOL = os.path.join(_KOKIN, "_mly_onbellek", "tabela_boyut.json")
XLSX_YOL = os.path.join(_KOKIN, "tabela_envanteri.xlsx")
CSV_YOL = os.path.join(_KOKIN, "tabela_envanteri.csv")

TUR_AD = {"magaza_tabelasi": "mağaza tabelası", "reklam_tabelasi": "reklam tabelası"}
GUVEN_AD = {"iyi": "iyi (≥3 ölçüm, tutarlı)", "orta": "orta (≥2 ölçüm)", "dusuk": "düşük"}

# (başlık, kaynak alan ya da işlev)
SUTUNLAR = [
    ("tabela_id", "id"),
    ("tür", lambda r: TUR_AD.get(r["tur"], r["tur"])),
    ("mahalle", "mahalle"),
    ("sokak", "sokak"),
    ("kapı no", "kapi_no"),
    ("tam adres (en yakın kapı)", "tam_adres"),
    ("kapıya uzaklık m", "kapi_mesafe_m"),
    ("UAVT adres kodu", "uavt_kodu"),
    ("ada", "ada"),
    ("parsel", "parsel"),
    ("enlem", "lat"),
    ("boylam", "lon"),
    ("okunan işletme adı", "tabela_isletme_adi"),
    ("tabela yazısı", "tabela_metin"),
    ("en m", "tabela_genislik_m"),
    ("boy m", "tabela_yukseklik_m"),
    ("alan m²", "tabela_alan_m2"),
    ("ölçüm sayısı", "olcum_sayisi"),
    ("ölçüm güveni", lambda r: GUVEN_AD.get(r["tabela_olcum_guven"], r["tabela_olcum_guven"] or "ölçülemedi")),
    ("son görülme", "son_gorulen"),
    ("fotoğraf (Mapillary)", "mapillary_url"),
    ("Google Haritalar", "google_url"),
]


def satirlar():
    db = sqlite3.connect(DB_YOL)
    db.row_factory = sqlite3.Row
    kayit = [dict(r) for r in db.execute(
        "SELECT * FROM nesneler WHERE tur IN ('magaza_tabelasi','reklam_tabelasi') "
        "ORDER BY mahalle, sokak, kapi_no")]
    db.close()
    boyut = {}
    if os.path.exists(BOYUT_YOL):
        with open(BOYUT_YOL, encoding="utf-8") as f:
            boyut = json.load(f)
    for r in kayit:
        r["olcum_sayisi"] = boyut.get(r["id"], {}).get("olcum_sayisi")
    return kayit


def deger(r, kaynak):
    return kaynak(r) if callable(kaynak) else r.get(kaynak)


def main():
    from openpyxl import Workbook
    from openpyxl.styles import Font

    kayit = satirlar()
    basliklar = [b for b, _ in SUTUNLAR]
    with open(CSV_YOL, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(basliklar)
        for r in kayit:
            w.writerow([deger(r, k) for _, k in SUTUNLAR])

    wb = Workbook()
    ws = wb.active
    ws.title = "Tabelalar"
    ws.append(basliklar)
    for h in ws[1]:
        h.font = Font(bold=True)
    for i, r in enumerate(kayit, start=2):
        ws.append([deger(r, k) for _, k in SUTUNLAR])
        for c, (b, _) in enumerate(SUTUNLAR, start=1):
            if b in ("fotoğraf (Mapillary)", "Google Haritalar"):
                h = ws.cell(row=i, column=c)
                if h.value:
                    h.hyperlink, h.value, h.style = h.value, "aç", "Hyperlink"
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = ws.dimensions

    oz = wb.create_sheet("Mahalle özeti")
    oz.append(["mahalle", "tabela", "adresi bulunan", "adı okunan", "alanı ölçülen",
               "toplam alan m²", "güveni iyi/orta"])
    for h in oz[1]:
        h.font = Font(bold=True)
    m = defaultdict(lambda: [0, 0, 0, 0, 0.0, 0])
    for r in kayit:
        s = m[r["mahalle"] or "—"]
        s[0] += 1
        s[1] += bool(r.get("uavt_kodu"))
        s[2] += bool((r.get("tabela_isletme_adi") or "").strip())
        s[3] += bool(r.get("tabela_alan_m2"))
        s[4] += r.get("tabela_alan_m2") or 0
        s[5] += r.get("tabela_olcum_guven") in ("iyi", "orta")
    for ad, s in sorted(m.items(), key=lambda x: -x[1][0]):
        oz.append([ad, *s[:4], round(s[4], 1), s[5]])
    wb.save(XLSX_YOL)

    n = len(kayit)
    say = lambda f: sum(1 for r in kayit if f(r))                     # noqa: E731
    print(f"{n} tabela -> {XLSX_YOL}")
    print(f"  adresi (kapı/UAVT/ada-parsel) bulunan : {say(lambda r: r.get('uavt_kodu'))}")
    print(f"  işletme adı okunan                    : {say(lambda r: (r.get('tabela_isletme_adi') or '').strip())}")
    print(f"  alanı ölçülen                         : {say(lambda r: r.get('tabela_alan_m2'))}")
    print(f"  ad + alan + adres üçü birden          : "
          f"{say(lambda r: r.get('uavt_kodu') and r.get('tabela_alan_m2') and (r.get('tabela_isletme_adi') or '').strip())}")


if __name__ == "__main__":
    main()
