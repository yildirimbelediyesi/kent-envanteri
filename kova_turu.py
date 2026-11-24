# -*- coding: utf-8 -*-
#
# Çöp kovası TÜRÜ — Mapillary fotoğrafı (yedek: CycloMedia) + Yıldırım AI
# -----------------------------------------------------------------------
# Mapillary kovanın NEREDE olduğunu biliyor, türünü (kağıt, cam, giyim…)
# bilmiyor. Bu betik her kova için:
#   1) Kovanın göründüğü Mapillary fotoğraflarından en yakın birkaçına bakar,
#      Mapillary'nin kendi "trash-can" tespit sınırlarından (detections) KOVAYA
#      AİT olanı yönle eşleştirir ve kovanın en büyük göründüğü kareyi seçer.
#      360° fotoğrafta yatay konum: x = ((yön - computed_compass_angle)/360 + 0.5) mod 1
#      (ölçüldü: tespitlerle ~2° içinde tutuyor).
#   2) O kareden kovayı kırpar ve Yıldırım AI'ya kategori / tip / renk / yazı sorar.
#   3) --cm verilirse: Mapillary'de kullanılabilir kare yoksa CycloMedia
#      panoramasına düşer (cm_bakis; 2024 görüntüsü, kova o tarihte olmayabilir).
#      İlk tam çalıştırmada yedeğe yalnız kovaların ~%4'ünde gerek oldu.
#
# Girdi : mapillary_envanter.sqlite (önce mapillary_envanter.py çalışmalı)
# Çıktı : _mly_onbellek/kova_turu.json  (mapillary_envanter.py bunu okur)
#         _kova_kareler/<id>.jpg         (her kovanın kanıt karesi)
# Yedek önbellek: _mly_onbellek/kova_turu_cm.json (önceki CycloMedia sonuçları;
#         aynı kova için CycloMedia'ya yeniden gidilmez)
#
# Kullanım:  python kova_turu.py              (önbellekte olmayanların hepsi)
#            python kova_turu.py --limit=20   (deneme)
#            python kova_turu.py --cm         (CycloMedia yedeği açık)

import base64
import io
import json
import math
import os
import sqlite3
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

import mapbox_vector_tile as mvt
import requests
from dotenv import load_dotenv
from PIL import Image

_KOKIN = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(_KOKIN, ".env"))

import app                                    # noqa: E402  (.env yüklendikten sonra)
import sokak                                  # noqa: E402
from cm_bakis import bakis                    # noqa: E402

MLY_TOKEN = os.getenv("MAPILLARY_TOKEN", "")
GRAPH = "https://graph.mapillary.com"
DB_YOL = os.path.join(_KOKIN, "mapillary_envanter.sqlite")
SONUC_YOL = os.path.join(_KOKIN, "_mly_onbellek", "kova_turu.json")
CM_ONBELLEK_YOL = os.path.join(_KOKIN, "_mly_onbellek", "kova_turu_cm.json")
KARE_KLASOR = os.path.join(_KOKIN, "_kova_kareler")

MLY_ADAY_FOTO = 5         # kovaya en yakın kaç fotoğrafa bakılır
MLY_YON_TOLERANS = 8.0    # tespit ile beklenen yön arasındaki en büyük fark (derece)
MLY_MIN_KUTU_PX = 30      # bundan küçük görünen kova sınıflandırılmaz
MLY_YETERLI_KUTU_PX = 250 # bu boyda bir kare bulununca aramayı bırak
KIRPINTI_MIN_PX = 512

PANO_ESIK_M = 20          # CycloMedia: kovaya en fazla bu uzaklıktaki panoramalar
IDEAL_M = 6               # CycloMedia: kovayı en iyi gösteren uzaklık
KAMERA_YUKSEKLIK_M = 2.2
ESZAMANLI = 4

