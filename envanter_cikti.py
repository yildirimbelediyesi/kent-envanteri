# -*- coding: utf-8 -*-
#
# ENVANTER ÇIKTISI (2026-11-13) — doğrulanmış dükkân + kova listelerinden:
#   <ilçe klasörü>/nesneler_zengin.geojson  : web haritası (/api/canli/<klasör>) — sinif "kova" | "tabela"(dükkân)
#   <ilçe klasörü>/<klasör>_envanter.xlsx   : Dükkânlar · Kovalar · Mahalle özeti · Denetim
# Dükkân türü: isletme_kural.tur_karar (öncelik tablosu + gerekçe; çevrimdışı). Eşleşmeyen/çelişen -> "belirsiz".
# Kişisel veri yok: yalnız dükkân adı, tür, konum, mahalle, teyit ve bağlantılar.
#   python envanter_cikti.py [--ilce=... --il=...]   hat kayıtları -> PostGIS -> çıktılar (önce: pg baslat)
#   python envanter_cikti.py --sadece-cikti          yalnız PostGIS'ten çıktı (QGIS düzeltmeleri yansır)
#   python envanter_cikti.py --dosya                 PostGIS'siz eski yol
#   python envanter_cikti.py --kuru                  yalnız ÇIKTI KAPISI (test + denetim + sayı); hiçbir şey yazmaz
#   python envanter_cikti.py --kapi-gec="neden"      bilinçli büyük sayı değişikliğinde yalnız sayı kapısını geç
# Kapı kapalıysa çıkış kodu 2 ve önceki PostGIS / Excel / GPKG olduğu gibi kalır (cikti_kapisi.py).

import os
import sys
from collections import Counter, defaultdict

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import dukkan_oku as d  # noqa: E402

BICIM_AD = {"metal_konteyner": "metal konteyner", "tekerlekli_plastik": "tekerlekli plastik kova",
            "direk_kovasi": "direk kovası", "park_kovasi": "park kovası", "can_kumbara": "çan cam kumbarası",
            "giyim_kumbarasi": "giyim kumbarası", "kutu_kumbara": "geri dönüşüm kumbarası",
            "yeralti": "yeraltı konteyner", "diger": "diğer / belirsiz", None: "diğer / belirsiz"}
GUVEN_AD = {"yuksek": "Yüksek", "dusuk": "Düşük"}
# Tür kararının kaynağı (2026-11-24): hangi yol türü verdi? Görüntü tahmini kalibre DEĞİL -> hep düşük güven.
KAYNAK_KURAL = "kural kararı"
KAYNAK_GORUNTU = "görüntü tahmini (düşük güven)"
KAYNAK_GOZ = "göz kararı (Claude)"
KAYNAK_YOK = "belirsiz"
KAYNAK_HAIKU = "haiku tahmini (düşük güven, harici API)"   # 2026-12-02: üçüncü sinyal, varsayılan AÇIK (2026-12-08; HAIKU_ACIK=0 kapatır)


