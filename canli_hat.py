# -*- coding: utf-8 -*-
#
# CANLI HAT — sıralı kareler (Mapillary dizisi; sonra ek çekim videosu) -> kova / tabela konumları
# ------------------------------------------------------------------------------------------
# Kullanıcı hedefi (2026-11-03): ek çekim + araç çekiminden "şurada kova, şurada tabela" çıkaran
# hat. Ek veri gelene kadar Mapillary 360° dizileri video gibi kullanılır; yalnız GİRİŞ değişir.
#
#   giriş     : Kare(zaman, lon, lat, yön, görüntü)       — mapillary_dizi() / (sonra) ek_video()
#   görüşler  : 360° kareden GORUSLER açılarında düz kareler (ek kaynağın göreceğine benzer)
#   tespit    : SAM 3 yazılı istem (şimdi); sonra aynı arayüzle YOLO
#   takip     : HARİTA üzerinde: her tespit kameradan bir bakış IŞINI; farklı karelerin ışınları
#               aynı noktada kesişiyorsa aynı nesne (tek sayılır), kesişim = nesnenin konumu
#   konum     : >=2 ışın varsa en küçük kareler kesişimi; tek ışında kova için yer düzlemi
#               (kamera yüksekliği + kutunun alt kenarı açısı)
#   kontrol   : mevcut envanterle (mapillary_envanter.sqlite) güzergah boyunca eşleştirme
#
# Çıktı: _canli/<ad>/nesneler.geojson, ozet.json, kirp/<nesne>.jpg (en büyük göründüğü kare)
# Kullanım: C:\yv\Scripts\python.exe canli_hat.py --dizi=<sequence_id> [--ad=eflak] [--bbox=lon0,lat0,lon1,lat1]

import io
import json
import math
import os
import sqlite3
import sys
import time
from collections import Counter

import numpy as np
import requests
from PIL import Image, ImageDraw

import canli_yollari
import kova_turu as yd                      # _graph (Mapillary Graph API, .env token)
from pano_bakis import bakis

_KOKIN = os.path.dirname(os.path.abspath(__file__))
CIKTI = canli_yollari.CANLI                 # _canli (aktif çalışmalar); eski çalışmalar _arsiv/canli_eski
ONBELLEK = canli_yollari.MLY_KARELER        # _canli/mly_kareler panorama önbelleği: yerinde (taşınmadı)
DB_YOL = os.path.join(_KOKIN, "mapillary_envanter.sqlite")
MODEL_YOL = os.path.join(_KOKIN, "_modeller", "sam3", "sam3.pt")

GORUSLER = (-80, 0, 80)          # 360° karede bakış açıları (araç yönüne göre)
FOV, GW, GH = 100, 960, 640      # düz kare
KAMERA_Y_M = 2.5                 # kamera yerden yüksekliği (Mapillary araç tavanı; ek kaynakta ayarlanır)
ISTEM = {                        # istem -> sınıf
    "trash can": "kova", "dumpster": "kova", "wheelie bin": "kova",
    "litter bin attached to a pole": "kova", "metal litter bin mounted on a pole": "kova", "wooden slatted litter bin": "kova",
    "park litter bin on a stand": "kova", "recycling bin": "kova", "clothing donation bin": "kova",
    "store sign": "tabela",
    # karıştırıcılar (sınıf yok). 2026-11-11 sam3_ayar.py ölçümü (hakem tur3+4, 289 soru): kova için HİÇBİR
    # karıştırıcı bastırması işe yaramadı (SAM 3 gri konteynere de "utility box/electrical cabinet" diyor,
    # bastırma gerçek kovaları siliyordu: bulma 36->24). Tabela: trafik levhası/ışığı bastırması yanlış alarmı
    # %44->%30 indirdi. "billboard" artık tabela DEĞİL (kullanıcı: reklam panosu dükkân değil).
    "traffic sign": None, "road sign": None, "traffic light": None,
}
ESIK = {"kova": 0.55, "tabela": 0.35}            # eski: 0.45 / 0.45 (+ billboard tabela, araba/dolap bastırma)
BASTIR = {"kova": set(), "tabela": {"traffic sign", "road sign", "traffic light"}}
BASTIR_PUAN, BASTIR_IOU = 0.4, 0.3
MIN_KUTU_PX = 18
ESLE_ACI = 4.0                   # ışın, nesnenin tahmini konumundan en çok bu kadar sapabilir (°)
ESLE_KARE = 10                   # nesne en son bu kadar kare önce görüldüyse hâlâ eşlenebilir
MIN_M, MAX_M = 2.0, 35.0         # kamera-nesne uzaklık aralığı
ENVANTER_ESLE_M = {"kova": 8.0, "tabela": 10.0}
KORIDOR_M = 25.0                 # güzergaha bu kadar yakın envanter nesneleri kontrole girer


