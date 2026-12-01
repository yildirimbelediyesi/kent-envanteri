# -*- coding: utf-8 -*-
#
# Yol DURUMU — Mapillary 360° fotoğraf + YOLO + yerel Ollama doğrulaması
# -------------------------------------------------------------------------------
# Mapillary'nin görüntülediği yollarda her ORNEK_ADIM_M metrede bir 360°
# fotoğraf seçilir, yolun doğrultusunda ileri bakan kare çizilir (pano_bakis),
# yol hasarı modeli çalıştırılır. Her tespit kırpılıp YEREL Ollama'ya
# (model: model_ayar.MODEL_YOL, bu bilgisayar; 2026-12-01 öncesi 8B) doğrulatılır; yalnız onaylananlar sayılır.
# Kullanıcı kuralı (2026-11-03): ince / kılcal çatlak belediye için hasar DEĞİL ->
# yalnız şiddeti "orta" ya da "agir" olan ve yama / rögar / derz olmayanlar sayılır.
#
# Puan (örnek başına): çukur 3, timsah sırtı 2, boyuna / enine çatlak 1.
# Yol parçası puanı = örnek puanlarının ortalaması:
#   0 -> iyi, < 1.5 -> orta, >= 1.5 -> kotu
#
# Model (2026-11-18 kıyası, yol_model_kiyas.py): TamAko783/YOLO26s_RDD_Base (AGPL-3.0,
# RDD2022 + UAV-PDD2023 + RoadDamageVision). Yıldırım karelerinde en az yanlış alarm.
# Eski lisanssız oracl4 modeli ve v2 sonuçları kullanılmıyor (v3 = yeni önbellek).
#
# Çalıştırma C:\yv ortamında (ultralytics + CUDA torch orada):
#   C:\yv\Scripts\python yol_durumu.py              (eksiklerin hepsi)
#   C:\yv\Scripts\python yol_durumu.py --limit=100  (deneme)
# Çıktı: yol_durumu.xlsx, yol_durumu.geojson, _mly_onbellek/yol_ornekleri.json
#        _yol_kareler/<foto_id>.jpg (hasar onaylanan karelerin işaretli hali)

import base64
import io
import json
import math
import os
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from dotenv import load_dotenv
from PIL import Image
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree

_KOKIN = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(_KOKIN, ".env"))

import mapillary_envanter as me                             # noqa: E402
from pano_bakis import bakis                                # noqa: E402

MODEL_YOL = os.path.join(_KOKIN, "_modeller", "yol_yolo", "yildirim_v2.pt")   # 2026-11-20 tur1+tur2 Claude etiketi (53 sokak ölçümü: 47/70)
# v3: TamAko + yerel Ollama + kılcal çatlak kuralı (v2 = eski lisanssız model)
ORNEK_YOL = os.path.join(_KOKIN, "_mly_onbellek", "yol_ornekleri_v5.json")
KARE_KLASOR = os.path.join(_KOKIN, "_yol_kareler_v5")
OLLAMA = "http://127.0.0.1:11434"   # 2026-12-01: çağrı yolu DEĞİŞMEDİ (yol hasarı envanterden çıkarıldı, canlı değil)
import model_ayar as _ma                                  # noqa: E402
OLLAMA_MODEL = _ma.MODEL_YOL       # tek ayar noktası (30B). Yerelde 30B yok: yeniden koşturmadan önce adres kararı gerekir
XLSX_YOL = os.path.join(_KOKIN, "yol_durumu.xlsx")
GEOJSON_YOL = os.path.join(_KOKIN, "yol_durumu.geojson")

ORNEK_ADIM_M = 25          # yol boyunca örnekleme aralığı
FOTO_ESIK_M = 8            # örnek noktaya bu kadar yakın fotoğraf
GUNCEL_YIL = 2024
GUVEN_ESIK = 0.25          # YOLO güven eşiği (TamAko temkinli; Ollama ayrıca doğrular)
MAX_KUTU_ORAN = 0.35       # karenin bu oranından büyük kutu = anlamsız (duvar vb.)
MIN_KUTU_PX = 24           # bundan küçük kutu doğrulanamaz (leke / yama karışır)
KARE_G, KARE_Y, KESIM_Y = 960, 720, 500   # kaput alttan kesilir
# 2026-11-20 kullanıcı: rögar / yama YALNIZ aşırı kot farkı, kırık / dağılmış çevre ya da çukur varsa hasar;
# hafif yükseklik veya asfaltla rampalanmış fark hasar DEĞİL.
PUAN = {"cukur": 3, "timsah_sirti": 2, "boyuna_catlak": 1, "enine_catlak": 1,
        "rogar_hasari": 2, "yama_hasari": 2}