def gpkg_yaz(yol, katmanlar):
    """GeoPackage (OGC 1.3) — ek kütüphane olmadan (sqlite3). katmanlar: {ad: (satirlar, [(alan, sqltip)])}
    satırlarda lat/lon zorunlu. QGIS doğrudan açar. Nokta geometrisi, EPSG:4326."""
    import sqlite3
    import struct
    if os.path.exists(yol):
        os.remove(yol)
    db = sqlite3.connect(yol)
    db.execute("PRAGMA application_id = 1196444487")       # 'GPKG'
    db.execute("PRAGMA user_version = 10300")
    db.executescript("""
    CREATE TABLE gpkg_spatial_ref_sys (srs_name TEXT NOT NULL, srs_id INTEGER PRIMARY KEY, organization TEXT NOT NULL,
      organization_coordsys_id INTEGER NOT NULL, definition TEXT NOT NULL, description TEXT);
    CREATE TABLE gpkg_contents (table_name TEXT NOT NULL PRIMARY KEY, data_type TEXT NOT NULL, identifier TEXT UNIQUE,
      description TEXT DEFAULT '', last_change DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
      min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE, srs_id INTEGER,
      CONSTRAINT fk_gc_r_srs_id FOREIGN KEY (srs_id) REFERENCES gpkg_spatial_ref_sys(srs_id));
    CREATE TABLE gpkg_geometry_columns (table_name TEXT NOT NULL, column_name TEXT NOT NULL,
      geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL, z TINYINT NOT NULL, m TINYINT NOT NULL,
      CONSTRAINT pk_geom_cols PRIMARY KEY (table_name, column_name),
      CONSTRAINT fk_gc_tn FOREIGN KEY (table_name) REFERENCES gpkg_contents(table_name),
      CONSTRAINT fk_gc_srs FOREIGN KEY (srs_id) REFERENCES gpkg_spatial_ref_sys (srs_id));
    """)
    wgs84 = ('GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563,AUTHORITY["EPSG","7030"]],'
             'AUTHORITY["EPSG","6326"]],PRIMEM["Greenwich",0,AUTHORITY["EPSG","8901"]],UNIT["degree",0.0174532925199433,'
             'AUTHORITY["EPSG","9122"]],AUTHORITY["EPSG","4326"]]')
    db.executemany("INSERT INTO gpkg_spatial_ref_sys VALUES (?,?,?,?,?,?)", [
        ("Undefined cartesian SRS", -1, "NONE", -1, "undefined", None),
        ("Undefined geographic SRS", 0, "NONE", 0, "undefined", None),
        ("WGS 84 geodetic", 4326, "EPSG", 4326, wgs84, "longitude/latitude, WGS84")])

    def nokta(lon, lat):                                   # GPKG başlığı (zarfsız, little-endian) + WKB Point
        return b"GP" + bytes([0, 1]) + struct.pack("<i", 4326) + struct.pack("<BIdd", 1, 1, lon, lat)
    for ad, (satirlar, alanlar) in katmanlar.items():
        kol = ", ".join(f'"{a}" {t}' for a, t in alanlar)
        db.execute(f'CREATE TABLE "{ad}" (fid INTEGER PRIMARY KEY AUTOINCREMENT, geom POINT, {kol})')
        db.executemany(f'INSERT INTO "{ad}" (geom, {", ".join(chr(34) + a + chr(34) for a, _ in alanlar)}) '
                       f'VALUES (?{", ?" * len(alanlar)})',
                       [(nokta(r["lon"], r["lat"]), *[r.get(a) for a, _ in alanlar]) for r in satirlar])
        xs, ys = [r["lon"] for r in satirlar] or [0], [r["lat"] for r in satirlar] or [0]
        db.execute("INSERT INTO gpkg_contents (table_name, data_type, identifier, min_x, min_y, max_x, max_y, srs_id) "
                   "VALUES (?, 'features', ?, ?, ?, ?, ?, 4326)", (ad, ad, min(xs), min(ys), max(xs), max(ys)))
        db.execute("INSERT INTO gpkg_geometry_columns VALUES (?, 'geom', 'POINT', 4326, 0, 0)", (ad,))
    db.commit()
    db.close()


KANIT_KLASOR = "kirp_duzeltme"     # <ilçe klasörü>/kirp_duzeltme/ : düzeltilmiş kanıt kareleri (web /canli_kare servis eder)


def kanit_kirp_oku():
    """2026-11-24 KANIT GÖRÜNTÜSÜ DÜZELTMESİ: <ilçe klasörü>/kanit_kirp.json {kirp|ORİJİNAL ad: {dosya, durum, ...}}.
    kirp (anahtar) değişmez; yalnız gösterilen kare değişir. Geçersiz giriş (klasör dışı yol, eksik dosya) atlanır."""
    ham = d._oku_json(os.path.join(d.KLASOR, "kanit_kirp.json")) if os.path.isfile(
        os.path.join(d.KLASOR, "kanit_kirp.json")) else {}
    out = {}
    for k, v in ham.items():
        ds = (v or {}).get("dosya") or ""
        parca = ds.split("/")
        if (len(parca) != 2 or parca[0] != KANIT_KLASOR or ".." in ds or "\\" in ds or not ds.endswith(".jpg")
                or not os.path.isfile(os.path.join(d.KLASOR, KANIT_KLASOR, parca[1]))
                or v.get("durum") not in ("dogrulandi", "kismi")):
            print(f"UYARI kanit_kirp.json geçersiz giriş atlandı: {k}")
            continue
        out[k] = {"dosya": ds, "durum": v["durum"]}
    return out