PROMPT = (
    "Bu kare bir sokak fotoğrafından, otomatik bir modelin 'çöp kovası' dediği nesneye "
    "doğru bakıyor. O model sık yanılır. Karenin ORTASINDAKİ nesneye bak.\n"
    "Önce karar ver -> \"sonuc\":\n"
    "  'cop_kovasi'  : gerçekten çöp kovası / atık konteyneri / geri dönüşüm kumbarası. "
    "Direğe ya da duvara asılı turuncu/kırmızı/yeşil plastik sokak kovası da çöp kovasıdır "
    "(Türkiye'de posta kutusu sarı PTT kutusudur)\n"
    "  'baska_nesne' : çöp kovası DEĞİL. Örnek: dondurma dolabı (Algida, Golf…), "
    "içecek/buz dolabı, kasa, saksı, elektrik/telekom kutusu, posta kutusu, tabure, "
    "inşaat malzemesi\n"
    "  'goremiyorum' : karede nesne seçilemiyor (bulanık, kapalı, boş)\n"
    "Sadece JSON dön: {\"sonuc\": \"cop_kovasi|baska_nesne|goremiyorum\", "
    "\"nesne\": \"ortadaki nesne kısaca ne\", "
    "\"category\": \"genel_atik|kaagit_plastik|metal|cam|giyim|belirsiz\", "
    "\"tip\": \"kova|konteyner|yeralti|kumbara|belirsiz\", \"renk\": \"...\", "
    "\"yazi\": \"okunan yazı ya da boş\"}\n"
    "category yalnız sonuc='cop_kovasi' ise anlamlı. Karar: üzerinde KAĞIT/PLASTİK/AMBALAJ "
    "yazısı, mavi/sarı renk ya da geri dönüşüm sembolü -> kaagit_plastik; yeşil çan biçimli "
    "ya da CAM yazılı -> cam; METAL yazılı -> metal; GİYİM/TEKSTİL/KIYAFET kumbarası -> "
    "giyim; ayrı toplama işareti olmayan belediye çöp kovası/konteyneri -> genel_atik."
)

# model "sonuc" yerine eski "gorunuyor" alanını dönerse de okunur
_SONUC_DURUM = {"cop_kovasi": "tamam", "baska_nesne": "cop_degil", "goremiyorum": "gorunmuyor"}

_kilit = threading.Lock()


def _sor(img_yol):
    with open(img_yol, "rb") as f:
        veri = app._veri_url_uret(base64.b64encode(f.read()).decode())
    for deneme in range(3):
        try:
            return app._guvenli_json_ayristir(app._yildirim_ai_goruntu(PROMPT, veri))
        except Exception as e:                # HTTPException / ağ / bozuk JSON
            hata = e
            time.sleep(3 * (deneme + 1))
    raise RuntimeError(f"LLM: {getattr(hata, 'detail', hata)}")


def _sonuc(c, **ek):
    _, kategori = sokak._kategori_oku(c)
    durum = _SONUC_DURUM.get(str(c.get("sonuc", "")).strip().lower())
    if durum is None:
        durum = "tamam" if c.get("gorunuyor") else "gorunmuyor"
    return {
        "durum": durum,
        "kategori": sokak._kategori_norm(kategori) if durum == "tamam" else None,
        "nesne": c.get("nesne"),
        "tip": c.get("tip"), "renk": c.get("renk"), "yazi": c.get("yazi"), **ek,
    }


# ─── 1) Mapillary ──────────────────────────────────────────────────────────
def _graph(yol, **params):
    for deneme in range(3):
        r = requests.get(f"{GRAPH}/{yol}", params=params,
                         headers={"Authorization": f"OAuth {MLY_TOKEN}"}, timeout=60)
        if r.ok:
            return r.json()
        if r.status_code in (400, 404):
            return None
        time.sleep(3 * (deneme + 1))
    r.raise_for_status()


def _kutu(geometri_b64):
    """Tespit geometrisi (base64 MVT) -> görüntü oranında (x0, y0, x1, y1).
    MVT y ekseni yukarı; görüntüde aşağı olduğu için çevrilir."""
    lay = next(iter(mvt.decode(base64.b64decode(geometri_b64)).values()))
    e = lay["extent"]
    g = lay["features"][0]["geometry"]
    halkalar = g["coordinates"] if g["type"] == "Polygon" else [h for p in g["coordinates"] for h in p]
    xs = [p[0] / e for h in halkalar for p in h]
    ys = [1 - p[1] / e for h in halkalar for p in h]
    return min(xs), min(ys), max(xs), max(ys)


def _aci_fark(a, b):
    return abs((a - b + 180) % 360 - 180)


