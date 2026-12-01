# -*- coding: utf-8 -*-
r"""PostGIS şema göçü testleri (2026-12-01, kullanıcı kararı K6). Çalıştır: python tests/postgis_migrate_test.py
Gerçek PostGIS AÇILMAZ: sahte bağlantı her SQL'i kaydeder ve küçük bir katalog durumu tutar.
  - SEMA'nın her komutu idempotent biçimde (IF NOT EXISTS / CREATE OR REPLACE / DROP IF EXISTS + CREATE TRIGGER)
  - uygula(): boş veritabanında SEMA'yı bir kez çalıştırır + sha kaydeder; ikinci çağrı 'guncel' ve hiç DDL yok
  - postgis_aktar._baglan(): yalnız SELECT çalıştırır (DDL yok); eksik sütun/tetikleyicide durur ve göçü önerir
  - postgis_aktar.py kaynağında şema komutu (CREATE/ALTER/DROP/TRIGGER) kalmadı
  - canlı dosyaların SHA256'sı önce/sonra aynı
"""
import ast
import hashlib
import os
import re
import sys

TESTLER = os.path.dirname(os.path.abspath(__file__))
KOK = os.path.dirname(TESTLER)
sys.path.insert(0, KOK)

import ilce_ayar  # noqa: E402
import postgis_aktar as pa  # noqa: E402
import postgis_migrate as pm  # noqa: E402

SONUC = []
DDL = re.compile(r"^\s*(CREATE|ALTER|DROP|DO\b|COMMENT|GRANT)", re.I)


def bak(ad, kosul, ek=""):
    SONUC.append(bool(kosul))
    print(f"  [{'GEÇTİ' if kosul else 'KALDI'}] {ad}" + (f"  :: {ek}" if ek and not kosul else ""))


def _canli_sha():
    out = {}
    for ad in sorted(os.listdir(ilce_ayar.KLASOR)):
        p = os.path.join(ilce_ayar.KLASOR, ad)
        if os.path.isfile(p):
            with open(p, "rb") as f:
                out[ad] = hashlib.sha256(f.read()).hexdigest()
    return out


class _Sonuc:
    def __init__(self, satirlar):
        self.s = satirlar

    def fetchone(self):
        return self.s[0] if self.s else None

    def fetchall(self):
        return list(self.s)


class SahteCon:
    """Katalog: sütunlar {(tablo, sütun)}, tetikli tablolar, sema_surum sha listesi (None = tablo yok)."""
    def __init__(self, sutunlar=(), tetikli=(), surum=None):
        self.sutunlar, self.tetikli, self.surum = set(sutunlar), set(tetikli), surum
        self.komutlar, self.commit_sayisi, self.kapandi, self.rollback_sayisi = [], 0, False, 0

    def execute(self, sql, param=None):
        self.komutlar.append(sql)
        s = " ".join(sql.split())
        if s.startswith("SELECT to_regclass"):
            return _Sonuc([(None if self.surum is None else pm.SURUM_TABLO,)])
        if s.startswith(f"SELECT sha FROM {pm.SURUM_TABLO}"):
            return _Sonuc([(x,) for x in (self.surum or [])])
        if s.startswith("SELECT table_name, column_name"):
            return _Sonuc(sorted(self.sutunlar))
        if s.startswith("SELECT c.relname FROM pg_trigger"):
            return _Sonuc([(t,) for t in sorted(self.tetikli)])
        if s.startswith(f"CREATE TABLE IF NOT EXISTS {pm.SURUM_TABLO}"):
            self.surum = self.surum or []
            return _Sonuc([])
        if sql is pm.SEMA:                                  # SEMA'nın kataloğa etkisi: gerekli her şey oluşur
            g, tetik = pa.gerekli_sema()
            self.sutunlar |= {(t, c) for t in g for c in g[t]}
            self.tetikli |= tetik
            return _Sonuc([])
        if s.startswith(f"INSERT INTO {pm.SURUM_TABLO}"):
            if param[0] not in self.surum:
                self.surum.append(param[0])
            return _Sonuc([])
        raise AssertionError(f"beklenmeyen SQL: {s[:80]}")

    def commit(self):
        self.commit_sayisi += 1

    def rollback(self):
        self.rollback_sayisi += 1

    def close(self):
        self.kapandi = True


def _ifadeler(sema):
    """SEMA'yı üst düzey komutlara böl ($$ gövdeleri içindeki ';' bölmez), yorumları at."""
    metin = "\n".join(s for s in sema.splitlines() if not s.strip().startswith("--"))
    parca, cur, dolar = [], [], False
    for tok in re.split(r"(\$\$|;)", metin):
        if tok == "$$":
            dolar = not dolar
        if tok == ";" and not dolar:
            if "".join(cur).strip():
                parca.append(" ".join("".join(cur).split()))
            cur = []
            continue
        cur.append(tok)
    if "".join(cur).strip():
        parca.append(" ".join("".join(cur).split()))
    return parca


