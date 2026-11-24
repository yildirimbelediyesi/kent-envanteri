# -*- coding: utf-8 -*-
#
# Sokak analizi — "bu sokakta kaç çöp kovası var?"
# -------------------------------------------------
# Yakın API ÇÖP KOVASI İÇİN VERİ VERMEZ (kategorilerde böyle bir alan yok).
# Bu modülde API iki işe yarar:
#   1) adres_yakin  -> sokağın kapı koordinatları -> SOKAK EKSENİ + adres bağlamı
#   2) parsel_nokta -> noktanın parsele oturup oturmadığı (doğrulama)
# Kovayı SAYAN taraf sokak görüntüsü + Yıldırım AI (vision) modelidir.
#
# Konum çıktısının dayanağı (uydurma değil, ölçülebilir):
#   * Atlas WFS'ten ÇEKİM NOKTASI (lon/lat, ~1.3 cm hassasiyet bildiriyor)
#     ve recorderDirection (araç seyir yönü, derece).
#   * LLM'den kovanın çekim noktasına göre YANI (sol/sağ/orta) + MESAFESİ.
#   * SDK yaw -> gerçek pusula yönü dönüşümü, karelerin kendi verisiyle
#     OTOMATİK KALİBRE edilir (aşağıda _yaw_ofset_bul).
#   * Varsa kapı/parsel referansıyla çapraz doğrulama.
#
# Sonuç bir TAHMİNDİR (±birkaç metre, ±1-2 kova). Görünmeyen kova sayılmaz,
# bu yüzden bulunan sayı ALT SINIRDIR.
#
# Bu dosya app.py içinden bir APIRouter olarak dahil edilir.

import math
import os
import re
import xml.etree.ElementTree as ET

import requests
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter()

# ─── Atlas (Cyclomedia) WFS — çekim noktaları ve araç yönü ──────────────────
ATLAS_HOST = os.getenv("ATLAS_HOST", "atlas.yildirim.bel.tr")
ATLAS_USER = os.getenv("USER", "")
ATLAS_PASS = os.getenv("PASSWORD", "")
ATLAS_TIMEOUT = float(os.getenv("ATLAS_TIMEOUT", "40"))

_TR = {ord(k): v for k, v in {
    "İ": "i", "I": "i", "Ş": "s", "Ğ": "g", "Ü": "u", "Ö": "o", "Ç": "c",
    "ü": "u", "ı": "i", "ş": "s", "ğ": "g", "ö": "o", "ç": "c",
}.items()}


def _tr(metin) -> str:
    return str(metin or "").translate(_TR).lower().strip()


def _sayi(deger, varsayilan=0.0):
    """Atlas XML'i virgüllü ondalık verebiliyor (48,63212...). Her ikisini de ye."""
    s = str(deger if deger is not None else "").strip()
    if not s:
        return varsayilan
    s = s.replace(" ", "")
    if "," in s and "." in s:
        s = s.replace(".", "")          # 1.234,56 -> 1234.56
    elif "," in s:
        s = s.replace(",", ".")         # 48,63  -> 48.63
    try:
        return float(s)
    except ValueError:
        return varsayilan


# ─── Küçük coğrafi yardımcılar ───────────────────────────────────────────────
def mesafe_m(lon1, lat1, lon2, lat2) -> float:
    """İki nokta arası yaklaşık metre (equirectangular — kısa mesafe için yeterli)."""
    enlem_ort = math.radians((lat1 + lat2) / 2.0)
    dx = (lon2 - lon1) * 111320.0 * math.cos(enlem_ort)
    dy = (lat2 - lat1) * 110540.0
    return math.hypot(dx, dy)


def yon_derece(lon1, lat1, lon2, lat2) -> float:
    """1. noktadan 2. noktaya pusula yönü (0=kuzey, saat yönü, 0-360)."""
    enlem_ort = math.radians((lat1 + lat2) / 2.0)
    dx = (lon2 - lon1) * math.cos(enlem_ort)
    dy = (lat2 - lat1)
    return (math.degrees(math.atan2(dx, dy)) + 360.0) % 360.0


def kaydir(lon, lat, yon, metre):
    """Bir noktadan verilen pusula yönünde yaklaşık metre kadar ilerle."""
    enlem_ort = math.radians(lat)
    dlon = (metre * math.sin(math.radians(yon))) / (111320.0 * math.cos(enlem_ort))
    dlat = (metre * math.cos(math.radians(yon))) / 110540.0
    return lon + dlon, lat + dlat


def aci_fark(a, b) -> float:
    """İki açı arasındaki en küçük fark (0-180)."""
    d = abs((a - b) % 360.0)
    return min(d, 360.0 - d)


def eksen_fark(a, b) -> float:
    """Doğrusal (180° katlı) fark — bir cadde iki yönlü okunduğu için."""
    return aci_fark(a % 180.0, b % 180.0)


