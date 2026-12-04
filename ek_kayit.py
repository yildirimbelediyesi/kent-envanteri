# -*- coding: utf-8 -*-
#
# EK KAYITLAR (2026-12-03, Opus mimari kararı) — hattın (dukkanlar_teyit / kovalar.geojson) ÜRETMEDİĞİ ama yayımlanması
# kararlaştırılmış kayıtların KALICI kaynağı: <ilçe klasörü>/ek_kayitlar.json
# Neden: 2026-12-03'te 15 dükkân + 18 kova yalnız PostGIS tarama 71'e + çıktı dosyalarına elle eklendi; hat bu
# kayıtları (eski göz 'sil' kararları yüzünden) hiç üretmediğinden her normal çalıştırmada kayboluyorlardı.
#   - Her kayıt: ek_id (tekil), varlik (dukkan|kova), kaynak (PostGIS tarama kaynağı), olusturma, durum,
#     dogrulama (göz denetimi: varlık/ad/tür ayrı), eslesme (eski envanter / eski karar ile ilişkisi), kayit (yayın alanları)
#   - durum: dogrulandi -> güven "Yüksek" yayımlanır | inceleme -> güven "Düşük" + "İNCELEME" notuyla yayımlanır
#     (veri korunur, asla Yüksek olmaz) | kaldirildi -> yayımlanmaz; 'kaldirma' {neden, zaman, kim} ZORUNLU.
#   - Kayıt dosyadan SİLİNMEZ: kaldırmak = durum 'kaldirildi'. Silinen kimlik çıktı kapısında engeldir.
#   - Dedup (her çalıştırmada): hat kaydıyla aynı anahtar / ortak kanıt kırpıntısı / yakın+aynı ad (dükkân 25 m,
#     kova 6 m aynı biçim) -> "birlesti" (hat kazanır, ek yayımlanmaz, Excel 'Ek kayıtlar' sayfasında görünür).
# Okuyan: envanter_cikti.yayin_kayitlari (yayın kümesi), cikti_kapisi (sınıflama), postgis_aktar (kaynak bazında yenileme).
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dukkan_oku as d  # noqa: E402

DOSYA = "ek_kayitlar.json"
SURUM = 1
DURUMLAR = ("dogrulandi", "inceleme", "kaldirildi")
VARLIKLAR = ("dukkan", "kova")
KORUNAN_KAYNAK = {"mapillary_envanter", "yol_durumu"}     # hattın kendi taramaları: ek kayıt bunlara yazamaz
DUKKAN_M = 25.0                                           # dedup: yakın + aynı ad (d._ayni)
KOVA_M = 6.0                                              # dedup: kova_son ESKI_BIRLESTIR_M (aynı biçim / belirsiz)
DK_ZORUNLU = ("ad", "tur", "tur_ad", "tur_kaynak", "mahalle", "lat", "lon", "teyit", "google_maps", "mapillary", "kirp")
KV_ZORUNLU = ("bicim", "mahalle", "lat", "lon", "teyit", "google_maps", "mapillary", "kirp")
BELIRSIZ_BICIM = {None, "", "diğer / belirsiz", "diger"}


class EkHata(Exception):
    pass


def yol(klasor=None):
    return os.path.join(klasor or d.KLASOR, DOSYA)


def anahtar(varlik, r):
    """PostGIS anahtarıyla aynı: dükkân kirp|ad, kova kirp."""
    return f"{r['kirp']}|{r['ad']}" if varlik == "dukkan" else r["kirp"]


def denetle_veri(veri):
    """Biçim denetimi -> hata listesi (boş = geçerli)."""
    h = []
    if not isinstance(veri, dict) or veri.get("surum") != SURUM or not isinstance(veri.get("kayitlar"), list):
        return [f"{DOSYA}: surum={SURUM} ve 'kayitlar' listesi gerekli"]
    gor_id, gor_an = set(), set()
    for i, e in enumerate(veri["kayitlar"]):
        k = e.get("ek_id") if isinstance(e, dict) else None
        if not k:
            h.append(f"#{i}: ek_id yok")
            continue
        if k in gor_id:
            h.append(f"{k}: ek_id yinelenmiş")
        gor_id.add(k)
        if e.get("varlik") not in VARLIKLAR:
            h.append(f"{k}: varlik {e.get('varlik')!r} (dukkan|kova)")
            continue
        if e.get("durum") not in DURUMLAR:
            h.append(f"{k}: durum {e.get('durum')!r} ({'|'.join(DURUMLAR)})")
        if not e.get("kaynak") or e["kaynak"] in KORUNAN_KAYNAK:
            h.append(f"{k}: kaynak {e.get('kaynak')!r} geçersiz (hat kaynakları {sorted(KORUNAN_KAYNAK)} kullanılamaz)")
        if not e.get("olusturma"):
            h.append(f"{k}: olusturma tarihi yok")
        dg = e.get("dogrulama") or {}
        if not dg.get("kim") or not dg.get("sinif"):
            h.append(f"{k}: dogrulama.kim / dogrulama.sinif yok")
        if e.get("durum") == "kaldirildi":
            km = e.get("kaldirma") or {}
            if not all(km.get(x) for x in ("neden", "zaman", "kim")):
                h.append(f"{k}: kaldirildi ama kaldirma{{neden, zaman, kim}} eksik")
        r = e.get("kayit") or {}
        eksik = [a for a in (DK_ZORUNLU if e.get("varlik") == "dukkan" else KV_ZORUNLU) if r.get(a) in (None, "")]
        if eksik:
            h.append(f"{k}: kayit alanı eksik {eksik}")
            continue
        try:
            float(r["lat"]), float(r["lon"])
        except (TypeError, ValueError):
            h.append(f"{k}: lat/lon sayı değil")
            continue
        an = (e["varlik"], anahtar(e["varlik"], r))
        if an in gor_an:
            h.append(f"{k}: aynı anahtar başka ek kayıtta ({an[1]})")
        gor_an.add(an)
    return h