TR_AD = {k: k for k in PUAN}                 # Excel / geojson sütunları


def _tur(ad):
    """Model sınıf adı -> Türkçe tür ('Longitudinal Crack (D00)' -> boyuna_catlak)."""
    a = ad.lower()
    if a in PUAN:                                      # ince ayarlı model Türkçe sınıf adı kullanır
        return a
    return ("boyuna_catlak" if "long" in a else "enine_catlak" if "trans" in a else
            "timsah_sirti" if "allig" in a else "cukur" if "pot" in a else a)


ESZAMANLI = 4
SAYILAN_SIDDET = {"orta", "agir"}            # hafif = kılcal / ince çatlak -> sayılmaz

DOGRULA_PROMPT = (
    "Bu bir yol fotoğrafı; otomatik bir model SARI ÇERÇEVE içinde '{tur}' gördüğünü "
    "söylüyor. O model sık yanılır (gölge, leke, asfalt yaması, yol çizgisi, rögar kapağı, "
    "ızgara, parke / kilit taşı derzi, kaldırım taşı, duvar). Çerçevenin içindeki ASFALT "
    "yüzeyde gözle açıkça görülen bir hasar var mı? Emin değilsen hasar=false de.\n"
    "Şiddet: hafif = ince / kılcal çatlak, yüzeysel; orta = belirgin açık çatlak ya da "
    "ağ şeklinde çatlama; agir = çukur, kopmuş / dağılmış asfalt, derin çökme.\n"
    "Rögar kapağı ve asfalt yaması NORMALDE hasar değildir (tur=rogar / yama, hasar=false). "
    "Yalnız şu durumlarda hasar say: rögar AŞIRI çökmüş / kalkık, kapağı kırık / eksik ya da "
    "çevresindeki asfalt kırılmış-dağılmış (tur=rogar_hasari); yama AŞIRI yüksek / çökük ya da "
    "yüzeyi dağılmış, kenarı kırılmış (tur=yama_hasari). Hafif yükseklik ya da asfaltla "
    "rampalanmış kot farkı hasar DEĞİLDİR.\n"
    "Sadece JSON dön: {{\"hasar\": true/false, \"tur\": \"cukur|timsah_sirti|boyuna_catlak|"
    "enine_catlak|rogar_hasari|yama_hasari|yama|rogar|yok\", \"siddet\": \"hafif|orta|agir\"}}"
)

_kilit = threading.Lock()
_model = None
_model_kilit = threading.RLock()          # predict de _yolo() da aynı kilidi alır


def _yolo():
    global _model
    with _model_kilit:
        if _model is None:
            from ultralytics import YOLO
            _model = YOLO(MODEL_YOL)
        return _model


