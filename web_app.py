# -*- coding: utf-8 -*-
#
# Yıldırım Kent Envanteri — WEB UYGULAMASI
# ----------------------------------------
# Doğrulanmış envanter (dükkân + kova) PostGIS'ten (tek doğru kaynak) okunur; veritabanı
# kapalıysa envanter, son kayıtlı kopyadan (<çalışma>/nesneler_zengin.geojson ya da türev web yedeği
# _web_onbellek/yedek/<çalışma>/nesneler_zengin.geojson; hangisi yeniyse) "ESKİ VERİ" işaretiyle sunulur.
# Web uygulaması canlı _canli/ klasörüne YAZMAZ (2026-12-01, A1-1).
# Belediye adres verisi içerdiği için yalnız bu bilgisayarda (127.0.0.1) açılır.
#
# Çalıştırma:   python web_app.py         -> http://127.0.0.1:8000
#
# Uçlar (2026-11-30 yenileme; ayrıntı README "Web uygulaması"):
#   GET /                              arayüz (web/index.html; app.js / app.css sürüm anahtarlı)
#   GET /api/ozet?ad=                  kapsama (taranan güzergâh, kapsama.py) + mahalle tablosu + kaynak tarihleri
#   GET /api/canli                     çalışma listesi
#   GET /api/noktalar/{ad}[?bbox=]     HARİTA: yalnız id/konum/sınıf/tür/mahalle/güven/ad (sıkı dizi) + meta (kaynak/tarih)
#   GET /api/kayit/{ad}/{id}           popup ayrıntısı (tıklanınca)
#   GET /api/canli/{ad}                tam GeoJSON (geriye uyum; arayüz kullanmaz) + meta
#   GET /api/mahalleler                mahalle sınırları (OSM önbelleği)
#   GET /api/isletmeler.xlsx           aynı liste Excel (.xlsx) olarak (CSV ile aynı süzgeç/sütunlar)
#   GET /api/isletmeler.csv          işletme listesi (CSV, arayüzdeki süzgeçle; UTF-8 BOM + ";" Excel-TR, ?ayirici=virgul eski biçim)
#   GET /api/isletmeler                KULLANIMDIŞI (arayüz 2026-11-30'dan beri /api/noktalar kullanır); geriye uyum
#   GET /canli_kare/{ad}/{dosya}[?w=]  kanıt karesi; w=240|400|800 -> WebP küçük resim (diskte önbellek)
# Kaldırılan (2026-11-30, arayüzde kullanılmıyordu; mapillary_envanter.sqlite'a bağlıydı):
#   /api/nesneler, /api/nesneler.csv, /kare/{klasor}/{dosya}
#
# Önbellek: PostGIS sonuçları "PG imzası" ile (tarama + duzeltme tablosu + satır yazım sayaçları) bellekte tutulur;
# veri değişince imza değişir, önbellek kendiliğinden yenilenir. Dosya kaynakları mtime anahtarlıdır.
# Güvenlik: yalnız 127.0.0.1/localhost Host başlığı (DNS rebinding), CSP + nosniff + Referrer-Policy, dosya
# uçlarında katı ad deseni + klasör içi doğrulama, tüm SQL parametreli/sabit, CSV formül enjeksiyonu kaçışı.
# 2026-12-01 (A3): başlıklar en dış ASGI katmanında (geçersiz Host 400 dahil); CSV kaçışı | % baştaki boşluk
# ve tam genişlik (＝ NFKC) kapsar. Sınamalar: tests/web_test.py (CSV, Host, CSP, SQL AST, yol geçişi, XSS).

import contextlib
import csv
import hashlib
import io
import json
import os
import queue
import re
import threading
import unicodedata
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.datastructures import MutableHeaders
from starlette.middleware.trustedhost import TrustedHostMiddleware

_KOKIN = os.path.dirname(os.path.abspath(__file__))
WEB_KLASOR = os.path.join(_KOKIN, "web")
CANLI_KLASOR = os.path.join(_KOKIN, "_canli")
ONBELLEK_KLASOR = os.path.join(_KOKIN, "_mly_onbellek")              # OSM sınırları / sokaklar (Yıldırım)
MAHALLE_YOL = os.path.join(ONBELLEK_KLASOR, "osm_mahalleler.json")
ONIZLEME_KLASOR = os.path.join(_KOKIN, "_web_onbellek", "onizleme")   # WebP küçük resimler (silinebilir)
# 2026-12-01 (A1-1): web'in PostGIS yedeği TÜREV klasöre yazılır, canlı _canli/<ad>/ klasörüne değil. Canlı dosyalara
# yazan tek yol karar_deposu / envanter_cikti (kapılı) hattıdır; web okuması canlı SHA256'yı değiştirmez.
# 2026-12-01 (K4): yol yedek_kok.py'den (YEDEK_KOK tanımsızsa _web_onbellek/yedek = eski davranış; tanımlıysa <kök>/web).
import yedek_kok  # noqa: E402
YEDEK_KLASOR = yedek_kok.web_yedek_klasoru()                          # <ad>/nesneler_zengin.geojson (+ .sha256)
ONIZLEME_GENISLIK = {240, 400, 800}
ILCE_AD = "Yıldırım"

AD_DESEN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
DOSYA_DESEN = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,200}\.jpg$")
STATIK = {"app.js": "text/javascript; charset=utf-8", "app.css": "text/css; charset=utf-8"}

# PostGIS (2026-11-23: envanter doğrudan tek kaynaktan; ara dosya yok)
PG_CALISMA = "yildirim_v2"          # bu çalışmanın verisi PostGIS'te
PG_BAGLANTI = dict(host=os.getenv("PGHOST", "127.0.0.1"), port=int(os.getenv("PGPORT", "5432")),
                   user=os.getenv("PGUSER", "envanter"), dbname=os.getenv("PGDATABASE", "yildirim"))