def oku(klasor=None):
    """-> (veri | None, hatalar). Dosya yoksa (None, []). Geçersizse hatalar dolu (kapı engel yazar)."""
    y = yol(klasor)
    if not os.path.isfile(y):
        return None, []
    try:
        veri = d._oku_json(y)
    except Exception as ex:                      # bozuk JSON: kapı engeli (sessizce boş sayılmaz)
        return None, [f"{DOSYA} okunamadı: {ex.__class__.__name__}: {ex}"]
    return veri, denetle_veri(veri)


def yayin_satiri(e):
    """Ek kaydın yayın satırı. inceleme ASLA 'Yüksek' olmaz."""
    r = dict(e["kayit"])
    r["lat"], r["lon"] = round(float(r["lat"]), 6), round(float(r["lon"]), 6)
    dg = e.get("dogrulama") or {}
    if e["durum"] == "dogrulandi":
        r["guven"] = "Yüksek"
        neden = f"ek kayıt {e['ek_id']}: doğrulandı ({dg.get('kim')})"
    else:
        r["guven"] = "Düşük"
        neden = f"İNCELEME (ek kayıt {e['ek_id']}): {dg.get('not') or dg.get('sinif')}"
    if e["varlik"] == "dukkan":
        r["guven_neden"] = neden
        for a, v in (("kanit_kirp", None), ("kanit_durum", None), ("harita_adi", ""), ("kesik_ad", False),
                     ("foto_sayisi", None), ("tur_gerekce", "ek kayıt (ek_kayitlar.json)")):
            r.setdefault(a, v)
    else:
        r.setdefault("kategori", "")
        r.setdefault("gozlem", 1)
    r["_kaynak"] = e["kaynak"]                   # postgis_aktar: hangi taramaya yazılacak (sütun değil)
    r["_ek_id"] = e["ek_id"]
    return r


def _kanitlar(e):
    return set(e.get("kanit") or []) | {e["kayit"]["kirp"]}


def eslesen(varlik, e, satirlar):
    """Ek kaydın satirlar içindeki dedup karşılığı (ilk eşleşen satır) ya da None.
    Dükkân: aynı anahtar | ortak kanıt kırpıntısı + aynı ad | DUKKAN_M içinde aynı ad.
    Kova: aynı/ortak kırpıntı | KOVA_M içinde aynı biçim ya da biçimi belirsiz."""
    r = e["kayit"]
    la, lo = float(r["lat"]), float(r["lon"])
    an, kn = anahtar(varlik, r), _kanitlar(e)
    if varlik == "dukkan":
        ad = " ".join(d._norm(r["ad"]))
        for s in satirlar:
            if anahtar(varlik, s) == an:
                return s
        for s in satirlar:
            ayni = d._ayni(ad, " ".join(d._norm(s["ad"])))
            if ayni and (s["kirp"] in kn or d._m((la, lo), (s["lat"], s["lon"])) <= DUKKAN_M):
                return s
        return None
    for s in satirlar:
        if s["kirp"] in kn:
            return s
    for s in satirlar:
        if ((r["bicim"] in BELIRSIZ_BICIM or s.get("bicim") in BELIRSIZ_BICIM or r["bicim"] == s.get("bicim"))
                and d._m((la, lo), (s["lat"], s["lon"])) <= KOVA_M):
            return s
    return None