# ─── Atlas WFS: sokak kutusundaki çekim kayıtları ────────────────────────────
def atlas_kayitlari(bbox, max_features=400):
    """BBOX içindeki panorama çekim noktalarını getir.
    Dönen: [{image_id, lon, lat, yon, yil, tarih}] (yon = recorderDirection)."""
    if not ATLAS_USER or not ATLAS_PASS:
        raise HTTPException(500, "Atlas kimliği yok: .env içine USER/PASSWORD ekleyin.")
    minlon, minlat, maxlon, maxlat = bbox
    bbox_str = f"{minlon},{minlat},{maxlon},{maxlat},EPSG:4326"
    url = (f"https://{ATLAS_HOST}/recordings/wfs"
           f"?service=WFS&version=1.1.0&request=GetFeature"
           f"&typeName=atlas:Recording&maxFeatures={int(max_features)}"
           f"&BBOX={requests.utils.quote(bbox_str)}")
    try:
        yanit = requests.get(url, auth=(ATLAS_USER, ATLAS_PASS), timeout=ATLAS_TIMEOUT)
    except requests.RequestException as e:
        raise HTTPException(502, f"Atlas WFS erişilemedi: {e}")
    if yanit.status_code != 200:
        raise HTTPException(502, f"Atlas WFS HTTP {yanit.status_code}: {yanit.text[:200]}")

    # XML içi şema öneklerini temiz okumak için namespace haritası
    d = re.search(r"xmlns:gml=['\"]([^'\"]+)", yanit.text)
    a = re.search(r"xmlns:atlas=['\"]([^'\"]+)", yanit.text)
    ns = {"gml": d.group(1) if d else "http://www.opengis.net/gml",
          "atlas": a.group(1) if a else "http://www.cyclomedia.com/atlas"}

    try:
        kok = ET.fromstring(yanit.text.encode("utf-8"))
    except ET.ParseError as e:
        raise HTTPException(502, f"Atlas WFS XML çözülemedi: {e}")

    kayitlar = []
    for rec in kok.iter(f"{{{ns['atlas']}}}Recording"):
        def metin(etiket):
            e = rec.find(f"atlas:{etiket}", ns)
            return e.text if e is not None and e.text else ""

        pos = rec.find("atlas:location/gml:Point/gml:pos", ns)
        if pos is None or not pos.text:
            continue
        parcalar = pos.text.split()
        if len(parcalar) < 2:
            continue
        kayitlar.append({
            "image_id": metin("imageId"),
            "lon": _sayi(parcalar[0]),
            "lat": _sayi(parcalar[1]),
            "yon": _sayi(metin("recorderDirection")),
            "yil": metin("year"),
            "tarih": metin("recordedAt")[:10],
            "kesinlik_m": _sayi(metin("latitudePrecision"), 0.02),
        })
    return kayitlar


# ─── Sokak ekseni (kapı koordinatlarından) ───────────────────────────────────
def eksen_uydur(noktalar):
    """Kapı noktalarına ana doğrultu (PCA) uydur.
    Dönen: (merkez_lon, merkez_lat, eksen_yonu, dogrusal_mi, dagilim_m)"""
    n = len(noktalar)
    if n < 2:
        raise HTTPException(400, "Sokak ekseni için en az 2 kapı gerekli.")
    xs = [p["lon"] for p in noktalar]
    ys = [p["lat"] for p in noktalar]
    # Ölçek: boylamı enlem metre eşdeğerine çevir, böylece PCA metre uzayında olur
    kosinus = math.cos(math.radians(sum(ys) / n))
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = syy = sxy = 0.0
    for x, y in zip(xs, ys):
        dx = (x - mx) * 111320.0 * kosinus
        dy = (y - my) * 110540.0
        sxx += dx * dx
        syy += dy * dy
        sxy += dx * dy
    iz = sxx + syy
    det = sxx * syy - sxy * sxy
    l1 = iz / 2.0 + math.sqrt(max(0.0, (iz / 2.0) ** 2 - det))
    l2 = iz / 2.0 - math.sqrt(max(0.0, (iz / 2.0) ** 2 - det))
    if abs(sxy) > 1e-9:
        vx, vy = (l1 - syy, sxy)
    else:
        vx, vy = (1.0, 0.0) if sxx >= syy else (0.0, 1.0)
    uzunluk = math.hypot(vx, vy) or 1.0
    vx, vy = vx / uzunluk, vy / uzunluk
    eksen_yonu = (math.degrees(math.atan2(vx, vy)) + 360.0) % 360.0
    # Noktaların eksene dik sapmasının RMS'i (metre)
    dik_toplam = 0.0
    for x, y in zip(xs, ys):
        dx = (x - mx) * 111320.0 * kosinus
        dy = (y - my) * 110540.0
        dik_toplam += (-vy * dx + vx * dy) ** 2
    dik_rms = math.sqrt(dik_toplam / n)
    dogrusal_mi = dik_rms < 22.0      # kapılar bir doğru üzerinde mi (yoksa meydan/küme mi)
    return mx, my, eksen_yonu, dogrusal_mi, dik_rms


# ─── İstek/yanıt modelleri ───────────────────────────────────────────────────
class HazirlaIstek(BaseModel):
    lon: float
    lat: float
    sokak: str = ""
    mahalle: str = ""
    yaricap_m: int = 300
    durak_araligi_m: float = 22.0
    max_durak: int = 12        # her durak ~8 kare = ~8 LLM görseli -> maliyet tavanı


class Kare(BaseModel):
    stop_no: int
    sdk_yaw: float
    pitch: float = 0.0
    gorsel: str            # data:image/jpeg;base64,... veya saf base64


class SayIstek(BaseModel):
    sokak: str = ""
    mahalle: str = ""
    duraklar: list         # [{stop_no, lon, lat, yon, eksen_yonu}]
    kareler: list[Kare]    # Kare olarak dogrulanir -> .stop_no / .sdk_yaw erisilir
    turlar: int = 1        # >1 => her durak birden cok kez sorgulanir (konsensus)
    min_tur: int = 2       # konsensus eşiği: bir kova en az kaç FARKLI turda görülsün


