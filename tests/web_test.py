# -*- coding: utf-8 -*-
r"""Web uygulaması testleri (2026-12-01). Çalıştır: python tests/web_test.py
PostGIS / ağ / Ollama YOK: PostGIS çağrıları sahte işlevle değiştirilir; sunucu açılmaz (FastAPI TestClient).

A1-1  Web okuması canlı klasöre yazmaz: PostGIS'ten başarılı okuma web yedeğini TÜREV klasöre (geçici klasör)
      yazar; _canli/<ad>/ altındaki dosyaların SHA256'sı istekten önce ve sonra aynı. Yedek atomik + sha256 yan dosyalı;
      PostGIS kapalıyken bu yedekten "eski veri" sunulur; sha256'sı tutmayan (yarım) yedek kullanılmaz.
A3    Güvenlik: CSV formül kaçışı (|, %, baştaki boşluk, NFKC tam genişlik); geçersiz Host -> 400 + güvenlik başlıkları;
      CSP içeriği; Host beyaz listesi; SQL parametreli (AST taraması + sahte bağlantıyla bbox); yol geçişi; XSS
      (yansıyan girdi HTML olarak dönmez, satır içi betik yok, istemci kaçış işlevi 5 karakteri kaçırır).
"""
import ast
import re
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


def _baslik_tam(r):
    return all(r.headers.get(k) == v for k, v in w.GUVENLIK_BASLIK.items())


def test_csv_kacis():
    kac = {"=1+1": True, " =1+1": True, "＝1+1": True, "|cmd": True, "%50": True, "　+1": True,
           "@x": True, "-5": True, "+90": True, "\t=x": True, "\r=x": True, "\n=x": True, "＋1": True,
           "＠x": True, "｜cmd": True, "％x": True, "﹢x": True, " =1": True,
           "Ali": False, " Ali": False, "a=b": False, "": False, "Örnek Fırın": False}
    for s, beklenen in kac.items():
        o = w._hucre(s)
        kontrol(f"_hucre({s!r}) kaçış={beklenen}", (o == "\x27" + s) if beklenen else (o == s), o)
    kontrol("_hucre metin dışını değiştirmez", w._hucre(3.5) == 3.5 and w._hucre(None) is None and w._hucre(7) == 7)


def test_csv_uc(c):
    w._pg_onbellekli = lambda anahtar, uret: ("imza-csv", ([{**SAHTE[0], "id": "d2", "ad": "=HYPERLINK(\"x\")"},
                                                             {**SAHTE[0], "id": "d3", "ad": "＝cmd|x"},
                                                             {**SAHTE[0], "id": "d4", "ad": " %0A"}], None))
    w._ONBELLEK.clear() if hasattr(w, "_ONBELLEK") else None
    r = c.get("/api/isletmeler.csv")
    govde = r.text
    kontrol("CSV ucu: 200 + text/csv + ek (attachment)", r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
            and "attachment" in r.headers.get("content-disposition", ""), (r.status_code, r.headers.get("content-type")))
    satir = govde.splitlines()[1:]
    adlar = [s.split(";")[0] for s in satir]
    kontrol("CSV ucu: formül adları tırnakla kaçışlı", all(a.lstrip("\x22").startswith("\x27") for a in adlar) and len(adlar) == 3,
            adlar)


def test_kaynak_etiketi(c):
    """2026-12-08: tek liste + kaynak etiketi. teyit 'claude_gozle' -> claude_teyitli; diğer her şey -> otomatik (türetilir, DB'ye yazılmaz)."""
    kontrol("kaynak: claude_gozle -> claude_teyitli", w._kaynak("claude_gozle") == "claude_teyitli")
    kontrol("kaynak: diğer/boş teyit -> otomatik", all(w._kaynak(t) == "otomatik" for t in (None, "", "supheli", "qwen_kova", "mapillary_coklu")))
    sahte = [{**SAHTE[0], "id": "d1", "teyit": "claude_gozle"}, {**SAHTE[0], "id": "d2", "teyit": "mapillary_coklu"}]
    w._pg_onbellekli = lambda anahtar, uret: ("imza-kaynak", (sahte, None))
    w._ONBELLEK.clear() if hasattr(w, "_ONBELLEK") else None
    v = c.get(f"/api/noktalar/{w.PG_CALISMA}").json()
    oto = v["alanlar"].index("oto")
    kontrol("noktalar: 'oto' sütunu (claude=0, otomatik=1)", [s[oto] for s in v["satirlar"]] == [0, 1], [s[oto] for s in v["satirlar"]])
    k = [c.get(f"/api/kayit/{w.PG_CALISMA}/{i}").json().get("kaynak") for i in ("d1", "d2")]
    kontrol("kayit: popup 'kaynak' alanı", k == ["claude_teyitli", "otomatik"], k)


