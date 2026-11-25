# -*- coding: utf-8 -*-
#
# DÜKKÂN TEYİDİ (2026-11-13, kullanıcı: "gerçekten orada var mı kontrol et")
# dukkanlar.geojson'daki her dükkân bağımsız kaynaklarla karşılaştırılır:
#   - Overture Places (Meta/Foursquare/Microsoft/AllThePlaces, CDLA) : <ilçe önbelleği>/overture_places.json
#   - OpenStreetMap dükkânları (ODbL)                                 : <ilçe önbelleği>/osm_dukkanlar.json
#   - Mapillary: dükkân kaç ayrı fotoğrafta görüldü (gözlem sayısı)
# Google Maps OTOMATİK sorgulanmaz (kullanım şartları); her kayda elle bakmak için bağlantı eklenir.
# teyit: harita_kaynagi (Overture/OSM'de aynı ad 80 m içinde) | mapillary_coklu (>=3 fotoğraf) |
#        claude_gozle (tek görüntü, Claude tabelaya bakıp doğruladı: claude_karar.json) | tek_goruntu
# Çıktı: _canli/yildirim_v2/dukkanlar_teyit.geojson (ham metin YOK; kişisel veri yazılmaz)
#   python dukkan_teyit.py

import bisect
import difflib
import glob
import json
import os
import re
import sys
from collections import Counter

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import dukkan_oku as d  # noqa: E402

CIKTI = os.path.join(d.KLASOR, "dukkanlar_teyit.geojson")
OVERTURE_YOL = os.path.join(d.ilce_ayar.ONBELLEK, "overture_places.json")
OSM_YOL = os.path.join(d.ilce_ayar.ONBELLEK, "osm_dukkanlar.json")


def overture_indir():
    """Overture Places (CDLA/Apache; açık, ücretsiz) — ilçe sınır kutusu, en yeni sürüm. Yalnız yoksa indirilir."""
    import duckdb
    a, b, c, e = d.ilce_ayar.sinir()[0].bounds
    con = duckdb.connect()
    con.execute("INSTALL httpfs;LOAD httpfs;SET s3_region='us-west-2';INSTALL spatial;LOAD spatial;")
    sur = con.execute("SELECT DISTINCT split_part(file,'/',5) r FROM glob('s3://overturemaps-us-west-2/release/*"
                      "/theme=places/type=place/*') ORDER BY r DESC LIMIT 1").fetchall()[0][0]
    yol = OVERTURE_YOL.replace("\\", "/")
    con.execute(f"""COPY (SELECT id, names.primary AS ad, basic_category AS kategori, confidence,
      operating_status AS durum, ST_X(geometry) lon, ST_Y(geometry) lat, sources[1].dataset AS kaynak
      FROM read_parquet('s3://overturemaps-us-west-2/release/{sur}/theme=places/type=place/*', hive_partitioning=1)
      WHERE bbox.xmin BETWEEN {a} AND {c} AND bbox.ymin BETWEEN {b} AND {e}) TO '{yol}' (FORMAT json, ARRAY true)""")
    print("Overture", sur, len(d._oku_json(OVERTURE_YOL)), "kayıt")


def osm_indir():
    """OSM dükkân/işletme noktaları (ODbL) — Overpass, ilçe sınır kutusu. Yalnız yoksa indirilir."""
    import requests
    a, b, c, e = d.ilce_ayar.sinir()[0].bounds
    k = f"({b},{a},{e},{c})"
    q = (f'[out:json][timeout:120];(nwr["shop"]{k};nwr["amenity"~"pharmacy|restaurant|cafe|fast_food|bank|fuel|'
         f'bakery|dentist|clinic|doctors|veterinary"]{k};nwr["craft"]{k};nwr["office"]{k};);out center tags;')
    r = requests.post("https://overpass-api.de/api/interpreter", data={"data": q}, timeout=180,
                      headers={"User-Agent": "kent-envanteri/1.0"})
    out = [{"ad": e["tags"].get("name", ""), "tur": e["tags"].get("shop") or e["tags"].get("amenity")
            or e["tags"].get("craft") or e["tags"].get("office"),
            "lat": e.get("lat") or e["center"]["lat"], "lon": e.get("lon") or e["center"]["lon"]}
           for e in r.json()["elements"] if e.get("tags")]
    d._yaz_json(OSM_YOL, out)
    print("OSM", len(out), "kayıt")


def _key(s):
    return " ".join(d._norm(s))


def _ozel(s):
    return " ".join(t for t in s.split() if t not in d.SEKTOR and t not in d.GENEL and len(t) >= 3)