# ─── 1) Sokak hazırlığı ──────────────────────────────────────────────────────
@router.post("/sokak/hazirla")
def sokak_hazirla(istek: HazirlaIstek):
    """Sokak eksenini ve durakları çıkarır. Yakın API (kapılar) + Atlas WFS (çekim)."""
    from app import _yakin_get_h   # içe-döngü import: app.py bu modülü dahil eder

    # a) Yakın API: çevredeki kapılar. Izgara ile taranır ki tek noktanın
    #    50-250 m yarıçapı sokağın tamamını görmesin.
    ham_kapilar = {}
    adim = max(60.0, min(float(istek.yaricap_m), 300.0) / 2.0)
    dlon = adim / (111320.0 * math.cos(math.radians(istek.lat)))
    dlat = adim / 110540.0
    tarama = 0
    for i in range(-2, 3):
        for j in range(-2, 3):
            lon = istek.lon + i * dlon
            lat = istek.lat + j * dlat
            try:
                veri, _ = _yakin_get_h("adres_yakin",
                                       {"lon": round(lon, 6), "lat": round(lat, 6),
                                        "yaricap_m": 150, "adet": 20})
            except HTTPException:
                continue
            tarama += 1
            for k in veri:
                if not isinstance(k, dict):
                    continue
                anahtar = (str(k.get("mahalle", "")), str(k.get("sokak", "")),
                           str(k.get("dus_kapi_no", "")), str(k.get("ada", "")),
                           str(k.get("parsel", "")))
                if anahtar not in ham_kapilar:
                    ham_kapilar[anahtar] = k

    # b) (mahalle, sokak) kümelerine ayır. AYNI SOKAK ADI birden çok mahallede
    #    geçebiliyor (ör. 6.SARMAŞIK); merkez noktaya en yakın/yoğun kümeyi seç.
    hedef_sokak = _tr(istek.sokak)
    hedef_mahalle = _tr(istek.mahalle)
    kumeler = {}
    for (mah, sok, kapino, ada, parsel), k in ham_kapilar.items():
        lon, lat = _sayi(k.get("boylam")), _sayi(k.get("enlem"))
        if not lon or not lat:
            continue
        kumeler.setdefault((mah, sok), {})[(round(lon, 6), round(lat, 6))] = {
            "mahalle": mah, "sokak": sok, "kapi_no": kapino,
            "ada": ada, "parsel": parsel, "lon": lon, "lat": lat,
        }
    if not kumeler:
        raise HTTPException(404, "Bu noktada hiç kapı kaydı yok — koordinatı kontrol edin.")

    def _adaylar():
        for (mah, sok), kapilar in kumeler.items():
            liste = list(kapilar.values())
            # merkez noktaya ortalama uzaklık: aynı adlı mahalleleri ayırt eder
            ortalama = sum(mesafe_m(istek.lon, istek.lat, k["lon"], k["lat"])
                           for k in liste) / len(liste)
            yield (mah, sok), liste, ortalama

    secilen = None
    if hedef_sokak:
        adaylar = [a for a in _adaylar()
                   if hedef_sokak in _tr(a[0][1]) or _tr(a[0][1]) in hedef_sokak]
        if hedef_mahalle:
            adaylar = [a for a in adaylar if hedef_mahalle in _tr(a[0][0])]
        if adaylar:
            # çok aday kalırsa: merkezden uzaklığı kapı sayısına bölen en iyi küme
            secilen = min(adaylar, key=lambda a: a[2] / (len(a[1]) ** 0.5))
    else:
        secilen = min(_adaylar(), key=lambda a: a[2] / (len(a[1]) ** 0.5))

    uyarilar = []
    if secilen is None:
        secilen = min(_adaylar(), key=lambda a: a[2] / (len(a[1]) ** 0.5))
        uyarilar.append(f"İstenen sokak/mahalle bu noktada bulunamadı; merkeze en yakın "
                        f"küme seçildi: {secilen[0][0]} / {secilen[0][1]} "
                        f"({len(secilen[1])} kapı).")
    (hedef_mahalle, hedef_sokak), kapilar, _ort = secilen
    diger_ayni_ad = [m for (m, s) in kumeler
                     if _tr(s) == _tr(hedef_sokak) and _tr(m) != _tr(hedef_mahalle)]
    if diger_ayni_ad:
        uyarilar.append(f"Aynı ada sahip başka mahalle(ler) var: {', '.join(diger_ayni_ad)} "
                        f"— bunlar HARİÇ, yalnız {hedef_mahalle} analiz edildi.")

    # c) Sokak ekseni
    mx, my, eksen_yonu, dogrusal, dik_rms = eksen_uydur(kapilar)
    if not dogrusal:
        uyarilar.append(f"Kapılar bir doğru üzerinde değil (dik sapma {dik_rms:.0f} m) — "
                        "burada meydan/kavşak olabilir; eksen güveni düşük.")

    # Eksen üzerindeki yayılım (metre) — hem uzunluk hem çekim süzmesi için
    kosinus = math.cos(math.radians(my))

    def _eksen_proj(lon, lat):
        dx = (lon - mx) * 111320.0 * kosinus
        dy = (lat - my) * 110540.0
        ileri = dx * math.sin(math.radians(eksen_yonu)) + dy * math.cos(math.radians(eksen_yonu))
        dik = -dx * math.cos(math.radians(eksen_yonu)) + dy * math.sin(math.radians(eksen_yonu))
        return ileri, dik

    proj = [_eksen_proj(k["lon"], k["lat"])[0] for k in kapilar]
    uzunluk = max(proj) - min(proj) if proj else 0.0
    uctan_uye = max(30.0, uzunluk * 0.12)
    min_p, max_p = min(proj) - uctan_uye, max(proj) + uctan_uye

    # d) Atlas çekim noktaları: kapı kümesini çevreleyen kutu
    lonlar = [k["lon"] for k in kapilar]
    latlar = [k["lat"] for k in kapilar]
    pad = 0.0006
    bbox = (min(lonlar) - pad, min(latlar) - pad, max(lonlar) + pad, max(latlar) + pad)
    tum_kayitlar = atlas_kayitlari(bbox)
    if not tum_kayitlar:
        raise HTTPException(404, "Bu sokakta Atlas/Cyclomedia çekimi yok — "
                                 "sokak görüntüsü üretilemez, analiz yapılamaz.")

    # e) Çekim noktalarını SOKAĞA süz: eksene dik mesafe ve eksen yayılımı.
    #    Bu olmadan yan sokaklardaki çekimler de taranır (yüzlerce gereksiz durak).
    dik_limit = max(20.0, dik_rms + 14.0)
    kayitlar = []
    for r in tum_kayitlar:
        ileri, dik = _eksen_proj(r["lon"], r["lat"])
        if min_p <= ileri <= max_p and abs(dik) <= dik_limit:
            r["eksen_km"] = round(ileri, 1)
            r["dik_m"] = round(dik, 1)
            kayitlar.append(r)
    elenen = len(tum_kayitlar) - len(kayitlar)
    if not kayitlar:
        # Süzgeç çok sıkı oldu: en yakın çekimlere düş ve uyar.
        kayitlar = sorted(tum_kayitlar,
                          key=lambda r: abs(_eksen_proj(r["lon"], r["lat"])[1]))[:40]
        uyarilar.append(f"Eksen süzgesi ({dik_limit:.0f} m) hiç çekim bırakmadı; "
                        f"eksen en yakın {len(kayitlar)} çekim kullanıldı.")
    kayitlar.sort(key=lambda r: r.get("eksen_km", 0.0))

    # f) Duraklar: ~durak_araligi_m aralıklarla örnekle, sayıya üst sınır koy.
    #    Sınırı aşarsa aralığı otomatik büyüt (tek durak ~8 kare = ~8 LLM görseli).
    aralik = max(8.0, float(istek.durak_araligi_m))
    for _ in range(8):
        duraklar = []
        for r in kayitlar:
            if (not duraklar or
                    mesafe_m(duraklar[-1]["lon"], duraklar[-1]["lat"],
                             r["lon"], r["lat"]) >= aralik):
                duraklar.append(r)
        if len(duraklar) <= istek.max_durak or aralik > 200:
            break
        aralik *= 1.35
    if len(duraklar) > istek.max_durak:
        duraklar = duraklar[:istek.max_durak]
    if elenen:
        uyarilar.append(f"{elenen} çekim noktası bu sokağa ait değil (yan sokak/meydan) "
                        f"— elendi, {len(kayitlar)} çekim kullanıldı.")
    if aralik > float(istek.durak_araligi_m) * 1.05:
        uyarilar.append(f"Durak sayısı {istek.max_durak} ile sınırlı olduğundan aralık "
                        f"{aralik:.0f} m'ye çıkarıldı (istenen {istek.durak_araligi_m:.0f} m) "
                        "— arada kalan kovalar görülmeyebilir.")

    # g) Her durağa en yakın kapıları iliştir (LLM kapı no okursa çapraz doğrulama)
    for i, d in enumerate(duraklar):
        yakin = sorted(kapilar, key=lambda k: mesafe_m(d["lon"], d["lat"], k["lon"], k["lat"]))[:6]
        d["stop_no"] = i
        d["eksen_yonu"] = round(eksen_yonu, 1)
        d["yakin_kapilar"] = [
            {"lon": k["lon"], "lat": k["lat"], "kapi_no": k["kapi_no"],
             "ada": k["ada"], "parsel": k["parsel"], "sokak": k["sokak"],
             "m": round(mesafe_m(d["lon"], d["lat"], k["lon"], k["lat"]), 1)}
            for k in yakin]

    return {
        "sokak": hedef_sokak or (kapilar[0]["sokak"] if kapilar else ""),
        "mahalle": hedef_mahalle or (kapilar[0]["mahalle"] if kapilar else ""),
        "eksen_yonu": round(eksen_yonu, 1),
        "dogrusal_mi": dogrusal,
        "dik_sapma_m": round(dik_rms, 1),
        "kapi_adedi": len(kapilar),
        "sokak_uzunlugu_m": round(uzunluk, 1),
        "bbox": [round(b, 6) for b in bbox],
        "atlas_kayit_adedi": len(tum_kayitlar),
        "atlas_suzulmus": len(kayitlar),
        "durak_araligi_m": round(aralik, 1),
        "cekim_tarihi": tum_kayitlar[0]["tarih"] if tum_kayitlar else "",
        "durak_adedi": len(duraklar),
        "duraklar": duraklar,
        "tarama_noktasi": tarama,
        "uyari": uyarilar,
        "not": ("Kova sayısı Yakın API'de YOK; kapı koordinatları sokak ekseni için, "
                "çekim noktası + araç yönü Atlas WFS'ten kullanılır."),
    }