def test_xlsx_uc(c):
    import io
    import openpyxl
    sahte = [{**SAHTE[0], "id": "x1", "ad": "=HYPERLINK(\"x\")"}, {**SAHTE[0], "id": "x2", "ad": "Örnek Fırın"}]
    w._pg_onbellekli = lambda anahtar, uret: ("imza-xlsx", (sahte, None))
    w._ONBELLEK.clear() if hasattr(w, "_ONBELLEK") else None
    r = c.get("/api/isletmeler.xlsx")
    kontrol("XLSX ucu: 200 + xlsx MIME + ek (attachment)", r.status_code == 200 and r.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet") and "attachment" in r.headers.get("content-disposition", ""),
            (r.status_code, r.headers.get("content-type")))
    ws = openpyxl.load_workbook(io.BytesIO(r.content)).active
    rc = c.get("/api/isletmeler.csv")
    csv_baslik = rc.text.lstrip("﻿").splitlines()[0].split(";")
    kontrol("XLSX: başlıklar CSV ile aynı", [h.value for h in ws[1]] == csv_baslik, [h.value for h in ws[1]])
    kontrol("XLSX: satır sayısı CSV ile aynı", ws.max_row - 1 == len(rc.text.splitlines()) - 1 == 2, (ws.max_row, len(rc.text.splitlines())))
    kontrol("XLSX: formül adı tırnakla kaçışlı, normal ad değişmez", ws["A2"].value.startswith("'") and ws["A3"].value == "Örnek Fırın",
            (ws["A2"].value, ws["A3"].value))
    kontrol("XLSX: kalın başlık + otomatik süzgeç + sabit satır", ws["A1"].font.bold and ws.auto_filter.ref and ws.freeze_panes == "A2",
            (ws.auto_filter.ref, ws.freeze_panes))


def test_host_ve_baslik(c):
    r = c.get("/api/canli")
    kontrol("geçerli Host: güvenlik başlıklarının hepsi", r.status_code == 200 and _baslik_tam(r), dict(r.headers))
    csp = r.headers.get("content-security-policy", "")
    yonerge = {p.split()[0]: p.split()[1:] for p in csp.split("; ") if p}
    kontrol("CSP: default-src 'self'", yonerge.get("default-src") == ["\x27self\x27"], csp)
    kontrol("CSP: script-src yalnız 'self' (unsafe-inline/eval yok)", yonerge.get("script-src") == ["\x27self\x27"], csp)
    kontrol("CSP: object-src 'none', base-uri 'none', frame-ancestors 'none'",
            yonerge.get("object-src") == ["\x27none\x27"] and yonerge.get("base-uri") == ["\x27none\x27"]
            and yonerge.get("frame-ancestors") == ["\x27none\x27"], csp)
    kontrol("CSP: hiçbir yönergede 'unsafe-eval' ya da joker * yok", "unsafe-eval" not in csp
            and not any(x == "*" for v in yonerge.values() for x in v), csp)
    for host in ("evil.example", "127.0.0.1.evil.example", "localhost.evil", "attacker:8000", "192.168.1.5"):
        r = c.get("/api/canli", headers={"host": host})
        kontrol(f"geçersiz Host {host!r} -> 400 + güvenlik başlıkları", r.status_code == 400 and _baslik_tam(r),
                (r.status_code, dict(r.headers)))
    for host in ("127.0.0.1", "localhost", "127.0.0.1:8000", "localhost:8000"):
        r = c.get("/api/canli", headers={"host": host})
        kontrol(f"izinli Host {host!r} -> 200", r.status_code == 200, r.status_code)
    r = c.get("/yok/boyle/bir/yol")
    kontrol("404 yanıtında da güvenlik başlıkları", r.status_code == 404 and _baslik_tam(r), r.status_code)
    r = c.get("/")
    kontrol("ana sayfa: güvenlik başlıkları + text/html", r.status_code == 200 and _baslik_tam(r)
            and r.headers["content-type"].startswith("text/html"), r.status_code)