PG_KAPALI = "Veritabanı kapalı: proje klasöründe 'pg baslat' komutunu çalıştırın."

# 2026-11-30: harita kütüphaneleri web/vendor/'dan (aynı köken) -> script/style için dış alan yok.
# Dışarıya yalnız harita zemini: OpenFreeMap (stil/karo/sprite/glyph) ve yedek OSM karoları.
CSP = ("default-src 'self'; script-src 'self'; "
       "style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob: https://tiles.openfreemap.org https://tile.openstreetmap.org; "
       "connect-src 'self' https://tiles.openfreemap.org; worker-src blob:; child-src blob:; font-src 'self' data:; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
GUVENLIK_BASLIK = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "strict-origin-when-cross-origin",
                   "X-Frame-Options": "DENY", "Content-Security-Policy": CSP,
                   "Permissions-Policy": "geolocation=(), camera=(), microphone=()",
                   "Cross-Origin-Opener-Policy": "same-origin"}

app = FastAPI(title="Yıldırım Kent Envanteri", docs_url=None, redoc_url=None, openapi_url=None)


class _GuvenlikBaslik:
    """Güvenlik başlıkları EN DIŞ katmanda (2026-12-01, A3-2): geçersiz Host (TrustedHost 400), 404/500 dahil HER yanıta
    eklenir. Önceki @app.middleware("http") TrustedHost'un içinde kaldığı için 400 yanıtında başlık yoktu."""

    def __init__(self, uyg):
        self.uyg = uyg

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.uyg(scope, receive, send)

        async def gonder(mesaj):
            if mesaj["type"] == "http.response.start":
                mesaj.setdefault("headers", [])
                h = MutableHeaders(scope=mesaj)
                for k, v in GUVENLIK_BASLIK.items():
                    if k not in h:
                        h[k] = v
            await send(mesaj)
        await self.uyg(scope, receive, gonder)


IZINLI_HOST = ["127.0.0.1", "localhost"] + [h for h in os.getenv("WEB_IZINLI_HOST", "").split(",") if h]
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=IZINLI_HOST)
app.add_middleware(_GuvenlikBaslik)                  # son eklenen = en dış


# ─── yardımcılar ─────────────────────────────────────────────────────────────
def _norm(s):
    tablo = str.maketrans("çğıöşüÇĞİIÖŞÜâîû", "cgiosucgiiosuaiu")
    return " ".join((s or "").translate(tablo).lower().split())


def _mahalle_adi(ad):
    """'Baruthane Mahallesi' -> 'Baruthane' (OSM'de 'Mahellesi'/'Mehallesi' yazımları da var)."""
    ad = (ad or "").strip()
    for ek in (" Mahallesi", " Mahellesi", " Mehallesi", " Mah.", " Mah"):
        if ad.endswith(ek):
            return ad[: -len(ek)]
    return ad


def _iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).astimezone().isoformat(timespec="seconds") if ts else None


def _json(request, veri, etiket, durum=200, baslik=None):
    """ETag'li JSON: istemci aynı sürüme sahipse 304 (gövde yok). Cache-Control: no-cache = her seferinde doğrula."""
    etag = '"' + hashlib.sha1(str(etiket).encode()).hexdigest()[:20] + '"'
    b = {"ETag": etag, "Cache-Control": "no-cache", **(baslik or {})}
    if durum == 200 and request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=b)
    return JSONResponse(veri, status_code=durum, headers=b)


def _dosya(request, yol, tur, cc):
    """FileResponse + koşullu istek: If-None-Match tutarsa 304 (Starlette FileResponse bunu kendisi yapmıyor)."""
    st = os.stat(yol)
    etag = '"' + hashlib.md5(f"{st.st_mtime_ns}-{st.st_size}".encode()).hexdigest() + '"'
    b = {"Cache-Control": cc, "ETag": etag}
    if etag in [x.strip() for x in request.headers.get("if-none-match", "").split(",")]:
        return Response(status_code=304, headers=b)
    return FileResponse(yol, media_type=tur, headers=b, stat_result=st)


def _icinde(kok, yol):
    """yol gerçekten kok klasörünün içinde mi (sembolik bağ / sürücü göreli yol / '..' kaçışlarına karşı)?"""
    kok, yol = os.path.realpath(kok), os.path.realpath(yol)
    try:
        return os.path.commonpath([kok, yol]) == kok
    except ValueError:                                       # farklı sürücü
        return False


# ─── PostGIS ─────────────────────────────────────────────────────────────────
_HAVUZ = queue.LifoQueue()
HAVUZ_EN_COK = 4


@contextlib.contextmanager
def _baglan():
    """Küçük bağlantı havuzu (her istekte yeni bağlantı Windows'ta ≈ 30 ms). autocommit: boşta açık işlem kalmaz,
    imza sorgusu her seferinde güncel veriyi görür. Bozuk bağlantı havuza geri konmaz."""
    import psycopg
    con = None
    while con is None:
        try:
            c = _HAVUZ.get_nowait()
        except queue.Empty:
            break
        if not c.closed and not c.broken:
            con = c
    if con is None:
        try:
            # jit=off: küçük sorgularda JIT derleme süresi kazancı aşar; yalnız bu bağlantılara uygulanır
            con = psycopg.connect(**PG_BAGLANTI, connect_timeout=3, autocommit=True, options="-c jit=off",
                                  application_name="web_app")
        except psycopg.OperationalError:
            raise HTTPException(503, PG_KAPALI)
    try:
        yield con
    except psycopg.OperationalError:
        con.close()
        raise HTTPException(503, PG_KAPALI)
    except BaseException:
        con.close()
        raise
    else:
        if con.broken or con.closed or _HAVUZ.qsize() >= HAVUZ_EN_COK:
            con.close()
        else:
            _HAVUZ.put(con)