def esles(a, b):
    """Sıkı eşleşme: aynı/kesik ad ya da ayırt edici kısımlar %80 benzer (genel kelime ortaklığı yetmez)."""
    if not a or not b:
        return False
    if d._ayni(a, b):
        return True
    oa, ob = _ozel(a), _ozel(b)
    if len(oa) < 4 or len(ob) < 4:
        return False
    if difflib.SequenceMatcher(None, oa, ob).ratio() >= 0.8:
        return True
    k, u = sorted((oa, ob), key=len)              # "doyuran" ~ "doyuran pide kebap"
    return len(k) >= 5 and (" " + k + " ") in (" " + u + " ")


RISK = {
    "banka_atm": r"\b(bank|banka|bankasi|akbank|halkbank|vakifbank|ziraat|garanti|bbva|yapi ?kredi|qnb|teb|"
                 r"denizbank|hsbc|ing|kuveyt|albaraka|katilim|enpara|odeabank|sekerbank|fibabanka|atm|bankamatik)\b",
    "akaryakit": r"\b(opet|shell|bp|petrol ofisi|po|total|totalenergies|aytemiz|lukoil|moil|alpet|kadoil|otogaz|lpg)\b",
    "operator_marka": r"\b(turkcell|vodafone|turk telekom|turktelekom|iddaa|ganyan|misli|nesine|milli piyango|"
                      r"coca ?cola|pepsi|algida|magnum|cola turka|efes|marlboro|camel|samsung|vestel|arcelik|beko|"
                      r"bosch|profilo|lg|philips|castrol|mobil|motul|kobifilo)\b",
    "ilan_kampanya": r"\b(indirim|kampanya|firsat|acildi|acilis|yakinda|bedava|kiralik|satilik|devren)\b",
}
_RISK = {k: re.compile(v) for k, v in RISK.items()}


def riskli(ad_norm, foto_sayisi):
    """Gözle kontrol gerektiren risk nedenleri (boş liste = risk yok)."""
    r = [k for k, rx in _RISK.items() if rx.search(ad_norm)]
    if foto_sayisi <= 1:
        r.append("tek_foto")
    return r


GUVEN_PUAN, GUVEN_FOTO = 0.8, 2


def guven(p, foto_sayisi):
    """('yuksek'|'dusuk', neden) — Excel 'Güven' sütunu ve harita rengi."""
    if p["teyit"] == "claude_gozle":
        return "yuksek", "fotoğraftan doğrulandı"
    neden = []
    if p.get("risk"):
        neden.append("riskli tür: " + ", ".join(p["risk"]))
    if (p.get("model_puan") or 0) < GUVEN_PUAN:
        neden.append(f"model puanı düşük ({p.get('model_puan')})")
    if foto_sayisi < GUVEN_FOTO:
        neden.append("az fotoğrafta görüldü")
    return ("dusuk", "; ".join(neden)) if neden else ("yuksek", "otomatik: yüksek puan, çoklu fotoğraf")