def test_sql_parametreli(c):
    kaynak = open(os.path.join(KOK, "web_app.py"), encoding="utf-8").read()
    agac = ast.parse(kaynak)
    sabitler = {"zarf"}                                      # yalnız modül içi sabit SQL parçası (yer tutuculu)
    modul_sabit = {h.id for d in agac.body if isinstance(d, ast.Assign) and isinstance(d.value, ast.Constant)
                   and isinstance(d.value.value, str) for h in d.targets if isinstance(h, ast.Name)}
    kotu, say = [], 0
    for dugum in ast.walk(agac):
        if isinstance(dugum, ast.Call) and getattr(dugum.func, "attr", getattr(dugum.func, "id", "")) in ("_pg", "execute"):
            if not dugum.args:
                continue
            say += 1
            a = dugum.args[0]
            if isinstance(a, ast.Constant):
                continue
            if isinstance(a, ast.JoinedStr) and all(isinstance(v.value, ast.Name) and v.value.id in sabitler
                                                    for v in a.values if isinstance(v, ast.FormattedValue)):
                continue
            if isinstance(a, ast.Name) and a.id == "sorgu":      # _pg içi: execute(sorgu, arg) — sorgu çağırandan gelir
                continue
            if isinstance(a, ast.Name) and a.id in modul_sabit:   # modül düzeyinde düz metin sabit (ör. _IMZA_SQL)
                continue
            kotu.append(ast.unparse(a)[:80])
            
    kontrol(f"SQL: {say} çağrının ilk argümanı sabit / yer tutuculu (biçimlenmiş girdi yok)", not kotu and say >= 5, kotu)
    kontrol("SQL: % ya da .format ile sorgu kurulmuyor", not re.search(r"(SELECT|INSERT|UPDATE|DELETE)[^\n]*[\x22\x27]\s*(%|\.format\()",
                                                                     kaynak), "")
    yakalanan = []
    eski = (w._pg, w._baglan)

    class _Bag:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    w._baglan = lambda: _Bag()
    w._pg = lambda sorgu, arg=None, con=None: yakalanan.append((sorgu, arg)) or []
    try:
        r = c.get(f"/api/noktalar/{w.PG_CALISMA}", params={"bbox": "29,40,29.1,40.2"})
        kontrol("bbox: değerler SQL metnine girmiyor, parametre olarak gidiyor",
                r.status_code == 200 and len(yakalanan) == 2 and all(a == [29.0, 40.0, 29.1, 40.2] and "29.1" not in s
                                                                     and s.count("%s") == 4 for s, a in yakalanan),
                (r.status_code, yakalanan))
        for kotu_bbox in ("1,2,3,4);DROP TABLE dukkanlar;--", "1,2,3", "nan,nan,nan,nan", "0,0,999,0"):
            yakalanan.clear()
            r = c.get(f"/api/noktalar/{w.PG_CALISMA}", params={"bbox": kotu_bbox})
            kontrol(f"kötü bbox {kotu_bbox[:24]!r} -> 400, SQL çalışmadı", r.status_code == 400 and not yakalanan,
                    (r.status_code, yakalanan))
    finally:
        w._pg, w._baglan = eski


def test_yol_gecisi(c):
    yollar = ["/canli_kare/..%2F..%2F/web_app.py", "/canli_kare/yildirim_v2/..%2F..%2Fweb_app.jpg",
              "/canli_kare/yildirim_v2/..%5C..%5Cx.jpg", "/canli_kare/..%2F_canli/a.jpg", "/canli_kare/../a.jpg",
              "/canli_kare/yildirim_v2/%2e%2e%2fa.jpg", "/canli_kare/C:%5CWindows/a.jpg",
              "/static/..%2Fweb_app.py", "/static/index.html", "/vendor/..%2F..%2Fweb_app.py", "/vendor/../web_app.py",
              f"/api/kayit/..%2F..%2F/d1", "/api/noktalar/..%2F..", "/api/canli/..%5C..%5C_modeller"]
    kaynak = open(os.path.join(KOK, "web_app.py"), "rb").read()[:200]
    for y in yollar:
        r = c.get(y)
        kontrol(f"yol geçişi {y[:44]!r} -> 4xx, dosya içeriği yok", 400 <= r.status_code < 500 and kaynak not in r.content
                and b"import" not in r.content[:400], r.status_code)
    kontrol("_icinde: kardeş önekli klasör içeride sayılmaz", not w._icinde(w.CANLI_KLASOR, w.CANLI_KLASOR + "_x\\a.jpg")
            and not w._icinde(w.CANLI_KLASOR, os.path.join(w.CANLI_KLASOR, "..", "web_app.py")))