# ─── yerel metrik koordinat ──────────────────────────────────────────────
class Yerel:
    def __init__(self, lon0, lat0):
        self.lon0, self.lat0 = lon0, lat0
        self.kx = 111320.0 * math.cos(math.radians(lat0))
        self.ky = 110540.0

    def xy(self, lon, lat):
        return (lon - self.lon0) * self.kx, (lat - self.lat0) * self.ky

    def lonlat(self, x, y):
        return self.lon0 + x / self.kx, self.lat0 + y / self.ky


def _yon_vektor(yon):
    r = math.radians(yon)
    return math.sin(r), math.cos(r)          # pusula: 0 = kuzey (+y), 90 = doğu (+x)


def _yon(dx, dy):
    return math.degrees(math.atan2(dx, dy)) % 360


def _aci_fark(a, b):
    return abs((a - b + 180) % 360 - 180)


# ─── 1) GİRİŞ: Mapillary dizisi ──────────────────────────────────────────
def mapillary_dizi(dizi_id, bbox=None):
    """Dizideki kareler zaman sırasıyla: [{id, zaman, lon, lat, pusula, yol}] (360° görüntü önbellekli)."""
    os.makedirs(ONBELLEK, exist_ok=True)
    kimlikler = [x["id"] for x in (yd._graph("image_ids", sequence_id=dizi_id) or {}).get("data", [])]
    kareler = []
    for k in kimlikler:
        f = yd._graph(k, fields="captured_at,computed_geometry,computed_compass_angle,is_pano,thumb_original_url")
        if not f or not f.get("is_pano") or f.get("computed_compass_angle") is None or not f.get("computed_geometry"):
            continue
        lon, lat = f["computed_geometry"]["coordinates"]
        if bbox and not (bbox[0] <= lon <= bbox[2] and bbox[1] <= lat <= bbox[3]):
            continue
        yol = os.path.join(ONBELLEK, f"{k}.jpg")
        if not os.path.exists(yol):
            r = requests.get(f["thumb_original_url"], timeout=120)
            r.raise_for_status()
            with open(yol, "wb") as o:
                o.write(r.content)
        kareler.append({"id": k, "zaman": f["captured_at"], "lon": lon, "lat": lat,
                        "pusula": f["computed_compass_angle"], "yol": yol})
    return sorted(kareler, key=lambda x: x["zaman"])


# ─── 2) TESPİT: SAM 3 (sonra aynı arayüzle YOLO) ─────────────────────────
class Sam3Tespit:
    def __init__(self):
        from ultralytics.models.sam import SAM3SemanticPredictor
        self.p = SAM3SemanticPredictor(overrides=dict(model=MODEL_YOL, task="segment", mode="predict",
                                                      conf=0.3, half=True, save=False, verbose=False))

    def __call__(self, goruntu):
        """-> [(sınıf, puan, [x0,y0,x1,y1])] — karıştırıcıyla (pano, araba) çakışan tespitler atılır."""
        self.p.set_image(np.asarray(goruntu)[:, :, ::-1].copy())    # BGR
        r = self.p(text=list(ISTEM))[0]
        if r.boxes is None:
            return []
        ham = [(ISTEM[r.names[int(c)]], float(s), [float(v) for v in b], r.names[int(c)])
               for c, s, b in zip(r.boxes.cls.tolist(), r.boxes.conf.tolist(), r.boxes.xyxy.tolist())]
        bastir = {k: [b for s_, p, b, ad in ham if s_ is None and ad in v and p >= BASTIR_PUAN]
                  for k, v in BASTIR.items()}
        ham = [h[:3] for h in ham]
        cikti = []
        for sinif, puan, b in sorted((h for h in ham if h[0]), key=lambda h: -h[1]):
            if puan < ESIK[sinif] or min(b[2] - b[0], b[3] - b[1]) < MIN_KUTU_PX:
                continue
            if any(_iou(b, x) > BASTIR_IOU for x in bastir[sinif]):     # trafik levhası/ışığı daha iyi açıklıyorsa
                continue
            if any(s == sinif and _iou(b, x) > 0.5 for s, _, x in cikti):
                continue
            cikti.append((sinif, puan, b))
        return cikti