def _pg(sorgu, arg=None, con=None):
    import psycopg
    try:
        if con is None:
            with _baglan() as c:
                return _pg(sorgu, arg, c)
        cur = con.execute(sorgu, arg)
        kol = [d.name for d in cur.description]
        return [dict(zip(kol, r)) for r in cur]
    except psycopg.OperationalError:
        raise HTTPException(503, PG_KAPALI)


_IMZA_SQL = """SELECT
  (SELECT coalesce(max(id), 0) || '.' || count(*) FROM tarama) AS tarama,
  (SELECT coalesce(max(id), 0) || '.' || count(*) FROM duzeltme) AS duzeltme,
  (SELECT coalesce(sum(n_tup_ins + n_tup_upd + n_tup_del), 0) FROM pg_stat_user_tables
    WHERE relname IN ('dukkanlar', 'kovalar')) AS yazim"""


def _pg_imza(con):
    """Veri sürümü: hat her yüklemede 'tarama'ya satır ekler, elle düzeltmeler tetikleyiciyle 'duzeltme'ye yazılır
    (ikisi de işlemsel, anında görünür); yazım sayaçları diğer her şeyi yakalar (≈ saniyeler içinde)."""
    s = _pg(_IMZA_SQL, con=con)[0]
    return f"{s['tarama']}|{s['duzeltme']}|{s['yazim']}"


_ONBELLEK = {}
_KILIT = threading.Lock()


def _onbellekli(anahtar, imza, uret):
    with _KILIT:
        v = _ONBELLEK.get(anahtar)
        if v and v[0] == imza:
            return v[1]
    deger = uret()
    with _KILIT:
        _ONBELLEK[anahtar] = (imza, deger)
    return deger


def _pg_onbellekli(anahtar, uret):
    """(imza, değer): tek bağlantıda imza sorgulanır; değişmediyse ağır sorgu çalışmaz."""
    with _baglan() as con:
        imza = _pg_imza(con)
        return imza, _onbellekli(anahtar, imza, lambda: uret(con))


# ─── envanter (PostGIS ya da son kayıtlı kopya) ─────────────────────────────
def _pg_envanter(con):
    out = []
    for s in _pg("SELECT id, ad, tur, tur_ad, tur_kaynak, teyit, guven, guven_neden, mahalle, foto_sayisi, kirp, "
                 "kanit_kirp, kanit_durum, google_maps, mapillary, ST_X(geom) lon, ST_Y(geom) lat "
                 "FROM dukkanlar WHERE durum = 'aktif' ORDER BY id", con=con):
        out.append({"id": f"d{s['id']}", "sinif": "tabela", "lon": s["lon"], "lat": s["lat"], "ad": s["ad"],
                    "tur": s["tur"] or "belirsiz", "tur_ad": s["tur_ad"], "tur_kaynak": s["tur_kaynak"],
                    "teyit": s["teyit"], "guven": s["guven"], "guven_neden": s["guven_neden"],
                    "mahalle": _mahalle_adi(s["mahalle"]), "gozlem": s["foto_sayisi"], "kirp": s["kirp"],
                    "kanit_kirp": s["kanit_kirp"], "kanit_durum": s["kanit_durum"],
                    "google_url": s["google_maps"], "mapillary_url": s["mapillary"]})
    for s in _pg("SELECT id, bicim, teyit, guven, mahalle, gozlem, kirp, google_maps, mapillary, "
                 "ST_X(geom) lon, ST_Y(geom) lat FROM kovalar WHERE durum = 'aktif' ORDER BY id", con=con):
        out.append({"id": f"k{s['id']}", "sinif": "kova", "lon": s["lon"], "lat": s["lat"], "kova_bicim": s["bicim"],
                    "teyit": s["teyit"], "guven": s["guven"], "mahalle": _mahalle_adi(s["mahalle"]),
                    "gozlem": s["gozlem"], "kirp": s["kirp"], "google_url": s["google_maps"],
                    "mapillary_url": s["mapillary"]})
    tarama = _pg("SELECT max(baslangic) AS t FROM tarama WHERE kaynak = 'mapillary_envanter'", con=con)
    return out, (tarama[0]["t"].isoformat(timespec="seconds") if tarama and tarama[0]["t"] else None)


def _dosya_kayitlari(gj):
    """GeoJSON özelliklerinden (envanter_cikti.yaz / canli_hat / bu uygulamanın yedeği) ortak kayıt biçimi."""
    out = []
    for i, f in enumerate(gj.get("features", [])):
        p = f.get("properties") or {}
        if p.get("sinif") == "kova" and p.get("kova_mi") == "hayır":
            continue
        lon, lat = f["geometry"]["coordinates"][:2]
        mah = p.get("mahalle") or _mahalle_adi((p.get("tam_adres") or "").split(",")[0])
        r = {"id": f"f{i}", "sinif": "kova" if p.get("sinif") == "kova" else "tabela", "lon": lon, "lat": lat,
             "mahalle": _mahalle_adi(mah)}
        for k in ("ad", "tur", "tur_ad", "tur_kaynak", "kova_bicim", "teyit", "guven", "guven_neden", "gozlem", "kirp",
                  "kanit_kirp", "kanit_durum", "google_url", "mapillary_url", "alan_m2", "en_m", "boy_m",
                  "olcum_guven", "olcum_sayisi", "envanter"):
            if p.get(k) is not None:
                r[k] = p[k]
        out.append(r)
    return out