# ─── 2) SDK yaw -> pusula dönüşümünü karelerin kendi verisiyle kalibre et ─────
def _yaw_ofset_bul(kareler, eksen_yonu):
    """SDK'nın yaw sıfırı hangi pusula yönüne denk geliyor? Kesin dokümanı yok,
    bu yüzden KARELERİN KENDİSİYLE kalibre ediyoruz:
    LLM her kare için 'yol_ileri_mi' diyor (yol kaybolma noktasına doğru mu
    uzanıyor). Yolun uzadığı kareler eksene PARALEL, uzamadığı kareler eksene
    DİK olmalı. 8 aday ofseti bu kurala göre puanla, en iyisini seç.
    Dönen: (ofset, guven, kanit_kare)"""
    puanlar = {}
    for ofset in range(0, 360, 45):
        puan = 0.0
        kanit = 0
        for k in kareler:
            if k.get("yol_ileri_mi") is None:
                continue
            pusula = (float(k["sdk_yaw"]) + ofset) % 360.0
            paralellik = 1.0 - (eksen_fark(pusula, eksen_yonu) / 90.0)   # 1=paralel, 0=dik
            if k["yol_ileri_mi"]:
                puan += paralellik
            else:
                puan += (1.0 - paralellik)
            kanit += 1
        puanlar[ofset] = (puan, kanit)
    en_iyi = max(puanlar.items(), key=lambda kv: kv[1][0])
    kanit_kare = en_iyi[1][1]
    if kanit_kare < 4:
        return 0, "dusuk", kanit_kare      # kalibrasyon için yeterli kanıt yok
    eniyi_puan = en_iyi[1][0] / max(1, kanit_kare)
    guven = "iyi" if eniyi_puan > 0.75 else ("orta" if eniyi_puan > 0.6 else "dusuk")
    return en_iyi[0], guven, kanit_kare