def _iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    i = ix * iy
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i + 1e-9)


# ─── 3) TAKİP + KONUM (harita üzerinde ışınlar) ──────────────────────────
class Nesne:
    def __init__(self, no, sinif):
        self.no, self.sinif = no, sinif
        self.isinlar = []            # (ox, oy, yön, yer_uzaklik|None, kare_sira, puan, kutu_alani, kırpıntı)
        self.p = None                # (x, y)

    def konum_hesapla(self):
        yonler = [i[2] for i in self.isinlar]
        yayilim = max(_aci_fark(a, b) for a in yonler for b in yonler) if len(yonler) > 1 else 0
        if len(self.isinlar) >= 2 and yayilim >= 3:
            A, bb = np.zeros((2, 2)), np.zeros(2)
            for ox, oy, yon, *_ in self.isinlar:
                u = np.array(_yon_vektor(yon))
                M = np.eye(2) - np.outer(u, u)
                A += M
                bb += M @ np.array([ox, oy])
            self.p = tuple(np.linalg.solve(A, bb))
            return
        yer = [(i[0], i[1], i[2], i[3]) for i in self.isinlar if i[3]]
        if yer:                                   # yer düzlemi tahmini (yalnız kova)
            x = np.mean([o + d * _yon_vektor(y)[0] for o, _, y, d in yer])
            y = np.mean([q + d * _yon_vektor(yy)[1] for _, q, yy, d in yer])
            self.p = (float(x), float(y))

    def son_kare(self):
        return self.isinlar[-1][4]


def _iki_isin_kesisim(a, b):
    """a, b: (ox, oy, yön). Önlerinde kesişiyorlarsa (x, y), yoksa None."""
    u, v = np.array(_yon_vektor(a[2])), np.array(_yon_vektor(b[2]))
    M = np.array([u, -v]).T
    if abs(np.linalg.det(M)) < 1e-3:
        return None
    t = np.linalg.solve(M, np.array([b[0] - a[0], b[1] - a[1]]))
    if t[0] < MIN_M or t[1] < MIN_M or t[0] > MAX_M or t[1] > MAX_M:
        return None
    return a[0] + t[0] * u[0], a[1] + t[0] * u[1]


def takip(isin, nesneler, sira):
    """Işını mevcut bir nesneye bağla ya da yeni nesne aç."""
    ox, oy, yon, sinif = isin[0], isin[1], isin[2], isin[-1]
    en_iyi, en_iyi_puan = None, 1e9
    for n in nesneler:
        if n.sinif != sinif or sira - n.son_kare() > ESLE_KARE:
            continue
        if n.p is not None and len(n.isinlar) >= 2:
            d = math.hypot(n.p[0] - ox, n.p[1] - oy)
            sapma = _aci_fark(_yon(n.p[0] - ox, n.p[1] - oy), yon)
            if MIN_M <= d <= MAX_M and sapma <= ESLE_ACI and sapma < en_iyi_puan:
                en_iyi, en_iyi_puan = n, sapma
        else:
            son = n.isinlar[-1]
            if son[4] == sira:                       # aynı karenin komşu görüşü: yön çok yakınsa aynı
                if _aci_fark(son[2], yon) <= 2.0 and _aci_fark(son[2], yon) < en_iyi_puan:
                    en_iyi, en_iyi_puan = n, _aci_fark(son[2], yon)
                continue
            k = _iki_isin_kesisim(son[:3], (ox, oy, yon))
            if k is not None:
                # tek ışınlı nesnede yer tahmini varsa kesişim ona yakın olmalı
                if son[3] and abs(math.hypot(k[0] - son[0], k[1] - son[1]) - son[3]) > max(4.0, 0.5 * son[3]):
                    continue
                puan = 10 + _aci_fark(son[2], yon) * 0.01          # yeni eşleşme, mevcut konumdan zayıf
                if puan < en_iyi_puan:
                    en_iyi, en_iyi_puan = n, puan
    if en_iyi is None:
        en_iyi = Nesne(len(nesneler) + 1, sinif)
        nesneler.append(en_iyi)
    en_iyi.isinlar.append(isin[:-1])
    en_iyi.konum_hesapla()