def _calisma_klasoru(ad):
    if not AD_DESEN.match(ad or ""):
        raise HTTPException(404)
    k = os.path.join(CANLI_KLASOR, ad)
    if not _icinde(CANLI_KLASOR, k) or not os.path.isdir(k):
        raise HTTPException(404)
    return k


def _calisma_dosyasi(ad):
    """Dosya kopyası. PostGIS çalışmasında (PG_CALISMA) yalnız nesneler_zengin.geojson (envanter_cikti / web yedeği)
    geçerlidir: ham nesneler.geojson SAM 3 tespitleridir (binlerce ham kayıt), envanter yerine gösterilmez.
    nesneler_zengin.geojson git'te izlenmez (2026-11-30, üretilen dosya); temiz klonda yoksa uç 503 + ipucu döner."""
    k = _calisma_klasoru(ad)
    if ad == PG_CALISMA:
        # canlı kopya (envanter_cikti) ile web yedeği (türev klasör, sha256 doğrulanmış) arasından daha yenisi
        adaylar = [y for y in (_web_yedek_yolu(ad), os.path.join(k, "nesneler_zengin.geojson"))
                   if os.path.isfile(y) and (y == os.path.join(k, "nesneler_zengin.geojson") or _yedek_saglam(y))]
        return max(adaylar, key=os.path.getmtime) if adaylar else None
    for ad_ in ("nesneler_zengin.geojson", "nesneler.geojson"):
        yol = os.path.join(k, ad_)
        if os.path.isfile(yol):
            return yol
    return None


def _web_yedek_yolu(ad):
    return os.path.join(YEDEK_KLASOR, ad, "nesneler_zengin.geojson")


def _sha256_dosya(yol):
    h = hashlib.sha256()
    with open(yol, "rb") as f:
        for p in iter(lambda: f.read(1 << 20), b""):
            h.update(p)
    return h.hexdigest()


def _yedek_saglam(yol):
    """Web yedeği yanındaki .sha256 ile eşleşiyor mu (yarım/bozuk yedek kullanılmaz). mtime anahtarlı önbellek."""
    try:
        mt = os.path.getmtime(yol)
        with open(yol + ".sha256", encoding="ascii") as f:
            beklenen = f.read().strip()
        return _onbellekli(("yedek_sha", yol), (mt, beklenen), lambda: _sha256_dosya(yol) == beklenen)
    except OSError:
        return False


def _dosyadan(ad, yol):
    mt = os.path.getmtime(yol)

    def uret():
        with open(yol, encoding="utf-8") as f:
            gj = json.load(f)
        return _dosya_kayitlari(gj), gj.get("meta") or {}
    kayit, meta = _onbellekli(("dosya", yol), mt, uret)
    return kayit, meta, mt


def _yedek_yaz(ad, kayitlar, imza, veri_tarihi):
    """PostGIS'ten başarıyla okununca web yedeğini güncel tut: veritabanı sonra kapanırsa gösterilen 'eski veri' en son
    görülen hâl olur. 2026-12-01 (A1-1): hedef TÜREV klasör (_web_onbellek/yedek/<ad>/), canlı _canli/<ad>/ DEĞİL.
    Yalnız imza değiştiğinde; geçici dosya + fsync + os.replace, ardından içerik sha256'sı yan dosyaya (yine atomik).
    sha256 tutmayan (yarım kalmış) yedek okumada kullanılmaz (_yedek_saglam)."""
    yol = _web_yedek_yolu(ad)
    try:
        if os.path.isfile(yol) and _yedek_saglam(yol):
            _, meta, _ = _dosyadan(ad, yol)
            if meta.get("imza") == imza:
                return
        os.makedirs(os.path.dirname(yol), exist_ok=True)
        yedek_kok.uyar(YEDEK_KLASOR)                      # aynı disk: süreç başına bir kez stderr uyarısı (K4)
        gj = {"type": "FeatureCollection",
              "meta": {"kaynak": "postgis", "imza": imza, "uretim": datetime.now().astimezone().isoformat(timespec="seconds"),
                       "veri_tarihi": veri_tarihi, "uretici": "web_app.py (PostGIS yedeği, türev)"},
              "features": [_ozellik(r, ad) for r in kayitlar]}
        veri = json.dumps(gj, ensure_ascii=False).encode("utf-8")
        ek = f".{os.getpid()}.{threading.get_ident()}.tmp"
        for hedef, icerik in ((yol, veri), (yol + ".sha256", hashlib.sha256(veri).hexdigest().encode("ascii"))):
            with open(hedef + ek, "wb") as f:
                f.write(icerik)
                f.flush()
                os.fsync(f.fileno())
            os.replace(hedef + ek, hedef)
    except OSError:
        pass                                              # yedek yazılamazsa harita yine PostGIS'ten çalışır


_YEDEK_IMZA = {}


def _envanter(ad):
    """-> (kayitlar, meta). meta: kaynak 'postgis' | 'dosya', tarih, kayit, (dosyada) neden + imza."""
    if ad == PG_CALISMA:
        try:
            imza, (kayit, veri_tarihi) = _pg_onbellekli(("envanter", ad), _pg_envanter)
            if _YEDEK_IMZA.get(ad) != imza:
                _yedek_yaz(ad, kayit, imza, veri_tarihi)
                _YEDEK_IMZA[ad] = imza
            return kayit, {"kaynak": "postgis", "tarih": veri_tarihi, "kayit": len(kayit), "imza": imza}
        except HTTPException as e:
            if e.status_code != 503:
                raise
            yol = _calisma_dosyasi(ad)
            if not yol:
                raise HTTPException(503, PG_KAPALI + " Kayıtlı kopya (nesneler_zengin.geojson) da yok: PostGIS'i açın"
                                         " ya da 'python envanter_cikti.py' ile üretin.")
            kayit, meta, mt = _dosyadan(ad, yol)
            return kayit, {"kaynak": "dosya", "eski": True, "neden": "Veritabanı kapalı",
                           "tarih": meta.get("veri_tarihi") or meta.get("uretim") or _iso(mt),
                           "dosya_tarihi": _iso(mt), "kayit": len(kayit), "imza": f"dosya:{mt}",
                           "ipucu": "Canlı veriye dönmek için proje klasöründe 'pg baslat' çalıştırıp sayfayı yenileyin."}
    yol = _calisma_dosyasi(ad)
    if not yol:
        raise HTTPException(404, "Çalışma bulunamadı.")
    kayit, meta, mt = _dosyadan(ad, yol)
    return kayit, {"kaynak": "dosya", "eski": False, "tarih": meta.get("uretim") or _iso(mt), "kayit": len(kayit),
                   "imza": f"dosya:{mt}"}