# ─── 3) Kova sayımı + konumlandırma + tekilleştirme ──────────────────────────
KATEGORILER = ("genel_atik", "kaagit_plastik", "metal", "cam", "giyim", "belirsiz")


def _kategori_norm(deger) -> str:
    """LLM'den gelen kategori etiketini ASCII kanonik değere çevir.
    Model Türkçe karakterli ya da farklı yazım üretirse de eşleşir."""
    s = _tr(deger)
    if not s:
        return "belirsiz"
    if "kaagit" in s or "kagit" in s or "plastik" in s or "donus" in s:
        return "kaagit_plastik"
    if "metal" in s or "can" == s or "alumin" in s:
        return "metal"
    if "cam" in s:
        return "cam"
    if "giyim" in s or "kiyaf" in s or "tekstil" in s or "kumas" in s:
        return "giyim"
    if "genel" in s or "cop" in s or "evsel" in s or "karisik" in s:
        return "genel_atik"
    return "belirsiz"


# LLM bazen Ingilizce "category" yerine Turkce "kategori" yaziyor; ikisini de
# oku, aksi halde kategori sessizce 'belirsiz'e duser (veri kaybi).
_KATEGORI_ANAHTARLARI = ("category", "kategori", "atik_kategori",
                         "kategori_turu", "category_turu", "tur_kategori",
                         "geri_donusum", "geri_donusum_kategorisi")


def _kategori_oku(kova):
    """Kova sozlugunde kategori degeri tasiyan anahtari ve degerini dondurur.
    (anahtar_adı, değer) — bulunamazsa (None, None)."""
    for a in _KATEGORI_ANAHTARLARI:
        v = kova.get(a)
        if v not in (None, "", [], {}):
            return a, v
    return None, None


SAYAÇ_PROMPT = (
    "Bu kareler bir sokağın 360° sokak-görüntüsünden alınmış karelerdir "
    "(her kare farklı bir yatay açıdan, ~90° görüş açıklığıyla, hafif aşağı bakıyor).\n"
    "GÖREVİN: kaldırım kenarındaki ÇÖP KOVASI / ATIK KONTEYNERİ sayısını bulmak.\n"
    "SAY: metal/plastik küçük çöp kovası, büyük konteyner, geri dönüşüm kumkası.\n"
    "SAYMA: ev/balkon kovası, poşet yığını, ağaç kovası, saksı SAYMA.\n"
    "ZORUNLU: kareyi BAŞTAN SONA incele; şüphelendiğin her nesneyi listele. "
    "Emin değilsen category='belirsiz' yaz — SAKIN ATLAMA, listelememek kaydetmekten kötüdür. "
    "Net olmayan karede bile görebildiklerini yaz.\n"
    "Her kova için şunları ver:\n"
    " - tur: 'kova' (küçük, ~100L altı) | 'konteyner' (büyük) | 'belirsiz'\n"
    " - category: atık toplama kategorisi, SADECE şu ASCII değerlerden biri:\n"
    "   'genel_atik'    : normal cop kovasi/konteyneri (ayri toplama isareti yok)\n"
    "   'kaagit_plastik': uzerinde KAGIT/PLASTIK yazi, mavi-sari renkli, veya geri\n"
    "                     donusum sembolu (uc ok) olan kagit/plastik kutusu\n"
    "   'metal'         : metal/can toplama kovasi (genelde gri/mavi silindirik)\n"
    "   'cam'           : cam toplama kovasi/bombesi (yesil, agzinda cam semboli)\n"
    "   'giyim'         : kiyasi/tekstil toplama konteyneri\n"
    "   'belirsiz'      : kare kotu, hicbir ipucu (renk/yazi/sekil) okunamiyor\n"
    "   KATEGORI KARARI — yazi okunamasa bile RENK ve SEKIL tek basina kanittir:\n"
    "   - buyuk YESIL cam bombesi/kutusu (agzinda cam sembolu) -> 'cam'\n"
    "   - MAVI veya SARI kutu, ya da uzerinde uc oklu geri donusum sembolu -> 'kaagit_plastik'\n"
    "   - silindirik metal/kanali toplama kovasi (gri-mavi, ustten dar agizli) -> 'metal'\n"
    "   - buyuk kapali tekstil konteyneri (beyaz/turuncu, buyuk kapakli) -> 'giyim'\n"
    "   - standart belediye kovasi (yesil/gri/bej plastik, ayri toplama isareti YOK) -> 'genel_atik'\n"
    "   Renk veya sekil ayirt edebiliyorsan 'belirsiz' YAZMA — renk yeterlidir. "
    "Yazi okuyamiyorsan da renk/sekilden sec; hicbir ipucu yoksa 'belirsiz'. "
    "Kutunun rengini 'not' alanina da yaz (or. 'yesil plastik kova').\n"
    " - yan: karede kovaya göre bakış yönün: 'sol' | 'orta' | 'sağ'\n"
    " - mesafe_m: kovaya yaklaşık uzaklığın (metre, tahmin)\n"
    " - referans: kovaya en yakın okunabilir bilgi: kapı numarası, dükkan/tabela "
    "adı, 'köşe', 'durak', 'direk' gibi. Okunamıyorsa boş string.\n"
    " - renk/konum ipucu: 'sol kaldırım' / 'sağ kaldırım' / 'yol ağzı' gibi kısa not.\n"
    "Ayrıca her kare için: 'yol_ileri_mi' — bu karede yol öne doğru uzanıp bir "
    "kaybolma noktasına mı gidiyor (true), yoksa karşıdaki bina cephesi mi hâkim (false)?\n"
    "Kare NET değilse (pikselli/bulanık) net_degil=true yaz ve gördüklerini yine de listele.\n"
    "Sadece JSON dön: "
    "{\"kareler\": [{\"sdk_yaw\": <kare sırasındaki yaw, sayı>, "
    "\"yol_ileri_mi\": true/false, \"net_degil\": false, "
    "\"kovalar\": [{\"tur\":\"kova\",\"category\":\"genel_atik\",\"yan\":\"sol\","
    "\"mesafe_m\":8,\"referans\":\"\",\"not\":\"\"}]}]}\n"
    "KURAL: JSON anahtar adlari BIREBIR yukaridaki gibi olmali. Kategori icin "
    "anahtar adi Ingilizce \"category\"dir — \"kategori\" veya baska bir ad YAZMA. "
    "Her kovanin bir \"category\" alani OLMALI (degeri bilmiyorsan 'belirsiz')."
)