BIRLESTIR_M = {"kova": 2.5, "tabela": 1.5}


def _birlikte_goruldu(a, b):
    """Aynı görüş karesinde (foto + açı) İKİ AYRI kutu olarak görüldülerse gerçekten iki nesnedir."""
    for *_, (fa, oa, ba) in a.isinlar:
        for *_, (fb, ob, bb) in b.isinlar:
            if fa == fb and oa == ob and _iou(ba, bb) < 0.3:
                return True
    return False


def birlestir(nesneler):
    """Takibin aynı fiziksel nesneye açtığı ikinci izleri birleştir (2026-11-03: Eflak'ta aynı
    konteyner 0,7 m arayla iki kez sayıldı). Yan yana duran gerçek ayrı kovalar, aynı karede
    ayrı kutularla göründükleri için birleştirilmez."""
    degisti = True
    while degisti:
        degisti = False
        for i, a in enumerate(nesneler):
            for b in nesneler[i + 1:]:
                if a.sinif == b.sinif and math.hypot(a.p[0] - b.p[0], a.p[1] - b.p[1]) <= BIRLESTIR_M[a.sinif] \
                        and not _birlikte_goruldu(a, b):
                    a.isinlar = sorted(a.isinlar + b.isinlar, key=lambda r: r[4])
                    a.konum_hesapla()
                    nesneler.remove(b)
                    degisti = True
                    break
            if degisti:
                break
    return nesneler


# ─── 3b) TABELA BOYUTU ───────────────────────────────────────────────────
BOYUT_MIN_M, BOYUT_MAX_M = 3.0, 25.0

# Tam kutu (kullanıcı 2026-11-06: belediye tabelanın TAMAMININ alanından ücret alır). Tespit kutusu çoğu
# zaman yalnız yazıyı / logoyu / bir parçayı sarıyor -> alan eksik çıkıyordu. Ölçümden önce her gözlemde
# kutunun çevresi geniş kırpılır, SAM 3'e "tabela panosu" sorulur, özgün kutuyu kapsayan en büyük pano
# seçilir (tabela_tam_test.py denemesi). Bulunamazsa o gözlem ölçülmez.
TAM_ISTEM = ["shop sign", "storefront signboard", "fascia sign board", "illuminated sign box", "advertising banner"]
TAM_ESIK = 0.3
TAM_PAY = 1.5                    # kırpma: kutunun her yanına kutu boyutunun bu katı
TAM_KAPSAMA = 0.6                # pano, özgün kutunun en az bu kadarını içermeli
TAM_MAX_KAT = 12.0               # pano özgün kutudan en çok bu kadar büyük olabilir (cephenin tamamı değil)


def _kesisim(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def _alan(b):
    return (b[2] - b[0]) * (b[3] - b[1])


def tam_kutu(p, gor, b):
    """Düz karedeki tabela kutusunu tabelanın tamamına genişlet (ya da fazlaysa daralt). -> kutu | None"""
    w, h = b[2] - b[0], b[3] - b[1]
    px, py = max(TAM_PAY * w, 80), max(TAM_PAY * h, 80)
    k = (max(0, b[0] - px), max(0, b[1] - py), min(GW, b[2] + px), min(GH, b[3] + py))
    kirp = gor.crop(k)
    p.set_image(np.asarray(kirp)[:, :, ::-1].copy())
    r = p(text=TAM_ISTEM)[0]
    if r.boxes is None:
        return None
    adaylar = [[v[0] + k[0], v[1] + k[1], v[2] + k[0], v[3] + k[1]]
               for v, s in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist()) if s >= TAM_ESIK]
    buyut = [c for c in adaylar if _kesisim(c, b) >= TAM_KAPSAMA * _alan(b) and _alan(c) <= TAM_MAX_KAT * _alan(b)]
    if buyut:
        return max(buyut, key=_alan)
    # özgün kutu tabeladan büyükse (çevresini de almış): kutunun içinde kalan en büyük pano
    daralt = [c for c in adaylar if _kesisim(c, b) >= 0.8 * _alan(c) and _alan(c) >= 0.4 * _alan(b)]
    return max(daralt, key=_alan) if daralt else None