# ─── 1) Örnek noktalar ──────────────────────────────────────────────────────
def ornekler_uret():
    """Yol boyunca örnek noktalar ve her birine en yakın güncel 360° fotoğraf."""
    ilce, mahalleler = me.osm_mahalleler(False)
    sokaklar = me.osm_sokaklar(False)
    _, goruntuler = me.mapillary_topla(ilce, False)
    c = ilce.centroid
    yerel = me.Yerel(c.x, c.y)
    mahalle_bul = me.MahalleBul(mahalleler)

    hucre = FOTO_ESIK_M
    izgara = defaultdict(list)
    for gid, (lon, lat, o) in goruntuler.items():
        if not o.get("is_pano") or not o.get("captured_at"):
            continue
        if time.gmtime(o["captured_at"] / 1000).tm_year < GUNCEL_YIL:
            continue
        x, y = yerel.m(lon, lat)
        izgara[(int(x // hucre), int(y // hucre))].append((x, y, str(gid), o["captured_at"]))

    ornekler = []
    for si, s in enumerate(sokaklar):
        cizgi = LineString([yerel.m(*k) for k in s["koord"]])
        cizgi_ll = LineString(s["koord"])
        adim = max(1, int(cizgi.length // ORNEK_ADIM_M))
        for j in range(adim):
            oran = (j + 0.5) / adim
            p = cizgi.interpolate(oran, normalized=True)
            cx, cy = int(p.x // hucre), int(p.y // hucre)
            aday = [g for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                    for g in izgara.get((cx + dx, cy + dy), ())
                    if math.hypot(g[0] - p.x, g[1] - p.y) <= FOTO_ESIK_M]
            if not aday:
                continue
            g = max(aday, key=lambda g: (g[3], -math.hypot(g[0] - p.x, g[1] - p.y)))
            # yol doğrultusu (ileri bakış için)
            d = cizgi.project(p)
            a = cizgi.interpolate(max(0, d - 5))
            b = cizgi.interpolate(min(cizgi.length, d + 5))
            yon = math.degrees(math.atan2(b.x - a.x, b.y - a.y)) % 360
            pl = cizgi_ll.interpolate(oran, normalized=True)
            ornekler.append({"anahtar": f"{si}:{j}", "sokak_no": si, "sokak": s["ad"] or None,
                             "mahalle": mahalle_bul(pl.x, pl.y), "lon": round(pl.x, 7),
                             "lat": round(pl.y, 7), "foto_id": g[2], "yol_yonu": round(yon, 1)})
    return [o for o in ornekler if o["mahalle"]], sokaklar


# ─── 2) Bir örneği işle ─────────────────────────────────────────────────────
def _graph(yol, **p):
    from kova_turu import _graph as g
    return g(yol, **p)


def _dogrula(kare, kutu, tur):
    from PIL import ImageDraw
    x0, y0, x1, y1 = kutu
    pay = max(1.0 * max(x1 - x0, y1 - y0), 100)        # çevre görünsün: yama mı leke mi anlaşılır
    k = kare.copy()
    ImageDraw.Draw(k).rectangle(kutu, outline=(255, 220, 0), width=3)
    k = k.crop((max(0, x0 - pay), max(0, y0 - pay),
                min(kare.width, x1 + pay), min(kare.height, y1 + pay)))
    if max(k.size) < 384:
        o = 384 / max(k.size)
        k = k.resize((round(k.width * o), round(k.height * o)), Image.LANCZOS)
    b = io.BytesIO()
    k.save(b, "JPEG", quality=90)
    govde = {"model": OLLAMA_MODEL, "stream": False, "format": "json", "think": False,
             "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 200},
             "messages": [{"role": "user", "content": DOGRULA_PROMPT.format(tur=tur),
                           "images": [base64.b64encode(b.getvalue()).decode()]}]}
    for deneme in range(3):
        try:
            r = requests.post(OLLAMA + "/api/chat", json=govde, timeout=300)
            r.raise_for_status()
            return json.loads(r.json()["message"]["content"])
        except Exception:
            time.sleep(3 * (deneme + 1))
    return {"hasar": None}


def _sayilir(d):
    """Ollama kararı -> belediye için hasar mı (kılcal çatlak, yama, rögar sayılmaz)."""
    # 2026-11-20 ölçüm (120 Claude etiketli kutu): Ollama 8B hasar/değil ayrımında iyi (belirgin 50/60 evet,
    # hasar olmayan 3/30 evet) ama şiddeti ayıramıyor (belirgin hasarın 41/50'sine "hafif" diyor). Kılcal ayrımı
    # zaten YOLO'da (eğitimde kılcal = pozitif değil) -> şiddet yalnız güven derecesine yansır.
    return d.get("hasar") is True and d.get("tur") not in ("yama", "rogar", "yok")


def ornek_isle(o):
    f = _graph(o["foto_id"], fields="computed_compass_angle,thumb_original_url,captured_at")
    if not f or f.get("computed_compass_angle") is None:
        return {"durum": "foto_alinamadi"}
    pusula = f["computed_compass_angle"]
    yon = o["yol_yonu"]
    if abs((yon - pusula + 180) % 360 - 180) > 90:       # yolun kameranın önündeki yönü
        yon = (yon + 180) % 360
    r = requests.get(f["thumb_original_url"], timeout=120)
    r.raise_for_status()
    pano = Image.open(io.BytesIO(r.content))
    kare = bakis(pano, pusula, yon, pitch=-8, fov=80, genislik=KARE_G,
                 yukseklik=KARE_Y).crop((0, 0, KARE_G, KESIM_Y))

    model = _yolo()
    with _model_kilit:
        sonuc = model.predict(kare, conf=GUVEN_ESIK, verbose=False)[0]
    adaylar = []
    for cl, s, b in zip(sonuc.boxes.cls, sonuc.boxes.conf, sonuc.boxes.xyxy):
        b = [float(v) for v in b]
        if (b[2] - b[0]) * (b[3] - b[1]) > MAX_KUTU_ORAN * KARE_G * KESIM_Y:
            continue
        if (b[1] + b[3]) / 2 < KESIM_Y * 0.45:            # ufkun üstü yol değildir
            continue
        if min(b[2] - b[0], b[3] - b[1]) < MIN_KUTU_PX:   # bu boyda karar verilemez
            continue
        adaylar.append((_tur(model.names[int(cl)]), round(float(s), 2), b))

    hasarlar, elenen = [], Counter()
    if adaylar:                         # denetim için: elenenler dahil tüm adaylar (sarı)
        from PIL import ImageDraw
        k2 = kare.copy()
        for tur, guven, b in adaylar:
            ImageDraw.Draw(k2).rectangle(b, outline=(255, 220, 0), width=3)
        os.makedirs(os.path.join(KARE_KLASOR, "aday"), exist_ok=True)
        k2.save(os.path.join(KARE_KLASOR, "aday", f"{o['foto_id']}.jpg"), quality=80)
    for tur, guven, b in adaylar:
        d = _dogrula(kare, b, tur)
        if not _sayilir(d):
            elenen["hata" if d.get("hasar") is None else "yok" if not d.get("hasar") else
                   d["tur"] if d.get("tur") in ("yama", "rogar", "yok") else "hafif"] += 1
            continue
        tur = d["tur"] if d.get("tur") in PUAN else tur        # Ollama türü daha güvenilir
        # güven: ağır hasar ya da model de emin -> yüksek; yalnız Ollama onayı -> düşük
        g = "yuksek" if d.get("siddet") in SAYILAN_SIDDET or guven >= 0.5 else "dusuk"
        hasarlar.append({"tur": tur, "yolo_guven": guven, "siddet": d.get("siddet"), "guven": g,
                         "kutu": [round(v) for v in b]})
    if hasarlar:
        from PIL import ImageDraw
        ciz = ImageDraw.Draw(kare)
        for h in hasarlar:
            ciz.rectangle(h["kutu"], outline=(255, 40, 40), width=3)
            ciz.text((h["kutu"][0] + 3, h["kutu"][1] + 3), h["tur"], fill=(255, 40, 40))
        kare.save(os.path.join(KARE_KLASOR, f"{o['foto_id']}.jpg"), quality=85)
    puan = sum(PUAN[h["tur"]] for h in hasarlar)
    return {"durum": "tamam", "aday": len(adaylar), "hasarlar": hasarlar, "puan": puan,
            "elenen": dict(elenen),
            "foto_tarih": time.strftime("%Y-%m-%d", time.gmtime(f["captured_at"] / 1000))
            if f.get("captured_at") else None}


# ─── 3) Özet ve yazım ──────────────────────────────────────────────────────
def adres(sokak, mahalle):
    """2026-11-23 açık adres (OSM sokak + mahalle): "Ankara Yolu Cd., Değirmenönü Mah., Yıldırım/Bursa"."""
    m = (mahalle or "").replace(" Mahallesi", "").strip()
    return ", ".join(x for x in (sokak or "Adsız yol", f"{m} Mah." if m else "", "Yıldırım/Bursa") if x)


def gmaps(lat, lon):
    return f"https://www.google.com/maps/search/?api=1&query={lat:.6f},{lon:.6f}"


def mly(foto_id):
    return f"https://www.mapillary.com/app/?pKey={foto_id}&focus=photo"


def _sinif(p):
    return "iyi" if p == 0 else ("orta" if p < 1.5 else "kotu")


KONTROL_YOL = r"C:\yolveri\yildirim\kontrol_karar.json"
ETIKET_KUTU = r"C:\yolveri\yildirim\oneri.json"
_KOD_TUR = {"B": "boyuna_catlak", "E": "enine_catlak", "T": "timsah_sirti", "C": "cukur"}


def kontrol_uygula(sonuc):
    """2026-11-23 Claude'un tek tek gözle kontrolü (kontrol_karar.json) -> tarama sonucunun KOPYASI.
    bulunan: D = onaylandı (yüksek güven), Y = hasar değil / kılcal (çıkarılır), B = belirsiz (düşük güven kalır)
    kaçan  : taramanın bulamadığı, Claude'un etiketlediği belirgin hasar; D = eklenir (B / Y eklenmez).
    Tarama yeniden çalışınca kararlar yine uygulanır (anahtar = örnek noktası | kutu sırası)."""
    import copy
    if not os.path.exists(KONTROL_YOL):
        return sonuc
    k = json.load(open(KONTROL_YOL, encoding="utf-8"))
    s = copy.deepcopy(sonuc)
    say = Counter()
    for anahtar, r in s.items():
        yeni = []
        for i, h in enumerate(r.get("hasarlar", [])):
            v = k.get("kontrol_bulunan", {}).get(f"{anahtar}|{i}")
            if v == "Y":
                say["cikarildi"] += 1
                continue
            if v == "D":
                h["guven"], h["kontrol"] = "yuksek", "gozle_onaylandi"
            elif v == "B":
                h["guven"], h["kontrol"] = "dusuk", "belirsiz"
            else:
                h["kontrol"] = "bakilmadi"
            yeni.append(h)
        r["hasarlar"] = yeni
    kutular = json.load(open(ETIKET_KUTU, encoding="utf-8"))
    etiket = json.load(open(ETIKET_KUTU.replace("oneri.json", "etiket.json"), encoding="utf-8"))
    for eid, v in k.get("kontrol_kacan", {}).items():
        if v != "D":
            continue
        a, j = eid.split("#")
        anahtar = a.replace("_", ":", 1)
        if s.get(anahtar, {}).get("durum") != "tamam":
            continue
        kod = etiket[eid]
        s[anahtar]["hasarlar"].append({"tur": _KOD_TUR[kod[0]], "yolo_guven": None, "siddet": None,
                                       "guven": "yuksek", "kontrol": "gozle_eklendi",
                                       "kutu": kutular[a]["kutular"][int(j)]["k"]})
        say["eklendi"] += 1
    for r in s.values():
        if r.get("durum") == "tamam":
            r["puan"] = sum(PUAN[h["tur"]] for h in r["hasarlar"])
    print("Claude kontrolü:", dict(say))
    return s


def yaz(ornekler, sonuc, sokaklar):
    sonuc = kontrol_uygula(sonuc)
    from openpyxl import Workbook
    from openpyxl.styles import Font

    tamam = [(o, sonuc[o["anahtar"]]) for o in ornekler
             if sonuc.get(o["anahtar"], {}).get("durum") == "tamam"]
    parca = defaultdict(list)
    for o, r in tamam:
        parca[o["sokak_no"]].append((o, r))

    ozellikler, parca_satir = [], []
    for si, liste in parca.items():
        p = sum(r["puan"] for _, r in liste) / len(liste)
        say = Counter(h["tur"] for _, r in liste for h in r["hasarlar"])
        o0 = liste[0][0]
        orta = liste[len(liste) // 2][0]                         # parçanın ortasındaki örnek nokta
        # fotoğraf: en çok hasarlı örneğin fotoğrafı, hasar yoksa ortadaki
        foto = max(liste, key=lambda t: (len(t[1]["hasarlar"]), t is liste[len(liste) // 2]))[0]["foto_id"]
        mah = Counter(o["mahalle"] for o, _ in liste).most_common(1)[0][0]
        satir = {"mahalle": mah,
                 "sokak": o0["sokak"], "ornek": len(liste),
                 "incelenen_m": len(liste) * ORNEK_ADIM_M, "puan": round(p, 2), "durum": _sinif(p),
                 **{t: say.get(t, 0) for t in TR_AD.values()},
                 "adres": adres(o0["sokak"], mah), "google_maps": gmaps(orta["lat"], orta["lon"]),
                 "mapillary": mly(foto)}
        parca_satir.append(satir)
        ozellikler.append({"type": "Feature", "properties": satir, "geometry": {
            "type": "LineString", "coordinates": sokaklar[si]["koord"]}})
    with open(GEOJSON_YOL, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": ozellikler}, f, ensure_ascii=False)

    wb = Workbook()
    ws = wb.active
    ws.title = "Mahalle"
    mah = defaultdict(list)
    for s in parca_satir:
        mah[s["mahalle"]].append(s)
    bas = ["mahalle", "incelenen_km", "iyi_km", "orta_km", "kotu_km", "kotu_yuzde"] + list(TR_AD.values())
    ws.append(bas)
    for ad in sorted(mah):
        km = lambda d: round(sum(s["incelenen_m"] for s in mah[ad] if d in (None, s["durum"])) / 1000, 2)
        top = km(None)
        ws.append([ad, top, km("iyi"), km("orta"), km("kotu"),
                   round(100 * km("kotu") / top, 1) if top else 0]
                  + [sum(s[t] for s in mah[ad]) for t in TR_AD.values()])

    ws2 = wb.create_sheet("Yol Parçaları")
    bas2 = (["durum", "puan", "mahalle", "sokak", "adres", "incelenen_m", "ornek"] + list(TR_AD.values())
            + ["google_maps", "mapillary"])
    ws2.append(bas2)
    for s in sorted(parca_satir, key=lambda s: -s["puan"]):
        ws2.append([s[c] for c in bas2])

    ws3 = wb.create_sheet("Hasarlar")
    bas3 = ["tur", "siddet", "guven", "kontrol", "model_puan", "mahalle", "sokak", "adres", "lat", "lon",
            "foto_tarih", "google_maps", "mapillary_url", "kare"]
    ws3.append(bas3)
    for o, r in tamam:
        for h in r["hasarlar"]:
            ws3.append([h["tur"], h["siddet"], h.get("guven"), h.get("kontrol"), h.get("yolo_guven"),
                        o["mahalle"], o["sokak"], adres(o["sokak"], o["mahalle"]),
                        o["lat"], o["lon"], r["foto_tarih"], gmaps(o["lat"], o["lon"]), mly(o["foto_id"]),
                        os.path.join(os.path.basename(KARE_KLASOR), f"{o['foto_id']}.jpg")])
    hasar_ozellik = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [o["lon"], o["lat"]]},
                      "properties": {"tur": h["tur"], "siddet": h["siddet"], "guven": h.get("guven"),
                                     "kontrol": h.get("kontrol"),
                                     "kutu": h.get("kutu"),
                                     "mahalle": o["mahalle"], "sokak": o["sokak"], "foto_tarih": r["foto_tarih"],
                                     "adres": adres(o["sokak"], o["mahalle"]),
                                     "google_maps": gmaps(o["lat"], o["lon"]),
                                     "mapillary": mly(o["foto_id"])}}
                     for o, r in tamam for h in r["hasarlar"]]
    with open(GEOJSON_YOL.replace(".geojson", "_hasarlar.geojson"), "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": hasar_ozellik}, f, ensure_ascii=False)
    for sayfa in (ws, ws2, ws3):
        for h in sayfa[1]:
            h.font = Font(bold=True)
        sayfa.freeze_panes = "B2"
        sayfa.auto_filter.ref = sayfa.dimensions
    wb.save(XLSX_YOL)
    return parca_satir


def main():
    limit = next((int(a.split("=", 1)[1]) for a in sys.argv if a.startswith("--limit=")), None)
    os.makedirs(KARE_KLASOR, exist_ok=True)
    import torch
    print("GPU:", torch.cuda.get_device_name(0) if torch.cuda.is_available() else "YOK (işlemci)", flush=True)

    ornekler, sokaklar = ornekler_uret()
    sonuc = {}
    if os.path.isfile(ORNEK_YOL):
        with open(ORNEK_YOL, encoding="utf-8") as f:
            sonuc = json.load(f)
    eksik = [o for o in ornekler if o["anahtar"] not in sonuc][:limit]
    print(f"{len(ornekler)} örnek nokta ({len(ornekler) * ORNEK_ADIM_M / 1000:.0f} km), "
          f"{len(eksik)} tanesi işlenecek", flush=True)

    def kaydet():
        with _kilit:
            with open(ORNEK_YOL, "w", encoding="utf-8") as f:
                json.dump(sonuc, f, ensure_ascii=False)

    _yolo()
    bitti = 0
    with ThreadPoolExecutor(ESZAMANLI) as hav:
        isler = {hav.submit(ornek_isle, o): o["anahtar"] for o in eksik}
        for fut in as_completed(isler):
            try:
                r = fut.result()
            except Exception as e:
                print(f"  {isler[fut]}: hata {e}", flush=True)
                continue
            with _kilit:
                sonuc[isler[fut]] = r
            bitti += 1
            if bitti % 50 == 0:
                kaydet()
                print(f"  {bitti}/{len(eksik)}", flush=True)
    kaydet()

    parca = yaz(ornekler, sonuc, sokaklar)
    tamam = [r for r in kontrol_uygula(sonuc).values() if r.get("durum") == "tamam"]
    print("\nörnek:", len(tamam), "· YOLO adayı:", sum(r["aday"] for r in tamam),
          "· onaylanan hasar:", sum(len(r["hasarlar"]) for r in tamam))
    print("hasar türleri:", dict(Counter(h["tur"] for r in tamam for h in r["hasarlar"])))
    print("yol parçaları:", dict(Counter(p["durum"] for p in parca)))
    print(f"-> {XLSX_YOL}\n-> {GEOJSON_YOL}")


if __name__ == "__main__":
    main()