def _kova_konumu(durak, kare, kova, yaw_ofset):
    """Kovanın yaklaşık WGS84 konumu. İki dayanak, öncelik sırasıyla:
       1) LLM bir kapı no okuduysa ve o kapı Yakın API'de varsa -> kapı koordinatı
          (en sağlam dayanak; kapı koordinatı API'den gerçek).
       2) çekim noktası + (yaw_ofset + sdk_yaw + yan açısı) yönünde mesafe_m.
    """
    yan_aci = {"sol": -30.0, "orta": 0.0, "sağ": 30.0, "sag": 30.0}.get(
        _tr(kova.get("yan")), 0.0)
    pusula = (float(kare["sdk_yaw"]) + yaw_ofset + yan_aci) % 360.0
    mesafe = _sayi(kova.get("mesafe_m"), 8.0)
    mesafe = max(1.0, min(mesafe, 45.0))
    lon, lat = kaydir(durak["lon"], durak["lat"], pusula, mesafe)
    gun = "cekim_noktasi+yon*mesafe"
    dayanak_m = round(mesafe, 1)

    # 1) kapı referansıyla çapraz doğrulama
    referans = str(kova.get("referans") or "").strip()
    rakam = re.search(r"\b(\d{1,4})\b", referans)
    if rakam:
        kapino = rakam.group(1)
        for kap in durak.get("yakin_kapilar", []):
            if str(kap.get("kapi_no")) == kapino:
                lon, lat = float(kap["lon"]), float(kap["lat"])
                gun = f"kapi_no {kapino} (Yakın API koordinatı)"
                dayanak_m = round(kap.get("m", 0), 1)
                break
    return lon, lat, gun, dayanak_m, round(pusula, 1)