def tabela_tamamla(n, kareler, p, gorus_onbellek):
    """Nesnenin her gözleminde kutuyu tam tabelaya çevir; bakış yönlerini yeni kutu ortasından yeniden
    hesapla ve konumu güncelle. Tam pano bulunamayan gözlem 'tam değil' işaretlenir (ölçülmez)."""
    f = (GW / 2) / math.tan(math.radians(FOV) / 2)
    yeni = []
    for ox, oy, yon, yd_, sira, puan, alan, (fid, of, b) in n.isinlar:
        anahtar = (fid, of)
        if anahtar not in gorus_onbellek:
            k = next(x for x in kareler if x["id"] == fid)
            pano = Image.open(os.path.join(ONBELLEK, f"{fid}.jpg"))
            gorus_onbellek[anahtar] = bakis(pano, k["pusula"], (k["pusula"] + of) % 360, pitch=0, fov=FOV,
                                            genislik=GW, yukseklik=GH)
        t = tam_kutu(p, gorus_onbellek[anahtar], b)
        if t is not None:
            bakis_yonu = (yon - math.degrees(math.atan2((b[0] + b[2]) / 2 - GW / 2, f))) % 360
            yon = (bakis_yonu + math.degrees(math.atan2((t[0] + t[2]) / 2 - GW / 2, f))) % 360
            yeni.append((ox, oy, yon, yd_, sira, puan, _alan(t), (fid, of, [round(v) for v in t]), True, b))
        else:
            yeni.append((ox, oy, yon, yd_, sira, puan, alan, (fid, of, b), False, b))
    n.tam = [x[8] for x in yeni]
    n.ozgun_kutu = {(x[7][0], x[7][1]): x[9] for x in yeni}
    n.isinlar = [x[:8] for x in yeni]
    n.konum_hesapla()


def tabela_boyutu(n):
    """Nesnenin (üçgenlenmiş) konumu belliyken her gözlemde: düz karedeki kutunun yatay/dikey
    açı genişliği × kameraya uzaklık. Ortanca alınır; ölçüm sayısı ve yayılım güveni verir."""
    if n.p is None:
        return {}
    f = (GW / 2) / math.tan(math.radians(FOV) / 2)
    olcum = []
    tam = getattr(n, "tam", [True] * len(n.isinlar))
    for i, (ox, oy, _yon, _yd, _s, _p, _a, (_fid, _of, b)) in enumerate(n.isinlar):
        if not tam[i]:                                   # tabelanın tamamı bulunamadı: eksik alan verir
            continue
        d = math.hypot(n.p[0] - ox, n.p[1] - oy)
        if not BOYUT_MIN_M <= d <= BOYUT_MAX_M or b[0] <= 2 or b[2] >= GW - 2:   # kenarda kesik kutu ölçülmez
            continue
        sol, sag = math.atan2(b[0] - GW / 2, f), math.atan2(b[2] - GW / 2, f)
        cx = (b[0] + b[2]) / 2 - GW / 2
        ust = math.atan2(GH / 2 - b[1], math.hypot(cx, f))
        alt = math.atan2(GH / 2 - b[3], math.hypot(cx, f))
        olcum.append((2 * d * math.tan((sag - sol) / 2), 2 * d * math.tan((ust - alt) / 2)))
    if not olcum:
        return {"boyut_durum": "olculemedi" if any(tam) else "tam_kutu_yok"}
    gen = float(np.median([o[0] for o in olcum]))
    yuk = float(np.median([o[1] for o in olcum]))
    yayilim = (max(o[0] for o in olcum) - min(o[0] for o in olcum)) / gen if gen else 9
    guven = "iyi" if len(olcum) >= 3 and yayilim < 0.4 else ("orta" if len(olcum) >= 2 and yayilim < 0.8 else "dusuk")
    return {"en_m": round(gen, 2), "boy_m": round(yuk, 2), "alan_m2": round(gen * yuk, 2),
            "olcum_sayisi": len(olcum), "olcum_guven": guven, "tam_kutu_gozlem": f"{sum(tam)}/{len(tam)}"}