def _kare_url(ad, r):
    k = os.path.basename(r.get("kanit_kirp") or r.get("kirp") or "")
    return f"/canli_kare/{ad}/{k}" if DOSYA_DESEN.match(k) else None


def _ozellik(r, ad):
    p = {k: v for k, v in r.items() if k not in ("lon", "lat")}
    p["tam_adres"] = f"{r['mahalle']}, {ILCE_AD}" if r.get("mahalle") else ""
    if r["sinif"] == "kova":
        p["kova_mi"] = "evet"
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]}, "properties": p}


# ─── sayfa + statik ──────────────────────────────────────────────────────────
def _surum():
    h = hashlib.sha1()
    for ad in sorted(STATIK):
        with open(os.path.join(WEB_KLASOR, ad), "rb") as f:
            h.update(f.read())
    return h.hexdigest()[:12]


@app.get("/")
def ana_sayfa(request: Request):
    yol = os.path.join(WEB_KLASOR, "index.html")
    surum = _onbellekli("surum", tuple(os.path.getmtime(os.path.join(WEB_KLASOR, a)) for a in STATIK), _surum)
    with open(yol, encoding="utf-8") as f:
        html = f.read().replace("{{SURUM}}", surum)
    etag = '"' + hashlib.sha1(html.encode()).hexdigest()[:20] + '"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "no-cache"})
    return Response(html, media_type="text/html; charset=utf-8", headers={"ETag": etag, "Cache-Control": "no-cache"})


@app.get("/static/{dosya}")
def statik(request: Request, dosya: str, v: str = ""):
    if dosya not in STATIK:
        raise HTTPException(404)
    # sürüm anahtarlı istek (index.html ?v=<içerik özeti>) değişmez -> 1 yıl; anahtarsız -> her seferinde doğrula
    cc = "public, max-age=31536000, immutable" if v else "no-cache"
    return _dosya(request, os.path.join(WEB_KLASOR, dosya), STATIK[dosya], cc)


# Yerel harita kütüphaneleri (web/vendor/<paket>-<sürüm>/...): yalnız açılışta listelenen dosyalar sunulur
# (yol geçişi yok). Sürüm klasör adında olduğundan içerik değişmez -> 1 yıl immutable.
VENDOR_KLASOR = os.path.join(WEB_KLASOR, "vendor")
_VENDOR_TUR = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".png": "image/png"}
VENDOR = {os.path.relpath(os.path.join(k, a), VENDOR_KLASOR).replace(os.sep, "/"): _VENDOR_TUR[os.path.splitext(a)[1]]
          for k, _, dosyalar in os.walk(VENDOR_KLASOR) for a in dosyalar if os.path.splitext(a)[1] in _VENDOR_TUR}


@app.get("/vendor/{yol:path}")
def vendor(request: Request, yol: str):
    if yol not in VENDOR:
        raise HTTPException(404)
    return _dosya(request, os.path.join(VENDOR_KLASOR, *yol.split("/")), VENDOR[yol], "public, max-age=31536000, immutable")


# ─── özet + kapsama ──────────────────────────────────────────────────────────
def _kapsama(ad):
    import kapsama
    klasor = _calisma_klasoru(ad)
    im = kapsama.imza(klasor, ONBELLEK_KLASOR)
    try:
        return _onbellekli(("kapsama", ad), im, lambda: kapsama.guncel(klasor, ONBELLEK_KLASOR))
    except Exception:                                      # bozuk önbellek dosyası vb.: tablo kapsamasız gösterilir
        return None


def _pg_goruntu_tarihi(con):
    s = _pg("SELECT goruntu_tarihi FROM tarama WHERE kaynak = 'mapillary_envanter' ORDER BY id DESC LIMIT 1", con=con)
    return s[0]["goruntu_tarihi"] if s else None