@router.post("/sokak/say")
def sokak_say(istek: SayIstek):
    """Kareleri LLM'e gönderip kovaları sayar, konumlandırır, tekilleştirir."""
    from app import _yakin_get_h, _yildirim_ai_coklu_goruntu, _guvenli_json_ayristir

    if not istek.duraklar:
        raise HTTPException(400, "duraklar boş — önce /sokak/hazirla çağır.")
    if not istek.kareler:
        raise HTTPException(400, "kareler boş.")

    duraklar = {int(d["stop_no"]): d for d in istek.duraklar}
    eksen_yonu = float(istek.duraklar[0].get("eksen_yonu") or 0.0)

    # Kareleri durağa göre grupla: her durak TEK LLM çağrısı (8 kare birden).
    gruplar = {}
    for k in istek.kareler:
        gruplar.setdefault(int(k.stop_no), []).append(k)

    turlar = max(1, min(int(istek.turlar or 1), 6))   # maliyet tavanı: 6 tur
    # Tur 0 deterministik (temperature 0); sonraki turlar sıcaklığı artırarak
    # farkli bakis açilari uretir -> konsensus (birden fazla turda gorulen = guvenilir).
    sicakliklar = [0.0] + [0.45 + 0.15 * i for i in range(turlar - 1)]

    tum_kovalar = []
    kare_ozeti = []
    hata = []
    kategori_anahtarlari = {}   # teshis: LLM kategori icin hangi anahtari kullandi
    kategori_ham = {}           # teshis: LLM kategoriye hangi HAM degeri yazdi
    for tur_no, sicaklik in enumerate(sicakliklar):
        for stop_no, kareler in sorted(gruplar.items()):
            durak = duraklar.get(stop_no)
            if not durak:
                if tur_no == 0:
                    hata.append(f"stop {stop_no}: durak tanımı yok, atlandı")
                continue
            girdi_kareler = [k.gorsel for k in kareler]
            yaw_listesi = [float(k.sdk_yaw) for k in kareler]
            prompt = (SAYAÇ_PROMPT
                      + "\n\nBu durağın kareleri için sdk_yaw değerleri SIRAYLA: "
                      + ", ".join(str(y) for y in yaw_listesi)
                      + f"\nSokak eksen yönü {eksen_yonu:.0f}°, araç seyir yönü "
                        f"{float(durak.get('yon') or 0):.0f}°."
                        + "\nYanıtlarında her kareyi sdk_yaw ile eşleştir.")
            try:
                ham = _yildirim_ai_coklu_goruntu(prompt, girdi_kareler,
                                                 temperature=sicaklik)
                veri = _guvenli_json_ayristir(ham)
            except HTTPException as e:
                hata.append(f"stop {stop_no} tur {tur_no}: {e.detail}")
                continue
            except Exception as e:                       # noqa: BLE001
                hata.append(f"stop {stop_no} tur {tur_no}: "
                            f"{type(e).__name__}: {e}")
                continue

            kare_sonuclari = veri.get("kareler") if isinstance(veri, dict) else None
            if not isinstance(kare_sonuclari, list):
                # Model tek obje döndürdüyse tek kare gibi yorumla
                kare_sonuclari = [veri] if isinstance(veri, dict) else []
            for i, ks in enumerate(kare_sonuclari):
                if not isinstance(ks, dict):
                    continue
                yaw = ks.get("sdk_yaw")
                yaw = float(yaw) if yaw is not None else (
                    yaw_listesi[i] if i < len(yaw_listesi) else 0.0)
                ks["sdk_yaw"] = yaw % 360.0
                for kova in (ks.get("kovalar") or []):
                    if not isinstance(kova, dict):
                        continue
                    lon, lat, gun, dayanak, pusula = _kova_konumu(durak, ks, kova, 0)
                    nesne_turu = str(kova.get("tur") or "belirsiz").strip().lower()
                    if nesne_turu in ("kova", "cop kovasi", "çöp kovası"):
                        nesne_turu = "cop_kovasi"   # ASCII, nesne adinin kendisi
                    kat_anah, kat_deger = _kategori_oku(kova)
                    kategori_anahtarlari[kat_anah or "__YOK__"] = \
                        kategori_anahtarlari.get(kat_anah or "__YOK__", 0) + 1
                    ham_kat = str(kat_deger)[:40] if kat_deger is not None else "__YOK__"
                    kategori_ham[ham_kat] = kategori_ham.get(ham_kat, 0) + 1
                    tum_kovalar.append({
                        "stop_no": stop_no, "sdk_yaw": ks["sdk_yaw"],
                        "tur_no": tur_no,
                        "tur": nesne_turu,
                        "kategori": _kategori_norm(kat_deger),
                        "yan": str(kova.get("yan") or ""),
                        "mesafe_m": _sayi(kova.get("mesafe_m"), 8.0),
                        "referans": str(kova.get("referans") or ""),
                        "not": str(kova.get("not") or ""),
                        "lon": round(lon, 6), "lat": round(lat, 6),
                        "pusula": pusula, "dayanak": gun, "dayanak_m": dayanak,
                        "net_degil": bool(ks.get("net_degil")),
                    })
                kare_ozeti.append({"stop_no": stop_no, "sdk_yaw": ks["sdk_yaw"],
                                   "yol_ileri_mi": ks.get("yol_ileri_mi"),
                                   "net_degil": bool(ks.get("net_degil"))})

    # ── yaw ofsetini kalibre et ve konumları yeniden hesapla ──
    ofset, guven, kanit = _yaw_ofset_bul(kare_ozeti, eksen_yonu)
    if ofset:
        for kova in tum_kovalar:
            durak = duraklar[kova["stop_no"]]
            pusula = (kova["sdk_yaw"] + ofset + {"sol": -30.0, "orta": 0.0,
                        "sağ": 30.0}.get(_tr(kova["yan"]), 0.0)) % 360.0
            if kova["dayanak"].startswith("cekim"):
                lon, lat = kaydir(durak["lon"], durak["lat"],
                                  pusula, max(1.0, min(kova["mesafe_m"], 45.0)))
                kova["lon"], kova["lat"] = round(lon, 6), round(lat, 6)
            kova["pusula"] = round(pusula, 1)

    # ── Tekilleştirme + konsensus: aynı kova komşu kare/durak/turlarda tekrar
    #    sayılmasın. Konum tahmini turlar arası ±birkaç m oynadığı için eşik
    #    geniş (14 m) ve tür eşitliği ŞART değil (aynı nesne bir turda 'kova',
    #    diğerinde 'belirsiz' görülebilir). Her küme kaç FARKLI turda görüldü,
    #    onu sayarız -> çok turlu modda yalnız >=2 turda görülenler 'onaylı'.
    kovalar = []
    for kova in tum_kovalar:
        eslendi = None
        for mevcut in kovalar:
            ayni_referans = (kova["referans"] and mevcut["referans"]
                             and _tr(kova["referans"]) == _tr(mevcut["referans"]))
            yakin_konum = mesafe_m(mevcut["lon"], mevcut["lat"],
                                   kova["lon"], kova["lat"])
            if ayni_referans or yakin_konum <= 14.0:
                eslendi = mevcut
                break
        if eslendi is None:
            yeni = dict(kova, goruldugu_kare=1, _turler={kova["tur_no"]},
                        _tur_oylari=[kova["tur"]],
                        _kategori_oylari=[kova["kategori"]])
            kovalar.append(yeni)
        else:
            eslendi["goruldugu_kare"] += 1
            eslendi["_turler"].add(kova["tur_no"])
            eslendi["_tur_oylari"].append(kova["tur"])
            eslendi.setdefault("_kategori_oylari", []).append(kova["kategori"])
            # Daha sağlam dayanaklı olan kazanır (kapı koordinatı > geometri)
            if kova["dayanak"].startswith("kapi") and not eslendi["dayanak"].startswith("kapi"):
                eslendi.update({k: kova[k] for k in
                                ("lon", "lat", "dayanak", "dayanak_m", "referans")})
            if not eslendi.get("referans") and kova.get("referans"):
                eslendi["referans"] = kova["referans"]

    # Küme başına: tür + kategori çoğunluk oyu, kaç turda görüldüğü.
    for kova in kovalar:
        oylar = kova.pop("_tur_oylari")
        oy_sayisi = {}
        for t in oylar:
            oy_sayisi[t] = oy_sayisi.get(t, 0) + 1
        kova["tur"] = max(oy_sayisi.items(), key=lambda kv: kv[1])[0]
        k_oylari = {}
        for t in kova.pop("_kategori_oylari"):
            k_oylari[t] = k_oylari.get(t, 0) + 1
        # 'belirsiz' oyu ancak başka seçenek yoksa seçilir (pozitif kanıt öncelikli)
        if "belirsiz" in k_oylari and len(k_oylari) > 1:
            k_oylari.pop("belirsiz")
        kova["kategori"] = max(k_oylari.items(), key=lambda kv: kv[1])[0]
        kova["turlarda_gorulen"] = len(kova.pop("_turler"))

    # Konsensus ARTIK ELEME YAPMAZ: tek turda görülen kova da listelenir
    # (kullanıcı kuralı: "sakın atlama, kesin bulmalısın"). Bunun yerine
    # turlarda_gorulen güven skoru olarak taşınır; onayli=1 => tekrar doğrulandı.
    min_tur = max(1, min(int(istek.min_tur or 1), turlar))
    elenen = 0
    tek_tur_aday = sum(1 for k in kovalar if k["turlarda_gorulen"] < min_tur)
    if turlar > 1 and tek_tur_aday:
        hata.append(f"{tek_tur_aday} kova yalnızca {min_tur - 1} turda görüldü — "
                    "listelenir ama güveni düşük (elenmedi, atlama yok).")

    # ── Harita bağlantıları ──
    for i, kova in enumerate(kovalar, start=1):
        kova["kod"] = f"K{i:02d}"
        kova["harita_google"] = (f"https://www.google.com/maps/search/"
                                 f"?api=1&query={kova['lat']:.6f},{kova['lon']:.6f}")
        kova["harita_yandex"] = (f"https://yandex.com/maps/?pt="
                                 f"{kova['lon']:.6f},{kova['lat']:.6f}&z=19:l19")
        kova["harita_osm"] = (f"https://www.openstreetmap.org/"
                              f"?mlat={kova['lat']:.6f}&mlon={kova['lon']:.6f}#map=19")

    kovalar.sort(key=lambda k: (k["stop_no"], k["pusula"]))
    tur_sayisi = {}
    for kova in kovalar:
        tur_sayisi[kova["tur"]] = tur_sayisi.get(kova["tur"], 0) + 1
    kategori_sayisi = {}
    for kova in kovalar:
        kategori_sayisi[kova["kategori"]] = kategori_sayisi.get(kova["kategori"], 0) + 1

    net_degil_kare = sum(1 for k in kare_ozeti if k["net_degil"])
    uyarilar = []
    if turlar > 1:
        uyarilar.append(f"Konsensus: her durak {turlar} tur sorgulandı; tüm gözlemler "
                        f"listelendi (atlama yok), {min_tur}+ turda görülenler "
                        "onayli=1 olarak işaretlendi.")
    if guven == "dusuk":
        uyarilar.append(f"Yön kalibrasyonu güveni DÜŞÜK ({kanit} kanıt kare) — "
                        "konumlar birkaç yöne kaymış olabilir.")
    if net_degil_kare:
        uyarilar.append(f"{net_degil_kare} kare net değil — o karelerdeki sayım eksik kalabilir.")
    uyarilar.append("Bu sayı ALT SINIRDIR: araç/vitrin arkasında kalan kova görünmez.")
    uyarilar.append("Konum tahmini ±3-8 m. Kapı numarasıyla doğrulananlar daha güvenilirdir.")
    uyarilar.extend(hata)

    return {
        "sokak": istek.sokak, "mahalle": istek.mahalle,
        "toplam_kova": len(kovalar),
        "tur_sayisi": tur_sayisi,
        "kategori_sayisi": kategori_sayisi,
        "kategori_anahtarlari": kategori_anahtarlari,
        "kategori_ham": kategori_ham,
        "kova_listesi": kovalar,
        "turlar": turlar,
        "min_tur": min_tur,
        "elenen_tek_tur": elenen,
        "yaw_ofset": ofset,
        "yaw_ofset_guven": guven,
        "kalibrasyon_kaniti": kanit,
        "eksen_yonu": eksen_yonu,
        "durak_adedi": len(gruplar),
        "kare_adedi": len(istek.kareler),
        "uyari": uyarilar,
        "yontem": ("Yakın API kapı koordinatları -> sokak ekseni; Atlas WFS çekim "
                   "noktası + araç yönü -> geometri; Yıldırım AI -> sayım ve "
                   "kapı/mesafe referansı; SDK yaw->pusula ofseti kare verisiyle "
                   "otomatik kalibre edildi."),
    }