# ─── 4) KONTROL: envanterle karşılaştırma ────────────────────────────────
def envanter_kiyas(nesneler, kareler, yerel):
    db = sqlite3.connect(DB_YOL)
    tur = {"cop_kovasi": "kova", "magaza_tabelasi": "tabela", "reklam_tabelasi": "tabela"}
    xs = [yerel.xy(k["lon"], k["lat"]) for k in kareler]
    lon0, lat0 = min(k["lon"] for k in kareler) - 0.0005, min(k["lat"] for k in kareler) - 0.0005
    lon1, lat1 = max(k["lon"] for k in kareler) + 0.0005, max(k["lat"] for k in kareler) + 0.0005
    env = []
    for i, t, lon, lat in db.execute(
            "SELECT id, tur, lon, lat FROM nesneler WHERE tur IN ('cop_kovasi','magaza_tabelasi','reklam_tabelasi') "
            "AND lon BETWEEN ? AND ? AND lat BETWEEN ? AND ?", (lon0, lon1, lat0, lat1)):
        x, y = yerel.xy(lon, lat)
        if min(math.hypot(x - a, y - b) for a, b in xs) <= KORIDOR_M:
            env.append({"id": i, "sinif": tur[t], "x": x, "y": y})
    db.close()
    sonuc = {}
    for sinif in ("kova", "tabela"):
        bizim = [n for n in nesneler if n.sinif == sinif and n.p is not None]
        onlar = [e for e in env if e["sinif"] == sinif]
        ciftler = sorted((math.hypot(n.p[0] - e["x"], n.p[1] - e["y"]), n.no, e["id"])
                         for n in bizim for e in onlar)
        kullanildi_n, kullanildi_e, hata = set(), set(), []
        for d, nn, ee in ciftler:
            if d > ENVANTER_ESLE_M[sinif]:
                break
            if nn in kullanildi_n or ee in kullanildi_e:
                continue
            kullanildi_n.add(nn), kullanildi_e.add(ee), hata.append(d)
        sonuc[sinif] = {"hat_buldu": len(bizim), "envanterde": len(onlar), "eslesen": len(hata),
                        "yeni_aday": len(bizim) - len(hata), "kacirilan": len(onlar) - len(hata),
                        "konum_hatasi_ortanca_m": round(float(np.median(hata)), 1) if hata else None}
        es = {nn: ee for d, nn, ee in ciftler if d <= ENVANTER_ESLE_M[sinif]}
        for n in bizim:
            n.envanter = "eslesti" if n.no in kullanildi_n else "yeni_aday"
            n.envanter_id = es.get(n.no) if n.no in kullanildi_n else None
    return sonuc