@app.get("/api/ozet")
def ozet(request: Request, ad: str = PG_CALISMA):
    kap = _kapsama(ad)
    goruntu_tarihi, pg_imza, pg_durum = None, "yok", "postgis"
    try:
        pg_imza, goruntu_tarihi = _pg_onbellekli(("ozet",), _pg_goruntu_tarihi)
    except HTTPException:
        pg_durum = "kapalı"                                # veritabanı kapalı: görüntü tarihi boş kalır
    mahalleler = []
    for m in sorted((kap or {}).get("mahalleler", {}), key=lambda a: a.translate(
            str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU"))):
        k = kap["mahalleler"][m]
        mahalleler.append({"mahalle": m, "sokak_km": k.get("sokak_km"), "kapsama_yuzde": k.get("kapsama_yuzde")})
    veri = {"toplam": {"kapsama_yuzde": (kap or {}).get("toplam", {}).get("kapsama_yuzde"),
                       "sokak_km": (kap or {}).get("toplam", {}).get("sokak_km")},
            "mahalleler": mahalleler,
            "kaynak": {"kapsama": None if not kap else {
                           "yontem": kap["yontem"], "dizi": kap["dizi"], "kare": kap["kare"],
                           "son_tarama": kap["son_tarama"], "hesaplandi": kap["uretim"],
                           "goruntu_tarihi": goruntu_tarihi}}}
    return _json(request, veri, (pg_imza, (kap or {}).get("imza"), pg_durum))


# ─── harita noktaları + popup ayrıntısı ──────────────────────────────────────
ALANLAR = ["id", "sinif", "lon", "lat", "tur", "etiket", "mahalle", "dusuk", "ad", "orta", "oto"]


def _kaynak(teyit):
    """2026-12-08 (kullanıcı kararı, tek liste): kayıt kaynağı TÜRETİLİR (veritabanına yazılmaz): teyit 'claude_gozle' ->
    'claude_teyitli'; diğer her şey (Claude gözü görmemiş: otomatik mod, ek kayıt, şüpheli...) -> 'otomatik'."""
    return "claude_teyitli" if teyit == "claude_gozle" else "otomatik"


def _satir(r):
    kova = r["sinif"] == "kova"
    return [r["id"], "k" if kova else "d", round(r["lon"], 6), round(r["lat"], 6),
            (r.get("kova_bicim") or "belirsiz") if kova else (r.get("tur") or ""),
            (r.get("kova_bicim") or "belirsiz") if kova else (r.get("tur_ad") or "Belirsiz"),
            r.get("mahalle") or "", 1 if r.get("guven") == "Düşük" else 0, "" if kova else (r.get("ad") or ""),
            1 if r.get("guven") == "Orta" else 0, 1 if _kaynak(r.get("teyit")) == "otomatik" else 0]


def _bbox(bbox):
    try:
        b = [float(x) for x in bbox.split(",")]
    except ValueError:
        raise HTTPException(400, "bbox = minBoylam,minEnlem,maxBoylam,maxEnlem")
    if len(b) != 4 or not (-180 <= b[0] <= b[2] <= 180 and -90 <= b[1] <= b[3] <= 90):
        raise HTTPException(400, "bbox = minBoylam,minEnlem,maxBoylam,maxEnlem")
    return b


def _pg_bbox(b):
    """Ölçek yolu (çok ilçe / 100 bin+ kayıt): yalnız görünen kutu, GIST indeksiyle (geom && zarf), parametreli."""
    zarf = "geom && ST_MakeEnvelope(%s, %s, %s, %s, 4326)"
    with _baglan() as con:
        d = _pg(f"SELECT id, ad, tur, tur_ad, mahalle, guven, teyit, ST_X(geom) lon, ST_Y(geom) lat FROM dukkanlar "
                f"WHERE durum = 'aktif' AND {zarf}", b, con)
        k = _pg(f"SELECT id, bicim, mahalle, guven, teyit, ST_X(geom) lon, ST_Y(geom) lat FROM kovalar "
                f"WHERE durum = 'aktif' AND {zarf}", b, con)
    return ([_satir({"id": f"d{s['id']}", "sinif": "tabela", **s, "mahalle": _mahalle_adi(s["mahalle"])}) for s in d] +
            [_satir({"id": f"k{s['id']}", "sinif": "kova", "kova_bicim": s["bicim"], **s,
                     "mahalle": _mahalle_adi(s["mahalle"])}) for s in k])


@app.get("/api/noktalar/{ad}")
def noktalar(request: Request, ad: str, bbox: str = ""):
    if bbox and ad == PG_CALISMA:
        try:
            satir = _pg_bbox(_bbox(bbox))
            return JSONResponse({"meta": {"kaynak": "postgis", "kayit": len(satir), "bbox": True},
                                 "alanlar": ALANLAR, "satirlar": satir}, headers={"Cache-Control": "no-cache"})
        except HTTPException as e:
            if e.status_code != 503:
                raise                                        # PostGIS kapalı: aşağıda tam yedek + süzme
    kayit, meta = _envanter(ad)
    imza = meta.pop("imza")
    if bbox:                                                 # yedek dosyada kutu süzgeci (önbelleğe alınmaz)
        b = _bbox(bbox)
        veri = {"meta": {**meta, "bbox": True}, "alanlar": ALANLAR, "satirlar": [
            _satir(r) for r in kayit if b[0] <= r["lon"] <= b[2] and b[1] <= r["lat"] <= b[3]]}
    else:
        veri = _onbellekli(("noktalar", ad), imza, lambda: {"meta": meta, "alanlar": ALANLAR,
                                                            "satirlar": [_satir(r) for r in kayit]})
    return _json(request, veri, (ad, imza, bbox), baslik={"X-Veri-Kaynak": meta["kaynak"]})


@app.get("/api/kayit/{ad}/{kid}")
def kayit(request: Request, ad: str, kid: str):
    if not re.match(r"^[dkf][0-9]{1,9}$", kid):
        raise HTTPException(404)
    if kid[0] == "f":                                       # yedek dosya kimliği: dosyadan (PostGIS açılmış olsa da)
        yol = _calisma_dosyasi(ad)
        if not yol:
            raise HTTPException(404)
        kayitlar, _, mt = _dosyadan(ad, yol)
        imza = f"dosya:{mt}"
    else:
        kayitlar, meta = _envanter(ad)
        imza = meta["imza"]
    dizin = _onbellekli(("dizin", ad, kid[0]), imza, lambda: {r["id"]: r for r in kayitlar})
    r = dizin.get(kid)
    if not r:
        raise HTTPException(404, "Kayıt bulunamadı (veri yenilenmiş olabilir; sayfayı yenileyin).")
    p = dict(r)
    p["tam_adres"] = f"{r['mahalle']}, {ILCE_AD}" if r.get("mahalle") else ""
    p["kaynak"] = _kaynak(r.get("teyit"))
    p["kare_url"] = _kare_url(ad, r)
    p["onizleme_url"] = p["kare_url"] + "?w=400" if p["kare_url"] else None
    return _json(request, p, (imza, kid))


@app.get("/api/canli")
def canli_liste():
    """Aktif çalışmalar (en yeni önce): _canli/ altında nesneler.geojson olan klasörler. Eski çalışmalar
    (yildirim, eflak, eflak_tam) 2026-11-30'da _arsiv/canli_eski/'ye taşındı, burada görünmez."""
    if not os.path.isdir(CANLI_KLASOR):
        return []
    # 2026-12-08 (kullanıcı kararı): listede TEK çalışma görünsün; otomatik mod çıktısı (<ad>_otomatik) kafa karıştırdığı için
    # listelenmez. Klasör ve /api/canli/{ad} erişimi duruyor (otomatik_mod.py yazmaya devam eder).
    adlar = [d for d in os.listdir(CANLI_KLASOR)
             if AD_DESEN.match(d) and not d.endswith("_otomatik") and os.path.isfile(os.path.join(CANLI_KLASOR, d, "nesneler.geojson"))]
    return sorted(adlar, key=lambda d: -os.path.getmtime(os.path.join(CANLI_KLASOR, d, "nesneler.geojson")))


@app.get("/api/canli/{ad}")
def canli_nesneler(request: Request, ad: str):
    """Geriye uyum: tam GeoJSON (+ meta). Arayüz /api/noktalar + /api/kayit kullanır."""
    kayit, meta = _envanter(ad)
    imza = meta.pop("imza")
    ozellik = []
    for r in kayit:
        f = _ozellik(r, ad)
        f["properties"]["kare_url"] = _kare_url(ad, r)
        ozellik.append(f)
    return _json(request, {"type": "FeatureCollection", "meta": meta, "features": ozellik}, (ad, imza, "tam"),
                 baslik={"X-Veri-Kaynak": meta["kaynak"]})


# ─── mahalle sınırları ───────────────────────────────────────────────────────
def _mahalle_sinirlari():
    from shapely.geometry import mapping, shape
    with open(MAHALLE_YOL, encoding="utf-8") as f:
        v = json.load(f)
    ilce = shape(v["ilce"])
    out = []
    for m in v["mahalleler"]:
        g = shape(m["geom"])
        if not g.is_empty and ilce.contains(g.representative_point()):          # komşu ilçe mahallelerini ayıkla
            out.append({"type": "Feature", "properties": {"mahalle": _mahalle_adi(m["ad"])},
                        "geometry": mapping(g.simplify(0.00005))})
    return {"type": "FeatureCollection", "features": out}


@app.get("/api/mahalleler")
def mahalleler(request: Request):
    if not os.path.isfile(MAHALLE_YOL):
        return {"type": "FeatureCollection", "features": []}
    mt = os.path.getmtime(MAHALLE_YOL)
    return _json(request, _onbellekli("mahalleler", mt, _mahalle_sinirlari), ("mahalleler", mt))


# ─── işletmeler (CSV + kullanımdışı JSON) ────────────────────────────────────
def _isletmeler(ad, tur, mahalle, q):
    kayit, _ = _envanter(ad)
    qn, mah = _norm(q), _mahalle_adi(mahalle)
    out, sayim = [], {}
    for r in kayit:
        if r["sinif"] != "tabela" or (mah and r.get("mahalle") != mah):
            continue
        if qn and qn not in _norm(f'{r.get("ad")} {r.get("tur_ad")} {r.get("mahalle")}'):
            continue
        t = r.get("tur") or "belirsiz"
        sayim[t] = sayim.get(t, 0) + 1                        # tür sayıları seçili türden bağımsız (tek geçiş)
        if tur and t != tur:
            continue
        m = r.get("mahalle")
        out.append({"ad": r.get("ad"), "tur": t, "tur_ad": r.get("tur_ad"), "alt_tur": "",
                    "mahalle": f"{m} Mahallesi" if m else "", "tam_adres": f"{m} Mah., {ILCE_AD}/Bursa" if m else f"{ILCE_AD}/Bursa",
                    "tur_kaynak": r.get("tur_kaynak") or "", "tabela_sayisi": r.get("gozlem"), "tabela_metni": "",
                    "google_url": r.get("google_url"), "mapillary_url": r.get("mapillary_url"),
                    "lat": r["lat"], "lon": r["lon"], "kare_url": _kare_url(ad, r), "guven": r.get("guven") or ""})
    return out, sayim


@app.get("/api/isletmeler", deprecated=True)
def isletmeler(tur: str = "", mahalle: str = "", q: str = "", ad: str = PG_CALISMA):
    satir, sayim = _isletmeler(ad, tur, mahalle, q)
    return {"isletmeler": satir, "tur_sayim": sayim, "uyari": "kullanımdışı: /api/noktalar kullanın"}


_FORMUL_BAS = ("=", "+", "-", "@", "|", "%")
_BOSLUK = " \t\r\n 　"


def _hucre(v):
    """CSV/Excel formül enjeksiyonu: =, +, -, @, | (DDE), % ve sekme/CR/LF ile başlayan metin formül olarak çalışmasın.
    2026-12-01 (A3-1): baştaki boşluklar atlanarak bakılır (" =1+1"), tam genişlik/uyumluluk biçimleri NFKC ile
    katlanır ("＝1+1", "＋", "＠", "｜", "％"). Kaçış: başa tek tırnak; özgün metin değişmez."""
    if not isinstance(v, str) or not v:
        return v
    if v[:1] in ("\t", "\r", "\n"):
        return "'" + v
    bas = unicodedata.normalize("NFKC", v.lstrip(_BOSLUK)[:4]).lstrip(_BOSLUK)[:1]
    return "'" + v if bas in _FORMUL_BAS else v


@app.get("/api/isletmeler.csv")
def isletmeler_csv(tur: str = "", mahalle: str = "", q: str = "", ad: str = PG_CALISMA, ayirici: str = ""):
    """Excel-TR uyumlu (2026-11-30): UTF-8 BOM + noktalı virgül ayırıcı (Türkçe Excel'in liste ayırıcısı ';'
    olduğu için virgüllü CSV tek sütuna yığılıyordu). Eski virgüllü biçim gereken istemci: ?ayirici=virgul.
    Noktalı virgül biçiminde lat/lon ondalığı virgüllü yazılır (Türkçe Excel sayı olarak açsın); ?ayirici=virgul biçiminde
    noktalı kalır. Sütun adları ve sırası değişmedi."""
    satir, _ = _isletmeler(ad, tur, mahalle, q)
    tampon = io.StringIO()
    tampon.write("﻿")                             # Excel Türkçe karakterleri doğru açsın (UTF-8 BOM)
    if satir:
        eski = ayirici in ("virgul", ",")
        w = csv.DictWriter(tampon, fieldnames=list(satir[0].keys()), extrasaction="ignore", delimiter="," if eski else ";")
        w.writeheader()
        w.writerows({k: (str(v).replace(".", ",") if (not eski and isinstance(v, float)) else _hucre(v)) for k, v in s.items()}
                    for s in satir)
    return Response(tampon.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=isletmeler.csv", "Cache-Control": "no-store"})


@app.get("/api/isletmeler.xlsx")
def isletmeler_xlsx(tur: str = "", mahalle: str = "", q: str = "", ad: str = PG_CALISMA):
    """2026-12-08: CSV ile aynı süzgeç ve aynı sütunlar, Excel (.xlsx). Metin hücreleri _hucre ile formül kaçışlıdır;
    lat/lon sayı olarak yazılır. Kalın+renkli başlık, otomatik süzgeç, üst satır sabit, sütun genişlikleri."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    satir, _ = _isletmeler(ad, tur, mahalle, q)
    wb = Workbook()
    ws = wb.active
    ws.title = "İşletmeler"
    kolon = list(satir[0].keys()) if satir else ["ad", "tur", "tur_ad", "alt_tur", "mahalle", "tam_adres", "tur_kaynak",
                                                 "tabela_sayisi", "tabela_metni", "google_url", "mapillary_url",
                                                 "lat", "lon", "kare_url", "guven"]
    ws.append(kolon)
    for s in satir:
        ws.append([_hucre(s.get(k)) if isinstance(s.get(k), str) else s.get(k) for k in kolon])
    baslik_yazi, baslik_dolgu = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F4E79")
    for h in ws[1]:
        h.font, h.fill, h.alignment = baslik_yazi, baslik_dolgu, Alignment(vertical="center")
    for i, k in enumerate(kolon, 1):
        en = max([len(str(k))] + [len(str(s.get(k) if s.get(k) is not None else "")) for s in satir[:500]])
        ws.column_dimensions[get_column_letter(i)].width = min(max(en + 2, 10), 60)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(kolon))}{max(len(satir) + 1, 1)}"
    tampon = io.BytesIO()
    wb.save(tampon)
    return Response(tampon.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename=isletmeler.xlsx", "Cache-Control": "no-store"})


# ─── kanıt kareleri ──────────────────────────────────────────────────────────
def _onizleme(kaynak, ad, dosya, w):
    """WebP küçük resim; kaynak değişirse (mtime) yeniden üretilir. Geçici dosya + os.replace (yarım dosya yok)."""
    hedef = os.path.join(ONIZLEME_KLASOR, ad, f"{dosya[:-4]}.{w}.webp")
    if os.path.isfile(hedef) and os.path.getmtime(hedef) >= os.path.getmtime(kaynak):
        return hedef
    from PIL import Image
    os.makedirs(os.path.dirname(hedef), exist_ok=True)
    with Image.open(kaynak) as im:
        im = im.convert("RGB")
        im.thumbnail((w, w * 2))
        gecici = f"{hedef}.{threading.get_ident()}.tmp"
        im.save(gecici, "WEBP", quality=72, method=4)
    os.replace(gecici, hedef)
    return hedef


@app.get("/canli_kare/{ad}/{dosya}")
def canli_kare(request: Request, ad: str, dosya: str, w: int = 0):
    klasor = _calisma_klasoru(ad)
    if not DOSYA_DESEN.match(dosya) or (w and w not in ONIZLEME_GENISLIK):
        raise HTTPException(404)
    # geniş Mapillary görüntüsü varsa o (bağlam), yoksa kırpıntı, yoksa düzeltilmiş kanıt karesi (kirp_duzeltme, 2026-11-24)
    for alt in ("genis", "kirp", "kirp_duzeltme"):
        yol = os.path.join(klasor, alt, dosya)
        if os.path.isfile(yol) and _icinde(os.path.join(klasor, alt), yol):
            break
    else:
        raise HTTPException(404)
    # aynı ad sonradan geniş görüntüyle değişebilir -> 'immutable' değil; 1 gün taze, sonra ETag ile doğrulama
    cc = "public, max-age=86400, stale-while-revalidate=604800"
    if w:
        try:
            return _dosya(request, _onizleme(yol, ad, dosya, w), "image/webp", cc)
        except (OSError, ValueError):                       # bozuk görüntü / yazılamayan önbellek: tam boy JPEG
            pass
    return _dosya(request, yol, "image/jpeg", cc)


if __name__ == "__main__":
    import uvicorn
    print("Yıldırım Kent Envanteri -> http://127.0.0.1:8000")
    uvicorn.run(app, host="127.0.0.1", port=8000)