def _mly_aday(foto_id, lon, lat):
    """Bu fotoğrafta kovaya ait tespit: (kutu_px, kutu, foto bilgisi) ya da None."""
    f = _graph(foto_id, fields="is_pano,width,height,captured_at,computed_compass_angle,"
                              "compass_angle,computed_geometry,geometry,thumb_original_url")
    det = _graph(f"{foto_id}/detections", fields="value,geometry")
    if not f or not det:
        return None
    kutular = [_kutu(d["geometry"]) for d in det.get("data", [])
               if d.get("value") == "object--trash-can"]
    if not kutular:
        return None
    g = (f.get("computed_geometry") or f["geometry"])["coordinates"]
    yon = sokak.yon_derece(g[0], g[1], lon, lat)
    pusula = f.get("computed_compass_angle", f.get("compass_angle"))
    if f.get("is_pano") and pusula is not None:
        uygun = [k for k in kutular
                 if _aci_fark(((k[0] + k[2]) / 2 - 0.5) * 360 + pusula, yon) <= MLY_YON_TOLERANS]
    else:
        # düz fotoğrafta görüş açısı bilinmiyor: kamera kovaya dönükse ve tek kova varsa kabul
        uygun = kutular if (len(kutular) == 1 and pusula is not None
                            and _aci_fark(pusula, yon) <= 45) else []
    if not uygun:
        return None
    k = max(uygun, key=lambda k: k[3] - k[1])
    f["mesafe"] = sokak.mesafe_m(g[0], g[1], lon, lat)
    return (k[3] - k[1]) * f["height"], k, f


def mly_dene(nid, lon, lat):
    ozellik = _graph(nid, fields="images")
    fotolar = (ozellik or {}).get("images", {}).get("data", [])
    fotolar.sort(key=lambda p: sokak.mesafe_m(*p["geometry"]["coordinates"], lon, lat))
    en_iyi = None
    for p in fotolar[:MLY_ADAY_FOTO]:
        a = _mly_aday(p["id"], lon, lat)
        if a and (en_iyi is None or a[0] > en_iyi[0]):
            en_iyi = (a[0], a[1], a[2], p["id"])
        if en_iyi and en_iyi[0] >= MLY_YETERLI_KUTU_PX:
            break
    if not en_iyi or en_iyi[0] < MLY_MIN_KUTU_PX:
        return None

    kutu_px, (x0, y0, x1, y1), f, foto_id = en_iyi
    r = requests.get(f["thumb_original_url"], timeout=120)
    r.raise_for_status()
    img = Image.open(io.BytesIO(r.content)).convert("RGB")
    W, H = img.size
    pay = 0.6 * max((x1 - x0) * W, (y1 - y0) * H) + 20
    kirp = img.crop((max(0, x0 * W - pay), max(0, y0 * H - pay),
                     min(W, x1 * W + pay), min(H, y1 * H + pay)))
    if max(kirp.size) < KIRPINTI_MIN_PX:
        o = KIRPINTI_MIN_PX / max(kirp.size)
        kirp = kirp.resize((round(kirp.width * o), round(kirp.height * o)), Image.LANCZOS)
    yol = os.path.join(KARE_KLASOR, f"{nid}.jpg")
    kirp.save(yol, quality=90)
    tarih = time.strftime("%Y-%m-%d", time.gmtime(f["captured_at"] / 1000)) if f.get("captured_at") else None
    return _sonuc(_sor(yol), kaynak="mapillary", foto_id=foto_id, foto_tarih=tarih,
                  foto_mesafe_m=round(f["mesafe"], 1), kutu_px=round(kutu_px),
                  kare=os.path.relpath(yol, _KOKIN))


# ─── 2) Yedek: CycloMedia ──────────────────────────────────────────────────
def _panolar(lon, lat):
    d = PANO_ESIK_M / 80000          # ~derece cinsinden yarıçap (kutu biraz geniş)
    kayitlar = sokak.atlas_kayitlari((lon - d, lat - d, lon + d, lat + d), 60)
    for r in kayitlar:
        r["mesafe"] = sokak.mesafe_m(r["lon"], r["lat"], lon, lat)
    adaylar = [r for r in kayitlar if r["mesafe"] <= PANO_ESIK_M]
    return sorted(adaylar, key=lambda r: abs(r["mesafe"] - IDEAL_M))