# ─── ana akış ───────────────────────────────────────────────────────────
def calistir(kareler, ad):
    klasor = canli_yollari.calisma(ad)          # _canli/<ad> ya da arşivdeki eski çalışma (_arsiv/canli_eski/<ad>)
    os.makedirs(os.path.join(klasor, "kirp"), exist_ok=True)
    yerel = Yerel(kareler[0]["lon"], kareler[0]["lat"])
    tespit = Sam3Tespit()
    nesneler, t0, n_tespit = [], time.time(), 0
    for sira, k in enumerate(kareler):
        pano = Image.open(k["yol"])
        ox, oy = yerel.xy(k["lon"], k["lat"])
        f = (GW / 2) / math.tan(math.radians(FOV) / 2)
        for ofset in GORUSLER:
            bakis_yonu = (k["pusula"] + ofset) % 360
            gor = bakis(pano, k["pusula"], bakis_yonu, pitch=0, fov=FOV, genislik=GW, yukseklik=GH)
            for sinif, puan, b in tespit(gor):
                n_tespit += 1
                px = (b[0] + b[2]) / 2 - GW / 2
                yon = (bakis_yonu + math.degrees(math.atan2(px, f))) % 360
                yer_d = None
                if sinif == "kova":                          # kutunun alt kenarı yere değer
                    alt = b[3] - GH / 2
                    dusus = math.degrees(math.atan2(alt, math.hypot(px, f)))
                    if dusus > 2:
                        yer_d = KAMERA_Y_M / math.tan(math.radians(dusus))
                        if not MIN_M <= yer_d <= MAX_M:
                            yer_d = None
                alan = (b[2] - b[0]) * (b[3] - b[1])
                kirp = (k["id"], ofset, [round(v) for v in b])
                takip((ox, oy, yon, yer_d, sira, puan, alan, kirp, sinif), nesneler, sira)
        if (sira + 1) % 10 == 0:
            print(f"  {sira + 1}/{len(kareler)} kare · {n_tespit} tespit · {len(nesneler)} nesne "
                  f"({(time.time() - t0) / (sira + 1):.1f} sn/kare)")

    # tek gözlemli ve düşük puanlı nesneler gürültü sayılır
    son = [n for n in nesneler if n.p is not None and (len(n.isinlar) >= 2 or max(i[5] for i in n.isinlar) >= 0.7)]
    son = birlestir(son)
    gorus_onbellek = {}
    for n in son:
        if n.sinif == "tabela":
            tabela_tamamla(n, kareler, tespit.p, gorus_onbellek)
    kiyas = envanter_kiyas(son, kareler, yerel)

    ozellikler = []
    for n in son:
        boyut = tabela_boyutu(n) if n.sinif == "tabela" else {}
        tam = getattr(n, "tam", [True] * len(n.isinlar))
        en_buyuk = max(zip(n.isinlar, tam), key=lambda x: (x[1], x[0][6]))[0]    # tabelada: tam kutulu gözlem
        foto_id, ofset, b = en_buyuk[7]
        pano = Image.open(os.path.join(ONBELLEK, f"{foto_id}.jpg"))
        k = next(x for x in kareler if x["id"] == foto_id)
        gor = bakis(pano, k["pusula"], (k["pusula"] + ofset) % 360, pitch=0, fov=FOV, genislik=GW, yukseklik=GH)
        if n.sinif == "tabela":          # kanıt karesinde ölçülen kutu (yeşil) ve ilk tespit kutusu (pembe)
            d = ImageDraw.Draw(gor)
            d.rectangle(n.ozgun_kutu[(foto_id, ofset)], outline=(255, 0, 200), width=2)
            d.rectangle(b, outline=(0, 230, 0), width=3)
        pay = 0.3 * max(b[2] - b[0], b[3] - b[1]) + 10
        gor.crop((max(0, b[0] - pay), max(0, b[1] - pay), min(GW, b[2] + pay), min(GH, b[3] + pay))) \
            .save(os.path.join(klasor, "kirp", f"{n.sinif}_{n.no}.jpg"), quality=88)
        lon, lat = yerel.lonlat(*n.p)
        ozellikler.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(lon, 7), round(lat, 7)]},
                           "properties": {"no": n.no, "sinif": n.sinif, "gozlem": len(n.isinlar),
                                          "en_yuksek_puan": round(max(i[5] for i in n.isinlar), 2),
                                          "envanter": getattr(n, "envanter", None),
                                          "envanter_id": getattr(n, "envanter_id", None), **boyut,
                                          "kirp": f"kirp/{n.sinif}_{n.no}.jpg", "foto_id": foto_id,
                                          # tabela: her gözlemin karesi + ölçülen kutu (colmap_tabela.py kullanır)
                                          **({"gozlemler": [[i[7][0], i[7][1], i[7][2], t]
                                                            for i, t in zip(n.isinlar, tam)]}
                                             if n.sinif == "tabela" else {})}})
    with open(os.path.join(klasor, "nesneler.geojson"), "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": ozellikler}, f, ensure_ascii=False)
    ozet = {"kare": len(kareler), "goruntu": len(kareler) * len(GORUSLER), "tespit": n_tespit,
            "ham_nesne": len(nesneler), "son_nesne": dict(Counter(n.sinif for n in son)),
            "sure_sn_kare": round((time.time() - t0) / len(kareler), 2), "envanter_kiyas": kiyas}
    with open(os.path.join(klasor, "ozet.json"), "w", encoding="utf-8") as f:
        json.dump(ozet, f, ensure_ascii=False, indent=1)
    print(json.dumps(ozet, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    a = dict(x.split("=", 1) for x in sys.argv[1:] if x.startswith("--") and "=" in x)
    bbox = [float(v) for v in a["--bbox"].split(",")] if "--bbox" in a else None
    kareler = mapillary_dizi(a["--dizi"], bbox)
    print(f"{len(kareler)} kare (360°)")
    calistir(kareler, a.get("--ad", a["--dizi"][:8]))