SON = {"atm": [], "tur_supheli": []}   # son kayitlar() çağrısının yan ürünleri (kayitlar() dosya YAZMAZ)


def _otuzb(kayit):
    """Kayıt qwen3-vl:30b ile mi yazıldı? (model alanı olmayan eski kayıtlar 8B'dir -> eski kural geçerli)."""
    return bool(kayit) and str(kayit.get("model", "")).startswith(d.TUR_MODEL_30B)


def _model_tur(kayit):
    """Model kaydının türü (bilinmiyor/boş ya da güven<0.6 ise None)."""
    if not kayit or kayit.get("tur") in (None, "", "bilinmiyor") or kayit.get("guven", 0) < 0.6:
        return None
    return kayit["tur"]


def kayitlar():
    """Hat çıktılarından dükkân + kova kayıtları (tür kararı burada). -> (dukkan, kova, atilan). Yan etkisizdir:
    ATM noktaları SON['atm'] (main kapıdan sonra yazar), riskli tür şüphelileri SON['tur_supheli']."""
    import isletme_hat as h
    dk = d._oku_json(os.path.join(d.KLASOR, "dukkanlar_teyit.geojson"))["features"]
    kv = d._oku_json(os.path.join(d.KLASOR, "kovalar.geojson"))["features"]
    okuma = d._oku_json(d.OKUMA_YOL)
    ai_tur = d._oku_json(os.path.join(d.KLASOR, "dukkan_tur.json"))     # dukkan_tur.py (yerel Qwen, görüntü+metin)
    cephe = d._oku_json(os.path.join(d.KLASOR, "dukkan_tur_cephe.json"))  # tur_cephe.py (cephe sorusu, ek kaynak)
    # Claude'un geniş Mapillary görüntüsüyle tek tek kontrolü (2026-11-23): {kirp|ad: {tur, ad, neden}} -> her şeyi geçer.
    # tur DUKKAN_DEGIL'de (reklam_panosu, belediye_kurulus, ilan_afis...) ise kayıt atılır (haritada da yok).
    goz = d._oku_json(os.path.join(d.KLASOR, "claude_tur.json"))
    kanit = kanit_kirp_oku()
    import haiku_sinyal                                          # yalnız dosyayı OKUR; HAIKU_ACIK=0 ise {} (Haiku'suz hatla aynı çıktı)
    haiku_tur = haiku_sinyal.dukkan_oku_sinyal()
    dukkan, atilan, atm_nokta, tur_supheli, tur_celiski = [], Counter(), [], [], []
    SON["atm"], SON["tur_supheli"] = atm_nokta, tur_supheli     # yan ürünler: kapıdan sonra yazılır / D11 okur
    SON["tur_celiski"] = tur_celiski                            # kural(kesin) ≠ göz: yalnız bellekte, kural bakımı için
    for f in dk:
        p = f["properties"]
        lon, lat = f["geometry"]["coordinates"]
        # tür için tabelanın TAM okunan metni (yalnız burada kullanılır, çıktıya YAZILMAZ: kişi adı/telefon olabilir)
        a = " ".join(d._norm(p["ad"]))
        metin = " ".join(x["metin"] for k in p["kanit"] for x in okuma.get(k, {}).get("dukkanlar", [])
                         if d._ayni(a, " ".join(d._norm(x["ad"] or x["metin"]))))
        # 2026-11-27 (Opus) tür kararı v2: öncelik tablosu + gerekçe (isletme_kural.tur_karar). Kural "belirsiz"
        # (çelişki) dediyse model yanıtı YALNIZ tabela kanıtındaki türlerden biriyse kabul edilir; değilse belirsiz kalır.
        kk_ = h.tur_karar(metin or p["ad"], p["ad"])
        tur = kk_["tur"] if kk_["durum"] == "kesin" else None
        tur_kaynak = KAYNAK_KURAL if tur else KAYNAK_YOK
        gerekce = kk_["gerekce"]
        tur_kaynak_haiku = False
        if not tur:
            # 2026-11-24: EK KAYNAK (kullanıcı: "yeni yöntemi eskinin yerine koymayın"): kural karar vermediyse önce
            # cephe sorusu (tur_cephe.py: görüntü + kanıt-önce), o dosyada kayıt yoksa eski dukkan_tur.json.
            anahtar = p["kanit"][0] + "|" + p["ad"]
            cp = cephe.get(anahtar)
            ai = ai_tur.get(anahtar) or {}
            if _otuzb(cp) or _otuzb(ai):
                # 2026-11-27 (Opus) 30B kuralı: iki istem (cephe + metin/görüntü) ikisi de 30B, ikisi de güven>=0.6 ve
                # AYNI tür -> kabul; aksi belirsiz (8B'ye düşülmez). Geliştirme yarısında 13 kararın 11'i doğru;
                # tek istem/8B birleşimleri daha çok YANLIŞ karar veriyordu (yanlış > belirsiz ilkesi).
                t1, t2 = _model_tur(cp), _model_tur(ai)
                tur = t1 if _otuzb(cp) and _otuzb(ai) and t1 and t1 == t2 else None
                if not tur and (t1 or t2):
                    gerekce += f" | 30B istemler uyuşmadı (cephe {t1 or '-'}, metin {t2 or '-'})"
                    # 2026-12-02 ÜÇÜNCÜ SİNYAL (harici API): yalnız 30B'nin belirsiz bıraktığı kayıtta; sıkı kabul + 30B birleşme kuralı
                    ht = haiku_sinyal.dukkan_kabul(haiku_tur.get(anahtar), {t1, t2} - {None, ""})
                    if ht:
                        tur, tur_kaynak_haiku = ht, True
                        gerekce += f" | haiku: {ht} (30B: {t1 or '-'}/{t2 or '-'})"
            elif cp and cp.get("tur") not in (None, "", "bilinmiyor"):
                tur = cp["tur"]
            else:
                tur = ai.get("tur") if ai.get("tur") not in (None, "bilinmiyor") and ai.get("guven", 0) >= 0.6 else None
            # 2026-11-13 gözle kontrol: Qwen'in "marka_reklam" dediklerinin yarısı gerçek mağaza (Vestel, Mavi,
            # Bosch servis) -> Qwen tek başına dükkânı listeden ATAMAZ; yalnız kurallar atar. Böyleleri "belirsiz".
            if tur in h.DUKKAN_DEGIL or tur in h.RISKLI_TURLER:   # akaryakıt/banka/ATM yalnız kural_karar'dan (Opus 2026-11-24): görüntü ana katmana atayamaz
                tur = None
            if tur and kk_["durum"] == "belirsiz" and tur not in set(kk_["adaylar"]) | {x["tur"] for x in kk_["kanit"]}:
                gerekce += f" | model '{tur}' aday dışı, reddedildi"
                tur = None
            if tur:
                tur_kaynak = KAYNAK_HAIKU if tur_kaynak_haiku else KAYNAK_GORUNTU
                gerekce += f" | model: {tur}"
        # 2026-11-24 (Opus): birleşme sonrası kanit[0] kayabilir -> goz_bul diğer kanıt kırpıntılarına da bakar
        g = d.goz_bul(goz, p["kanit"], p["ad"]) or {}
        kk = d.goz_bul(kanit, p["kanit"], p["ad"]) or {}           # anahtar = kirp|ORİJİNAL ad (claude_tur gibi)
        if g.get("tur"):
            if kk_["durum"] == "kesin" and g["tur"] != kk_["tur"] and g["tur"] not in h.DUKKAN_DEGIL | {"atm"}:     # göz önceliklidir; çelişki kayda geçer (kural bakımı)
                tur_celiski.append({"ad": p["ad"], "kural": kk_["tur"], "goz": g["tur"], "gerekce": kk_["gerekce"],
                                    "kirp": p["kanit"][0]})
            tur = g["tur"]
            tur_kaynak = KAYNAK_GOZ
            gerekce += f" | göz: {tur}"
        if g.get("ad"):
            p["ad"] = g["ad"]
        # 2026-11-25 (Opus) hata sınıfı 3: test edilmiş "banka değil" kuralı göz kararını da geçer (sigorta -> ofis)
        if tur == "banka_finans" and h.banka_degil(p["ad"]):
            tur, tur_kaynak = h.banka_degil(p["ad"]), KAYNAK_KURAL
        # riskli tür gözle verilmiş ama ad/kanıt okumalarında kesin kural kanıtı yok -> DEĞİŞTİRME, kuyruğa yaz (D11)
        if tur in h.RISKLI_TURLER and tur != "atm" and tur_kaynak != KAYNAK_KURAL and not h.riskli_kanit(
                tur, [p["ad"]] + [x["ad"] or x["metin"] for k in p["kanit"] for x in okuma.get(k, {}).get("dukkanlar", [])]):
            tur_supheli.append({"ad": p["ad"], "tur": tur, "tur_kaynak": tur_kaynak, "kanit": p["kanit"],
                                "neden": "riskli_tur_kural_kaniti_yok", "lat": round(lat, 6), "lon": round(lon, 6)})
        if tur == "atm":                                  # ATM dükkân/banka sayısına katılmaz; ayrı nokta dosyası (silinmez)
            atm_nokta.append({"ad": p["ad"], "lat": round(lat, 6), "lon": round(lon, 6), "kirp": p["kanit"][0]})
        if tur in h.DUKKAN_DEGIL and tur != "kamu":       # kamu ayrı kategori olarak kalır (kullanıcı)
            atilan[tur] += 1
            continue
        dukkan.append({"ad": p["ad"], "tur": tur or "belirsiz", "tur_ad": h.TURLER.get(tur, "Belirsiz"),
                       "tur_kaynak": tur_kaynak, "tur_gerekce": gerekce,   # gerekçe yalnız bellekte (Excel/PostGIS sütunu değil)
                       "mahalle": d.ilce_ayar.mahalle(lon, lat) or "", "lat": round(lat, 6), "lon": round(lon, 6),
                       "teyit": p["teyit"], "harita_adi": ", ".join(p.get("teyit_ad") or []),
                       "kesik_ad": bool(p.get("kesik")), "foto_sayisi": p.get("mapillary_foto_sayisi"),
                       "google_maps": p["google_maps"], "mapillary": (p.get("mapillary") or [""])[0],
                       "kirp": p["kanit"][0], "kanit_kirp": kk.get("dosya"), "kanit_durum": kk.get("durum"),
                       "guven": GUVEN_AD[p.get("guven", "dusuk")],
                       "guven_neden": p.get("guven_neden", "")})
    kova = []
    for f in kv:
        p = f["properties"]
        lon, lat = f["geometry"]["coordinates"]
        kova.append({"bicim": BICIM_AD.get(p["bicim"], p["bicim"]), "kategori": p.get("kategori") or "",
                     "mahalle": p.get("mahalle") or "", "lat": round(lat, 6), "lon": round(lon, 6),
                     "teyit": p["teyit"], "gozlem": p["gozlem"], "google_maps": p["google_maps"],
                     "mapillary": p.get("mapillary") or "", "kirp": p["kanit"][0],
                     "guven": GUVEN_AD["yuksek" if p["teyit"] not in ("supheli", "sorulmadi", "haiku_coklu_kare") else "dusuk"]})
    return dukkan, kova, atilan


