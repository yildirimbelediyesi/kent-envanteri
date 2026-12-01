# -*- coding: utf-8 -*-
r"""Web uygulaması testleri (2026-12-01). Çalıştır: python tests/web_test.py
PostGIS / ağ / Ollama YOK: PostGIS çağrıları sahte işlevle değiştirilir; sunucu açılmaz (FastAPI TestClient).

A1-1  Web okuması canlı klasöre yazmaz: PostGIS'ten başarılı okuma web yedeğini TÜREV klasöre (geçici klasör)
      yazar; _canli/<ad>/ altındaki dosyaların SHA256'sı istekten önce ve sonra aynı. Yedek atomik + sha256 yan dosyalı;
      PostGIS kapalıyken bu yedekten "eski veri" sunulur; sha256'sı tutmayan (yarım) yedek kullanılmaz.
"""
import hashlib
import os
import shutil
import sys
import tempfile

TESTLER = os.path.dirname(os.path.abspath(__file__))
KOK = os.path.dirname(TESTLER)
sys.path.insert(0, KOK)
sys.argv = [sys.argv[0]]

from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import web_app as w  # noqa: E402

SONUC = []


def kontrol(ad, kosul, ayrinti=""):
    SONUC.append((ad, bool(kosul)))
    print(f"  [{'OK' if kosul else 'FAIL'}] {ad}" + (f"  ({ayrinti})" if ayrinti and not kosul else ""))


def _sha_klasor(k):
    out = {}
    if not os.path.isdir(k):
        return out
    for a, _, ds in os.walk(k):
        for d in ds:
            y = os.path.join(a, d)
            with open(y, "rb") as f:
                out[os.path.relpath(y, k)] = hashlib.sha256(f.read()).hexdigest()
    return out


SAHTE = [{"id": "d1", "sinif": "tabela", "lon": 29.08, "lat": 40.19, "ad": "Örnek Fırın", "tur": "firin",
          "tur_ad": "Fırın", "mahalle": "Baruthane", "guven": "Yüksek"},
         {"id": "k1", "sinif": "kova", "lon": 29.081, "lat": 40.191, "kova_bicim": "konteyner", "mahalle": "Baruthane"}]


def _pg_acik(imza):
    def f(anahtar, uret):
        return imza, (list(SAHTE), "2026-12-01T10:00:00+03:00")
    return f


def _pg_kapali(anahtar, uret):
    raise HTTPException(503, w.PG_KAPALI)


def test_yedek_canliya_yazmaz(c, gecici):
    canli = os.path.join(w.CANLI_KLASOR, w.PG_CALISMA)
    once = _sha_klasor(canli)
    w._pg_onbellekli = _pg_acik("imza-1")
    r = c.get(f"/api/noktalar/{w.PG_CALISMA}")
    kontrol("PostGIS (sahte) açık: /api/noktalar 200", r.status_code == 200, r.status_code)
    kontrol("yanıt kaynağı postgis", r.json().get("meta", {}).get("kaynak") == "postgis")
    sonra = _sha_klasor(canli)
    kontrol(f"canlı klasör SHA256 aynı ({len(once)} dosya)", once == sonra and len(once) > 0,
            [k for k in set(once) | set(sonra) if once.get(k) != sonra.get(k)][:5])
    yedek = os.path.join(gecici, w.PG_CALISMA, "nesneler_zengin.geojson")
    kontrol("web yedeği türev klasöre yazıldı", os.path.isfile(yedek))
    kontrol("yedek sha256 yan dosyası tutuyor", w._yedek_saglam(yedek))
    kontrol("geçici (.tmp) dosya kalmadı",
            not [d for d in os.listdir(os.path.dirname(yedek)) if d.endswith(".tmp")])
    # aynı imzayla ikinci istek: yeniden yazma yok (mtime aynı)
    mt = os.path.getmtime(yedek)
    w._YEDEK_IMZA.clear()
    c.get(f"/api/noktalar/{w.PG_CALISMA}")
    kontrol("aynı imzada yedek yeniden yazılmıyor", os.path.getmtime(yedek) == mt)
    # PostGIS kapalı: yedekten (daha yeni) eski veri
    w._pg_onbellekli = _pg_kapali
    r = c.get(f"/api/noktalar/{w.PG_CALISMA}")
    m = r.json().get("meta", {}) if r.status_code == 200 else {}
    kontrol("PostGIS kapalı: yedekten eski veri sunuluyor", m.get("kaynak") == "dosya" and m.get("eski") is True
            and m.get("kayit") == len(SAHTE), (r.status_code, m))
    # bozuk/yarım yedek: sha tutmuyor -> kullanılmaz
    with open(yedek, "ab") as f:
        f.write(b" ")
    kontrol("sha256'sı tutmayan yedek reddediliyor", not w._yedek_saglam(yedek))
    secilen = w._calisma_dosyasi(w.PG_CALISMA)
    kontrol("bozuk yedek yerine canlı kopya (ya da yok) seçiliyor", secilen != yedek, secilen)
    kontrol("tüm istekler sonunda canlı klasör SHA256 aynı", _sha_klasor(canli) == once)


def main():
    gecici = tempfile.mkdtemp(prefix="web_test_")
    eski = (w.YEDEK_KLASOR, w._pg_onbellekli)
    w.YEDEK_KLASOR = gecici
    try:
        c = TestClient(w.app, base_url="http://127.0.0.1")
        print("A1-1 web okuması canlıya yazmaz:")
        test_yedek_canliya_yazmaz(c, gecici)
    finally:
        w.YEDEK_KLASOR, w._pg_onbellekli = eski
        shutil.rmtree(gecici, ignore_errors=True)
    ok = sum(1 for _, o in SONUC if o)
    print(f"SONUÇ: web {ok}/{len(SONUC)}")
    return 0 if ok == len(SONUC) else 1


if __name__ == "__main__":
    sys.exit(main())