def main():
    g = d._oku_json(d.GEOJSON_YOL)
    foto = {}
    for f in glob.glob(os.path.join(d.KLASOR, "diziler", "*.json")):
        for n in d._oku_json(f).get("nesneler", []):
            if n.get("kirp"):
                foto[n["kirp"]] = (n["foto_id"], n.get("gozlem") or 1)
    if not os.path.exists(OVERTURE_YOL):
        overture_indir()
    if not os.path.exists(OSM_YOL):
        osm_indir()
    ov, osm = d._oku_json(OVERTURE_YOL), d._oku_json(OSM_YOL)
    R = sorted([(_key(r["ad"]), r["lat"], r["lon"], "overture", r["ad"]) for r in ov if r.get("ad")]
               + [(_key(r["ad"]), r["lat"], r["lon"], "osm", r["ad"]) for r in osm if r.get("ad")],
               key=lambda r: r[1])
    enl = [r[1] for r in R]
    karar = d._oku_json(os.path.join(d.KLASOR, "claude_karar.json"))
    gozle = {k.split("|")[0] for k, v in karar.items() if isinstance(v, dict) and not v.get("sil")}
    mp = d._oku_json(os.path.join(d.KLASOR, "dukkan_ad_puan.json")).get("puan", {})   # dukkan_model.py
    okuma = d._oku_json(d.OKUMA_YOL)
    say = Counter()
    for f in g["features"]:
        p = f["properties"]
        lon, lat = f["geometry"]["coordinates"]
        a = _key(p["ad"])
        i, j = bisect.bisect_left(enl, lat - 0.0008), bisect.bisect_right(enl, lat + 0.0008)
        bul = [r for r in R[i:j] if d._m((lat, lon), (r[1], r[2])) <= 80 and esles(a, r[0])]
        fot = sorted({foto[k][0] for k in p["kanit"] if k in foto})
        goz = sum(foto[k][1] for k in p["kanit"] if k in foto)
        p["teyit_kaynak"] = sorted({r[3] for r in bul})
        p["teyit_ad"] = [r[4] for r in bul][:2]
        p["mapillary_foto_sayisi"] = goz
        p["mapillary"] = [f"https://www.mapillary.com/app/?pKey={x}&focus=photo" for x in fot[:3]]
        p["google_maps"] = f"https://www.google.com/maps/search/?api=1&query={lat:.6f},{lon:.6f}"
        # 2026-11-13 kullanıcı: "en güncel Mapillary; haritalara bakma" -> teyit Mapillary fotoğrafına dayanır,
        # Overture/OSM eşleşmesi yalnız bilgi (teyit_kaynak, teyit_ad) olarak yazılır
        p["teyit"] = "claude_gozle" if set(p["kanit"]) & gozle else ("mapillary_coklu" if goz >= 3 else "tek_goruntu")
        # 2026-11-17 ad sınıflandırıcısı (yazı + görüntü + çoklu görüntü; test doğruluğu %72, eski kurallar %52):
        # karar VERMEZ, kontrolü sıralar; gözle bakılmamış ve puanı < 0.5 olan kayıt "şüpheli" olur.
        ps = [mp[kk + "|" + (x["ad"] or x["metin"])] for kk in p["kanit"] for x in okuma.get(kk, {}).get("dukkanlar", [])
              if kk + "|" + (x["ad"] or x["metin"]) in mp and d._ayni(a, " ".join(d._norm(x["ad"] or x["metin"])))]
        p["model_puan"] = round(max(ps), 3) if ps else None
        if p["teyit"] != "claude_gozle" and ps and max(ps) < 0.5:
            p["teyit"] = "supheli"
        # 2026-11-18 riskli türler (gözle kontrolde tekrar eden hatalar): ATM banka sanılır, marka logosu/reklam
        # dükkân sanılır, tek fotoğraflı kayıt. Gözle bakılmadıysa her zaman kontrol sırasına girer.
        p["risk"] = riskli(a, goz)
        if p["teyit"] != "claude_gozle" and p["risk"]:
            p["teyit"] = "supheli"
        # 2026-11-24 (Opus): tekil() bayrağı (okuma_farki / kismi_okuma / ayni_tabela / mukerrer_aday) -> gözle
        # bakılmamışsa şüpheli (güven düşük); gözle bakılmışsa bilgi olarak kalır
        if p["teyit"] != "claude_gozle" and p.get("supheli"):
            p["teyit"] = "supheli"
            p["risk"] = p["risk"] + ["ad_" + x for x in p["supheli"]]
        # 2026-11-18 otomatik mod (gözle kontrol yok): kullanıcıya güven gösterilir. Eşik ölçümü (6.400 etiket):
        # puan>=0.8 ve >=2 fotoğraf -> ~%97 doğru. Gözle bakılmış kayıt her zaman yüksek.
        p["guven"], p["guven_neden"] = guven(p, goz)
        say["guven_" + p["guven"]] += 1
        say[p["teyit"]] += 1
    d._yaz_json(CIKTI, g)
    print(len(g["features"]), "dükkân:", dict(say))
    # 2026-11-24 (Opus): şüpheli kuyruğundaki elenen okumalara Overture/OSM İPUCU (yalnız gözle bakana yardım; karar
    # kaynağı DEĞİL — kullanıcı kuralı: doğrulama Mapillary fotoğrafına göre). 60 m içinde okumaya benzeyen harita adı.
    sy = os.path.join(d.KLASOR, "dukkan_supheli.json")
    if os.path.exists(sy):
        s = d._oku_json(sy)
        for e in s.get("elenen", []):
            i, j = bisect.bisect_left(enl, e["lat"] - 0.0006), bisect.bisect_right(enl, e["lat"] + 0.0006)
            ip = []
            for o in e["okumalar"]:
                a = _key(o["okuma"])
                ip += [f"{r[3]}: {r[4]}" for r in R[i:j] if d._m((e["lat"], e["lon"]), (r[1], r[2])) <= 60
                       and a and ((len(a) >= 4 and a in r[0]) or esles(a, r[0]))]
            e["ipucu"] = sorted(set(ip))[:3]
        d._yaz_json(sy, s)
        print(f"şüpheli kuyruğu: {len(s.get('elenen', []))} elenen kırpıntı "
              f"({sum(1 for e in s.get('elenen', []) if e.get('ipucu'))} tanesinde harita ipucu) · "
              f"{len(s.get('bayrakli', []))} bayraklı kayıt")


if __name__ == "__main__":
    main()