def test_xss(c):
    yuk = "<script>alert(1)</script>"
    for y, p in (("/api/isletmeler", {"q": yuk, "mahalle": yuk, "tur": yuk}), ("/api/isletmeler.csv", {"q": yuk}), ("/api/isletmeler.xlsx", {"q": yuk}),
                 (f"/api/noktalar/{yuk}", {}), (f"/api/kayit/{w.PG_CALISMA}/{yuk}", {}), ("/api/ozet", {"ad": yuk})):
        r = c.get(y, params=p)
        tur = r.headers.get("content-type", "")
        kontrol(f"XSS yansıması {y[:28]!r}: HTML değil ({tur.split(";")[0] or "-"}) + nosniff",
                not tur.startswith("text/html") and r.headers.get("x-content-type-options") == "nosniff"
                and (yuk not in r.text or tur.startswith(("application/json", "text/csv"))), (r.status_code, tur))
    html = open(os.path.join(w.WEB_KLASOR, "index.html"), encoding="utf-8").read()
    satir_ici = [m for m in re.findall(r"<script\b([^>]*)>(.*?)</script>", html, re.S | re.I) if m[1].strip()]
    kontrol("index.html: satır içi betik yok (CSP script-src 'self' ile uyumlu)", not satir_ici, satir_ici[:2])
    kontrol("index.html: satır içi olay işleyicisi (on...=) yok", not re.search(r"\son[a-z]+\s*=", html, re.I))
    js = open(os.path.join(w.WEB_KLASOR, "app.js"), encoding="utf-8").read()
    m = re.search(r"const kacis = s => String\(s \?\? \"\"\)\.replace\(/\[([^\]]+)\]/g", js)
    kontrol("app.js kacis(): & < > \" \x27 karakterlerinin hepsini kaçırır", m and set("&<>\"\x27") <= set(m.group(1)),
            m.group(1) if m else "kacis bulunamadı")
    kontrol("app.js: eval / new Function / document.write yok",
            not re.search(r"\beval\(|new Function\(|document\.write", js))
    say = len(re.findall(r"\.innerHTML\s*=", js))
    kontrol(f"app.js innerHTML atama sayısı gözden geçirilmiş sayıda (14: yol durumu bandı kaldırıldı 2026-12-08; yeni eklenen kacis ile gözden geçirilmeli)",
            say == 14, say)


def main():
    gecici = tempfile.mkdtemp(prefix="web_test_")
    global CANLI_ONCE
    CANLI_ONCE = _sha_klasor(os.path.join(w.CANLI_KLASOR, w.PG_CALISMA))
    eski = (w.YEDEK_KLASOR, w._pg_onbellekli)
    w.YEDEK_KLASOR = gecici
    try:
        c = TestClient(w.app, base_url="http://127.0.0.1")
        print("A1-1 web okuması canlıya yazmaz:")
        test_yedek_canliya_yazmaz(c, gecici)
        print("A3 güvenlik:")
        test_csv_kacis()
        test_csv_uc(c)
        test_xlsx_uc(c)
        test_kaynak_etiketi(c)
        test_host_ve_baslik(c)
        test_sql_parametreli(c)
        test_yol_gecisi(c)
        test_xss(c)
        kontrol("güvenlik testleri sonunda canlı klasör SHA256 aynı",
                _sha_klasor(os.path.join(w.CANLI_KLASOR, w.PG_CALISMA)) == CANLI_ONCE)
    finally:
        w.YEDEK_KLASOR, w._pg_onbellekli = eski
        shutil.rmtree(gecici, ignore_errors=True)
    ok = sum(1 for _, o in SONUC if o)
    print(f"SONUÇ: web {ok}/{len(SONUC)}")
    return 0 if ok == len(SONUC) else 1


if __name__ == "__main__":
    sys.exit(main())