def yayin_kayitlari():
    """2026-12-03 (Opus): YAYIN KÜMESİ = hat kayıtları (kayitlar(), değişmedi) + ek_kayitlar.json (ek_kayit.py).
    Ek kayıt hatta zaten varsa (aynı anahtar / ortak kanıt / yakın+aynı ad) 'birlesti' sayılır, ikinci kez eklenmez.
    Ek dosyası geçersizse ek EKLENMEZ ve SON['ek_hata'] dolar -> çıktı kapısı engel yazar (sessiz kayıp yok).
    kayitlar() modül değişkeninden çağrılır (kapi_test sahte kayitlar() verebilir)."""
    import ek_kayit
    dukkan, kova, atilan = kayitlar()
    SON["hat_dukkan"] = dukkan                     # regresyon seti yalnız hattı ölçer
    veri, hata = ek_kayit.oku()
    SON["ek_hata"] = hata
    if hata or not veri:
        SON["ek"] = {}
        return dukkan, kova, atilan
    dukkan, kova, sonuc = ek_kayit.birlestir(dukkan, kova, veri)
    SON["ek"] = sonuc
    return dukkan, kova, atilan


def _ek_sayfa(wb, dukkan, kova, kalin):
    """Excel 'Ek kayıtlar' sayfası: her ek kaydın doğrulama + yayın durumu (birleşen / kaldırılan dahil, veri korunur)."""
    import ek_kayit
    veri, hata = ek_kayit.oku()
    if not veri or hata:
        return
    sonuc, _ = ek_kayit.siniflandir(dukkan, kova, veri)
    ws = wb.create_sheet("Ek kayıtlar")
    ws.append(["Ek kimliği", "Varlık", "Durum", "Yayın", "Birleştiği kayıt", "Sınıf", "Ad / biçim", "Tür", "Mahalle",
               "Enlem", "Boylam", "Doğrulama notu", "Öneri", "Eski karar", "Kaynak", "Oluşturma", "Kaldırma nedeni",
               "Mapillary"])
    for c in ws[1]:
        c.font = kalin
    for e in veri["kayitlar"]:
        r, dg, b = e["kayit"], e.get("dogrulama") or {}, sonuc.get(e["ek_id"], {})
        eski = "; ".join(f"{(v or {}).get('neden')}" for v in ((e.get("eslesme") or {}).get("eski_karar") or {}).values())
        ws.append([e["ek_id"], e["varlik"], e["durum"], b.get("durum"), b.get("hedef") or "", dg.get("sinif"),
                   r.get("ad") if e["varlik"] == "dukkan" else r.get("bicim"), r.get("tur_ad") or "",
                   r.get("mahalle"), r.get("lat"), r.get("lon"), dg.get("not") or "",
                   ", ".join(f"{k}: {v}" for k, v in (dg.get("oneri") or {}).items()), eski, e["kaynak"],
                   e["olusturma"], (e.get("kaldirma") or {}).get("neden", ""), r.get("mapillary")])
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for col, w in (("A", 30), ("E", 40), ("G", 30), ("L", 60), ("M", 40), ("N", 30)):
        ws.column_dimensions[col].width = w