def cm_dene(nid, lon, lat):
    adaylar = _panolar(lon, lat)
    if not adaylar:
        return {"durum": "foto_yok", "kaynak": None}
    son = None
    for pano in adaylar[:2]:
        yon = sokak.yon_derece(pano["lon"], pano["lat"], lon, lat)
        m = max(pano["mesafe"], 0.5)
        pitch = max(-40.0, min(-6.0, -math.degrees(math.atan(KAMERA_YUKSEKLIK_M / m))))
        yol = os.path.join(KARE_KLASOR, f"{nid}.jpg")
        bakis(pano["image_id"], pano["yon"], yon, pitch=pitch,
              fov=90 if m < 3 else 70).save(yol, quality=85)
        son = _sonuc(_sor(yol), kaynak="cyclomedia", foto_id=pano["image_id"],
                     foto_tarih=pano["tarih"], foto_mesafe_m=round(pano["mesafe"], 1),
                     kare=os.path.relpath(yol, _KOKIN))
        if son["durum"] == "tamam":
            break
    return son


def kova_isle(nid, lon, lat, cm_onbellek, cm_acik):
    r = mly_dene(nid, lon, lat)
    if r and r["durum"] in ("tamam", "cop_degil"):
        return r                              # 2026 karesi kesin konuştu; 2024'e bakmaya gerek yok
    if not cm_acik:
        return r or {"durum": "foto_yok", "kaynak": None}
    cm = cm_onbellek.get(nid)
    if cm:                                    # eski CycloMedia sonucu (biçimi güncelle)
        cm = {**cm, "kaynak": "cyclomedia", "foto_id": cm.get("pano"),
              "foto_tarih": cm.get("pano_tarih"), "foto_mesafe_m": cm.get("pano_mesafe_m")}
        if cm["durum"] == "panorama_yok":
            cm["durum"] = "foto_yok"
    else:
        cm = cm_dene(nid, lon, lat)
    if cm["durum"] == "tamam" or r is None:
        return cm
    return r                                  # ikisi de görmediyse Mapillary karesi kalsın


def main():
    limit = next((int(a.split("=", 1)[1]) for a in sys.argv if a.startswith("--limit=")), None)
    cm_acik = "--cm" in sys.argv
    os.makedirs(KARE_KLASOR, exist_ok=True)
    sonuc, cm_onbellek = {}, {}
    for yol, hedef in ((SONUC_YOL, sonuc), (CM_ONBELLEK_YOL, cm_onbellek)):
        if os.path.isfile(yol):
            with open(yol, encoding="utf-8") as f:
                hedef.update(json.load(f))

    db = sqlite3.connect(DB_YOL)
    kovalar = db.execute("SELECT id, lon, lat FROM nesneler WHERE tur='cop_kovasi'").fetchall()
    db.close()                                # açık kalırsa envanter dosyayı yeniden yazamaz
    eksik = [k for k in kovalar if k[0] not in sonuc][:limit]
    print(f"{len(kovalar)} kova, {len(eksik)} tanesi işlenecek", flush=True)

    def kaydet():
        with open(SONUC_YOL, "w", encoding="utf-8") as f:
            json.dump(sonuc, f, ensure_ascii=False, indent=0)

    bitti = 0
    with ThreadPoolExecutor(ESZAMANLI) as hav:
        isler = {hav.submit(kova_isle, *k, cm_onbellek, cm_acik): k[0] for k in eksik}
        for fut in as_completed(isler):
            nid = isler[fut]
            try:
                r = fut.result()
            except Exception as e:
                print(f"  {nid}: hata {e}", flush=True)   # önbelleğe yazılmaz, sonra tekrar denenir
                continue
            with _kilit:
                sonuc[nid] = r
                bitti += 1
                if bitti % 10 == 0:
                    kaydet()
                    print(f"  {bitti}/{len(eksik)}", flush=True)
    kaydet()

    print("\ndurum:", dict(Counter((v["durum"], v.get("kaynak")) for v in sonuc.values())))
    print("kategori:", dict(Counter(v.get("kategori") for v in sonuc.values() if v["durum"] == "tamam")))


if __name__ == "__main__":
    main()