def idempotent_bicim():
    print("— SEMA komutları idempotent biçimde")
    ifadeler = _ifadeler(pm.SEMA)
    bak(f"SEMA {len(ifadeler)} komuta bölündü", len(ifadeler) >= 20, len(ifadeler))
    kotu = []
    for s in ifadeler:
        u = s.upper()
        if u.startswith(("CREATE TABLE", "CREATE INDEX", "CREATE EXTENSION")):
            ok = " IF NOT EXISTS " in u
        elif u.startswith("ALTER TABLE"):
            ok = all("IF NOT EXISTS" in p for p in u.split(" ADD COLUMN")[1:]) and " ADD COLUMN " in u \
                and "DROP" not in u
        elif u.startswith("CREATE OR REPLACE FUNCTION"):
            ok = True
        elif u.startswith("DO $$"):
            ok = "DROP TRIGGER IF EXISTS" in u and u.index("DROP TRIGGER IF EXISTS") < u.index("CREATE TRIGGER")
        else:
            ok = False
        if not ok:
            kotu.append(s[:70])
    bak("her komut tekrar çalıştırılabilir (IF NOT EXISTS / OR REPLACE / DROP IF EXISTS önce)", not kotu, kotu)


def gocu_sina():
    print("— uygula(): boş veritabanı, sonra tekrar")
    con = SahteCon()
    r1 = pm.uygula(con)
    bak("ilk çağrı 'uygulandi'", r1 == "uygulandi", r1)
    bak("SEMA tam 1 kez çalıştı + sha kaydedildi + commit", con.komutlar.count(pm.SEMA) == 1
        and con.surum == [pm.SEMA_SHA] and con.commit_sayisi == 1, (con.surum, con.commit_sayisi))
    once = len(con.komutlar)
    r2 = pm.uygula(con)
    yeni = con.komutlar[once:]
    bak("ikinci çağrı 'guncel'", r2 == "guncel", r2)
    bak("ikinci çağrıda hiç DDL yok (yalnız SELECT)", yeni and all(not DDL.match(s) for s in yeni)
        and all(s.lstrip().upper().startswith("SELECT") for s in yeni), yeni)
    bak("ikinci çağrıda kayıt tekrarlanmadı", con.surum == [pm.SEMA_SHA] and con.commit_sayisi == 1)
    # eski şema (sema_surum yok, tablolar var): SEMA idempotent olduğu için uygulanır ve sürüm kaydedilir
    g, tetik = pa.gerekli_sema()
    con3 = SahteCon({(t, c) for t in g for c in g[t]}, tetik, None)
    bak("göç kaydı olmayan mevcut veritabanı: bir kez uygulanır", pm.uygula(con3) == "uygulandi"
        and pm.uygula(con3) == "guncel" and con3.komutlar.count(pm.SEMA) == 1)


def baglanis():
    print("— postgis_aktar._baglan(): yalnız okur")
    asil = pa.psycopg.connect
    g, tetik = pa.gerekli_sema()
    tam = {(t, c) for t in g for c in g[t]}
    try:
        con = SahteCon(tam, tetik, [pm.SEMA_SHA])
        pa.psycopg.connect = lambda **k: con
        c = pa._baglan()
        bak("tam şemada bağlantı döner", c is con and not con.kapandi)
        bak("bağlanışta yalnız SELECT (DDL 0)", con.komutlar and all(s.lstrip().upper().startswith("SELECT")
                                                                    for s in con.komutlar), con.komutlar)
        bak("SEMA bağlanışta çalışmadı", pm.SEMA not in con.komutlar)
        for ad, sut, tt, bek in (("eksik sütun", tam - {("dukkanlar", "tur_kaynak")}, tetik, "dukkanlar.tur_kaynak"),
                                 ("eksik tetikleyici", tam, tetik - {"kovalar"}, "tetikleyici:kovalar"),
                                 ("boş veritabanı", set(), set(), "dukkanlar.ad")):
            con = SahteCon(sut, tt, None)
            pa.psycopg.connect = lambda **k: con
            try:
                pa._baglan()
                bak(f"{ad}: durur", False, "SystemExit beklenirdi")
            except SystemExit as e:
                m = str(e.code)
                bak(f"{ad}: durur, '{bek}' ve göç komutunu söyler, DDL 0, bağlantı kapanır",
                    bek in m and "postgis_migrate.py" in m and con.kapandi
                    and all(s.lstrip().upper().startswith("SELECT") for s in con.komutlar), m)
    finally:
        pa.psycopg.connect = asil


def kaynak_temiz():
    print("— postgis_aktar.py kaynağında şema komutu yok")
    with open(os.path.join(KOK, "postgis_aktar.py"), encoding="utf-8") as f:
        agac = ast.parse(f.read())
    kotu = [n.value[:60] for n in ast.walk(agac) if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and re.search(r"\b(CREATE|ALTER\s+TABLE|DROP\s+(TABLE|TRIGGER|COLUMN)|TRIGGER)\b", n.value)]
    bak("dize sabitlerinde CREATE/ALTER/DROP/TRIGGER yok", not kotu, kotu)
    bak("postgis_aktar.SEMA kaldırıldı", not hasattr(pa, "SEMA"))


def main():
    once = _canli_sha()
    idempotent_bicim()
    gocu_sina()
    baglanis()
    kaynak_temiz()
    bak("canlı klasör SHA256 aynı", _canli_sha() == once)
    print(f"SONUÇ: postgis göç {sum(SONUC)}/{len(SONUC)} geçti (gerçek PostGIS açılmadı)")
    return 0 if all(SONUC) else 1


if __name__ == "__main__":
    sys.exit(main())