def yaz(dukkan, kova, atilan=None):
    """Web haritası geojson + Excel + GeoPackage. --postgis ile kayıtlar PostGIS'ten okunmuş olarak gelir.
    Doğrudan çağırmayın: main() önce çıktı kapısını çalıştırır."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    den = d._oku_json(os.path.join(d.KLASOR, "denetim.json"))
    # web haritası
    ozellik = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
                "properties": {"sinif": "tabela", "ad": r["ad"], "tur_ad": r["tur_ad"], "tur_kaynak": r.get("tur_kaynak"),
                               "teyit": r["teyit"],
                               "guven": r["guven"], "guven_neden": r["guven_neden"],
                               "tam_adres": f"{r['mahalle']}, {d.ilce_ayar.ILCE}", "gozlem": r["foto_sayisi"],
                               "kirp": r["kirp"], "kanit_kirp": r.get("kanit_kirp"), "kanit_durum": r.get("kanit_durum"),
                               "google_url": r["google_maps"], "mapillary_url": r["mapillary"]}}
               for r in dukkan]
    for r in dukkan:                     # Excel sütunu: düzeltilmiş kanıt karesi (yoksa boş)
        r["kanit_gorsel"] = (r["kanit_kirp"] + (" (kısmi)" if r.get("kanit_durum") == "kismi" else "")
                             if r.get("kanit_kirp") else "")
    ozellik += [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
                 "properties": {"sinif": "kova", "kova_mi": "evet", "kova_bicim": r["bicim"], "teyit": r["teyit"],
                                "guven": r["guven"],
                                "tam_adres": f"{r['mahalle']}, {d.ilce_ayar.ILCE}", "gozlem": r["gozlem"],
                                "kirp": r["kirp"], "google_url": r["google_maps"], "mapillary_url": r["mapillary"]}}
                for r in kova]
    # 2026-11-30: web haritası PostGIS'ten okur; bu dosya veritabanı kapalıyken gösterilen YEDEK kopyadır ("eski veri"
    # bandıyla). Her çıktıda (atomik) yazılır ki yedek son kapıdan geçmiş hâli göstersin. tur/mahalle: web süzgeci için.
    for f, r in zip(ozellik, dukkan + kova):
        f["properties"]["mahalle"] = r["mahalle"]
        if f["properties"]["sinif"] == "tabela":
            f["properties"]["tur"] = r["tur"]
    import datetime as _dt
    d._yaz_json(os.path.join(d.KLASOR, "nesneler_zengin.geojson"), {
        "type": "FeatureCollection",
        "meta": {"kaynak": "envanter_cikti", "uretim": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                 "veri_tarihi": _dt.datetime.now().astimezone().isoformat(timespec="seconds")},
        "features": ozellik})
    try:                                 # sokak kapsaması (taranan güzergâh) — web /api/ozet de imza tutmazsa hesaplar
        import kapsama
        kapsama.guncel(d.KLASOR, d.ilce_ayar.ONBELLEK)
    except Exception as e:               # kapsama çıktıyı durdurmaz
        print("uyarı: kapsama hesaplanamadı:", e)

    # Excel
    wb = Workbook()
    kalin = Font(bold=True)
    sari = PatternFill("solid", fgColor="FFF4CC")

    def sayfa(ws, satirlar, alanlar, baslik):
        ws.append(baslik)
        for c in ws[1]:
            c.font = kalin
        for r in satirlar:
            ws.append([r[a] for a in alanlar])
            if r.get("guven") == GUVEN_AD["dusuk"]:                  # düşük güven satırı sarı
                for c in ws[ws.max_row]:
                    c.fill = sari
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions                            # filtre: ör. yalnız "Yüksek"
        for i, a in enumerate(baslik, 1):
            ws.column_dimensions[ws.cell(1, i).column_letter].width = max(10, min(40, len(a) + 6))
    ws = wb.active
    ws.title = "Dükkânlar"
    sayfa(ws, sorted(dukkan, key=lambda r: (r["mahalle"], r["tur_ad"], r["ad"])),
          ["ad", "tur_ad", "tur_kaynak", "mahalle", "guven", "guven_neden", "lat", "lon", "teyit", "harita_adi", "kesik_ad", "foto_sayisi", "google_maps",
           "mapillary", "kanit_gorsel"],
          ["Dükkân adı", "Tür", "Tür kaynağı", "Mahalle", "Güven", "Güven nedeni", "Enlem", "Boylam", "Teyit", "Haritadaki ad (Overture/OSM)", "Ad kesik?",
           "Foto sayısı", "Google Maps", "Mapillary", "Düzeltilmiş kanıt görüntüsü"])
    ws = wb.create_sheet("Kovalar")
    sayfa(ws, sorted(kova, key=lambda r: (r["mahalle"], r["bicim"])),
          ["bicim", "kategori", "mahalle", "guven", "lat", "lon", "teyit", "gozlem", "google_maps", "mapillary"],
          ["Biçim", "Atık türü", "Mahalle", "Güven", "Enlem", "Boylam", "Teyit", "Görüldüğü kare", "Google Maps", "Mapillary"])
    ws = wb.create_sheet("Mahalle özeti")
    m_dk, m_kv = Counter(r["mahalle"] for r in dukkan), Counter(r["mahalle"] for r in kova)
    m_tur = defaultdict(Counter)
    for r in dukkan:
        m_tur[r["mahalle"]][r["tur_ad"]] += 1
    ws.append(["Mahalle", "Dükkân", "Kova", "En çok dükkân türü"])
    for c in ws[1]:
        c.font = kalin
    for a, _ in sorted(d.ilce_ayar.sinir()[1]):
        ws.append([a, m_dk.get(a, 0), m_kv.get(a, 0),
                   ", ".join(f"{t} {n}" for t, n in m_tur[a].most_common(3)) or "— (görüntü yok)"])
    ws.column_dimensions["A"].width, ws.column_dimensions["D"].width = 30, 60
    ws = wb.create_sheet("Denetim")
    ws.append(["Denetim", "Durum", "Açıklama"])
    for c in ws[1]:
        c.font = kalin
    for s in den.get("denetimler", []):
        ws.append([s["kod"], s["durum"], s["mesaj"]])
    ws.append([])
    ws.append(["Genel", den.get("genel", "?"), "Otomatik denetim garanti değildir. Güven 'Düşük' satırlar sarıdır: sistem emin değil, fotoğraf bağlantısıyla bakılabilir."])
    ws.column_dimensions["A"].width, ws.column_dimensions["C"].width = 18, 110
    _ek_sayfa(wb, dukkan, kova, kalin)       # 2026-12-03: ek kayıtlar (dosya yoksa sayfa yok)
    xlsx =os.path.join(d.KLASOR, f"{os.path.basename(d.KLASOR)}_envanter.xlsx")
    wb.save(xlsx + ".tmp")                 # 2026-11-25: yarım dosya bırakmamak için önce geçici, sonra yer değiştir
    os.replace(xlsx + ".tmp", xlsx)
    # GeoPackage: ana CBS çıktısı (QGIS / belediye CBS). Excel bundan türeyen rapordur.
    T, R = "TEXT", "REAL"
    gpkg = os.path.join(d.KLASOR, f"{os.path.basename(d.KLASOR)}_envanter.gpkg")
    gpkg_yaz(gpkg + ".tmp", {
        "dukkanlar": (dukkan, [("ad", T), ("tur_ad", T), ("tur_kaynak", T), ("mahalle", T), ("guven", T), ("guven_neden", T), ("teyit", T),
                               ("foto_sayisi", "INTEGER"), ("lat", R), ("lon", R), ("mapillary", T), ("google_maps", T),
                               ("kanit_kirp", T), ("kanit_durum", T)]),
        "kovalar": (kova, [("bicim", T), ("kategori", T), ("mahalle", T), ("guven", T), ("teyit", T),
                           ("gozlem", "INTEGER"), ("lat", R), ("lon", R), ("mapillary", T), ("google_maps", T)])})
    os.replace(gpkg + ".tmp", gpkg)
    print(f"dükkân {len(dukkan)} (tür dışı atılan {dict(atilan or {})}) · kova {len(kova)} · "
          f"tür {dict(Counter(r['tur_ad'] for r in dukkan).most_common(8))}\n-> {xlsx}\n-> {gpkg}")


def main():
    """Varsayılan: kayıtlar -> PostGIS (tek doğru kaynak) -> PostGIS'ten okunup çıktılar yazılır.
    PostGIS kapalıysa (pg baslat yapılmamış) durur; --dosya ile eski yol (PostGIS'siz) kullanılabilir.
    2026-11-25: her yolda önce ÇIKTI KAPISI (cikti_kapisi.py): regresyon testi + envanter_kontrol + sayı koruma.
    Kapı kapalıysa PostGIS'e de, Excel/GPKG'ye de yazılmaz (çıkış 2). --kuru: yalnız kapı, hiçbir şey yazılmaz.
    2026-12-01: OTOMATIK_MOD=1 / --otomatik -> otomatik_mod.py (Claude'suz, insansız; ayrı klasöre yazar). Varsayılan KAPALI."""
    import otomatik_mod
    if otomatik_mod.acik():
        sys.exit(otomatik_mod.alt_surec())
    import cikti_kapisi as kapi
    dukkan, kova, atilan = yayin_kayitlari()      # 2026-12-03: hat + ek_kayitlar.json (kalıcı ek kaynak)
    if "--sadece-cikti" in sys.argv:          # QGIS'te PostGIS'e yapılan düzeltmeleri çıktılara yansıt (hat çalışmaz)
        import postgis_aktar as pa
        pg_dk, pg_kv = pa.envanter_oku()
        acik, rapor = kapi.denetle(pg_dk, pg_kv, hat_dukkan=SON["hat_dukkan"])
        if "--kuru" in sys.argv or not acik:
            sys.exit(0 if acik else 2)
        yaz(pg_dk, pg_kv)
        return kapi.kaydet(rapor, "sadece-cikti")
    acik, rapor = kapi.denetle(dukkan, kova, hat_dukkan=SON["hat_dukkan"])
    if "--kuru" in sys.argv:
        print("(--kuru: hiçbir dosya / PostGIS yazılmadı)")
        sys.exit(0 if acik else 2)
    if not acik:
        sys.exit(2)
    d._yaz_json(os.path.join(d.KLASOR, "atm_noktalari.json"), SON["atm"])
    if "--dosya" in sys.argv:
        yaz(dukkan, kova, atilan)
        return kapi.kaydet(rapor, "dosya")
    import postgis_aktar as pa
    pa.envanter_yukle(dukkan, kova)
    yaz(*pa.envanter_oku(), atilan)
    kapi.kaydet(rapor, "postgis")


if __name__ == "__main__":
    main()