def birlestir(hat_dk, hat_kv, veri):
    """Hat kayıtları + ek kayıtlar -> (dukkan, kova, sonuc). Hat listeleri DEĞİŞTİRİLMEZ (kopya döner).
    sonuc: {ek_id: {"durum": yayinda|birlesti|kaldirildi, "varlik", "tur"/"bicim", "hedef": anahtar|None}}"""
    dk, kv, sonuc = list(hat_dk), list(hat_kv), {}
    for e in (veri or {}).get("kayitlar", []):
        v = e["varlik"]
        bilgi = {"varlik": v, "durum_kayit": e["durum"], "tur": e["kayit"].get("tur") if v == "dukkan" else None,
                 "bicim": e["kayit"].get("bicim") if v == "kova" else None, "hedef": None}
        if e["durum"] == "kaldirildi":
            sonuc[e["ek_id"]] = dict(bilgi, durum="kaldirildi")
            continue
        hedef_liste = dk if v == "dukkan" else kv
        s = eslesen(v, e, hedef_liste)
        if s is not None:
            sonuc[e["ek_id"]] = dict(bilgi, durum="birlesti", hedef=anahtar(v, s), hedef_ad=s.get("ad"))
            continue
        hedef_liste.append(yayin_satiri(e))
        sonuc[e["ek_id"]] = dict(bilgi, durum="yayinda")
    return dk, kv, sonuc


def _ek_satiri_mi(s, e, bellek=False):
    """Anahtarı ek kayıtla aynı olan satır bu ek kaydın yayın satırı mı? yayin_satiri '_ek_id' koyar (bellek=True:
    küme yayin_kayitlari'ndan, '_ek_id'siz satır hattındır); PostGIS'ten okunan dükkânda guven_neden ek kimliğini
    taşır. Kökeni belirlenemeyen satır (PostGIS kova) ek satırı sayılır (temkinli: inceleme Yüksekse kapı kapanır)."""
    if "_ek_id" in s or bellek:
        return s.get("_ek_id") == e["ek_id"]
    if s.get("guven_neden") is not None:
        return e["ek_id"] in s["guven_neden"]
    return True


def siniflandir(dukkan, kova, veri):
    """Yayımlanacak (ya da PostGIS'ten okunmuş) kümede her ek kaydın yeri:
    yayinda (anahtarla var) | birlesti (dedup karşılığı var) | kaldirildi | kayip (YOK -> kapı engeli).
    Ayrıca yayinda olan 'inceleme' kaydı 'Yüksek' ise 'yuksek_inceleme' listesine girer (kapı engeli)."""
    sonuc, yuksek = {}, []
    idx = {"dukkan": {anahtar("dukkan", r): r for r in dukkan}, "kova": {anahtar("kova", r): r for r in kova}}
    ek_an = {(e["varlik"], anahtar(e["varlik"], e["kayit"])) for e in (veri or {}).get("kayitlar", [])}
    bellek = any("_ek_id" in r for r in list(dukkan) + list(kova))
    for e in (veri or {}).get("kayitlar", []):
        v = e["varlik"]
        b = {"varlik": v, "durum_kayit": e["durum"], "tur": e["kayit"].get("tur") if v == "dukkan" else None,
             "bicim": e["kayit"].get("bicim") if v == "kova" else None, "hedef": None}
        if e["durum"] == "kaldirildi":
            sonuc[e["ek_id"]] = dict(b, durum="kaldirildi")
            continue
        an = anahtar(v, e["kayit"])
        s = idx[v].get(an)
        if s is not None and not _ek_satiri_mi(s, e, bellek):     # aynı anahtar ama satır hattın: birlestir() gibi hat kazanır
            sonuc[e["ek_id"]] = dict(b, durum="birlesti", hedef=an)
            continue
        if s is not None:
            sonuc[e["ek_id"]] = dict(b, durum="yayinda")
            if e["durum"] != "dogrulandi" and s.get("guven") == "Yüksek":
                yuksek.append(e["ek_id"])
            continue
        diger = [r for r in (dukkan if v == "dukkan" else kova) if (v, anahtar(v, r)) not in ek_an]
        s = eslesen(v, e, diger)
        sonuc[e["ek_id"]] = dict(b, durum="birlesti" if s is not None else "kayip",
                                 hedef=anahtar(v, s) if s is not None else None)
    return sonuc, yuksek


def kaynaklar(veri):
    """Ek dosyasının bildirdiği PostGIS tarama kaynakları (kaldırılanlar dahil: boşalan kaynak da yenilenir)."""
    return sorted({e["kaynak"] for e in (veri or {}).get("kayitlar", [])})


def ozet(sonuc):
    """Geçmişe yazılacak biçim: {yayinda:[...], birlesti:[...], kaldirildi:[...], kayip:[...]} (ek_id listeleri)."""
    out = {}
    for k, b in sorted(sonuc.items()):
        out.setdefault(b["durum"], []).append(k)
    return out


def zaman():
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
