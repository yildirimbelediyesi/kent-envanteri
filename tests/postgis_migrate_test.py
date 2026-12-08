# -*- coding: utf-8 -*-
r"""PostGIS şema göçü testleri (2026-12-01, kullanıcı kararı K6). Çalıştır: python tests/postgis_migrate_test.py
Gerçek PostGIS AÇILMAZ: sahte bağlantı her SQL'i kaydeder ve küçük bir katalog durumu tutar.
  - SEMA'nın her komutu idempotent biçimde (IF NOT EXISTS / CREATE OR REPLACE / DROP IF EXISTS + CREATE TRIGGER)
  - uygula(): boş veritabanında SEMA'yı bir kez çalıştırır + sha kaydeder; ikinci çağrı 'guncel' ve hiç DDL yok
  - postgis_aktar._baglan(): yalnız SELECT çalıştırır (DDL yok); eksik sütun/tetikleyicide durur ve göçü önerir
  - --kuru (2026-12-01): SEMA metninden hedef çıkarılır; katalogla eksik/fazla tablo-sütun-tetikleyici + sürüm farkı
    yalnız SELECT ile raporlanır (commit 0, SEMA çalışmaz); main --kuru oturumu read_only işaretler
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
    def __init__(self, sutunlar=(), tetikli=(), surum=None, postgis="3.4.2"):
        self.sutunlar, self.tetikli, self.surum, self.postgis = set(sutunlar), set(tetikli), surum, postgis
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
        if s.startswith("SELECT extversion FROM pg_extension"):
            return _Sonuc([(self.postgis,)] if self.postgis else [])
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
    bak(f"SEMA {len(ifadeler)} komuta bölündü", len(ifadeler) >= 15, len(ifadeler))      # 2026-12-08: yol komutları çıkınca 20 -> 15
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
        elif u.startswith("DROP TABLE IF EXISTS"):          # 2026-12-08: yol tabloları kaldırıldı (idempotent)
            ok = " CASCADE" not in u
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


def _salt_okur(con):
    return con.komutlar and all(s.lstrip().upper().startswith("SELECT") for s in con.komutlar) \
        and con.commit_sayisi == 0 and pm.SEMA not in con.komutlar


def kuru_sina():
    print("— --kuru: salt okur fark (2026-12-01)")
    hedef, tetik = pm.hedef_sema()
    bak("hedef SEMA metninden çıkarıldı (dukkanlar.tur_kaynak/kanit_kirp, kovalar.geom, duzeltme.kullanici, "
        "sema_surum.sha)", {"tur_kaynak", "kanit_kirp", "anahtar"} <= hedef.get("dukkanlar", set())
        and "geom" in hedef.get("kovalar", ()) and "kullanici" in hedef.get("duzeltme", ())
        and "sha" in hedef.get(pm.SURUM_TABLO, ()), {t: len(c) for t, c in hedef.items()})
    bak("hedef tetikleyici tabloları = dukkanlar, kovalar (yol tabloları yok)", tetik == {"dukkanlar", "kovalar"}
        and not any(t.startswith("yol_") for t in hedef),
        tetik)
    g, gt = pa.gerekli_sema()
    bak("hattın gerektirdiği şema göç hedefinin alt kümesi", all(g[t] <= hedef.get(t, set()) for t in g)
        and gt <= tetik, {t: sorted(g[t] - hedef.get(t, set())) for t in g})
    tam = {(t, c) for t in hedef for c in hedef[t]}
    con = SahteCon(tam, tetik, [pm.SEMA_SHA])
    r = pm.kuru(con)
    bak("güncel şema: fark yok, tüm listeler boş", not r["fark"] and not any(
        r[k] for k in ("eksik_tablo", "eksik_sutun", "fazla_sutun", "eksik_tetik", "fazla_tetik", "hat_eksik")), r)
    bak("güncel şema: yalnız SELECT, commit 0, okuma işlemi kapatıldı", _salt_okur(con) and con.rollback_sayisi == 1,
        con.komutlar)
    bak("güncel şema metni 'şema güncel'", "şema güncel" in pm.kuru_metin(r))
    for ad, kat, bek_k, bek in (
            ("eksik sütun", (tam - {("dukkanlar", "kanit_kirp")}, tetik, [pm.SEMA_SHA]), "eksik_sutun",
             "dukkanlar.kanit_kirp"),
            ("fazla sütun", (tam | {("kovalar", "elle_eklenen")}, tetik, [pm.SEMA_SHA]), "fazla_sutun",
             "kovalar.elle_eklenen"),
            ("eksik tetikleyici", (tam, tetik - {"kovalar"}, [pm.SEMA_SHA]), "eksik_tetik", "kovalar"),
            ("fazla tetikleyici", (tam, tetik | {"tarama"}, [pm.SEMA_SHA]), "fazla_tetik", "tarama"),
            ("eksik tablo", ({x for x in tam if x[0] != "kovalar"}, tetik, [pm.SEMA_SHA]), "eksik_tablo",
             "kovalar"),
            ("sürüm kaydı yok", (tam, tetik, None), "surum", "kayit_yok"),
            ("başka sürüm kayıtlı", (tam, tetik, ["eski"]), "surum", "farkli_sha"),
            ("boş veritabanı", (set(), set(), None), "eksik_tablo", "dukkanlar")):
        con = SahteCon(*kat)
        r = pm.kuru(con)
        deger = r[bek_k]
        bak(f"{ad}: fark var, '{bek}' raporlandı, yalnız SELECT", r["fark"] and (bek in deger if isinstance(deger, list)
                                                                                 else deger == bek)
            and _salt_okur(con) and "FARK VAR" in pm.kuru_metin(r), (deger, con.komutlar[-3:]))
    con = SahteCon(tam, tetik, [pm.SEMA_SHA], postgis=None)
    r = pm.kuru(con)
    bak("postgis eklentisi yok: fark var", r["fark"] and r["postgis"] is None and _salt_okur(con))
    # main --kuru: salt okur oturum işaretlenir, metin basılır, uygula() çalışmaz
    import contextlib
    import io
    con = SahteCon(tam, tetik, [pm.SEMA_SHA])
    asil, argv = pm._baglanti, sys.argv
    akis = io.StringIO()
    try:
        pm._baglanti = lambda: contextlib.nullcontext(con)
        sys.argv = ["postgis_migrate.py", "--kuru"]
        with contextlib.redirect_stdout(akis):
            pm.main()
    finally:
        pm._baglanti, sys.argv = asil, argv
    bak("main --kuru: read_only oturum, 'şema güncel' basıldı, yalnız SELECT, commit 0",
        getattr(con, "read_only", False) is True and "şema güncel" in akis.getvalue() and _salt_okur(con),
        akis.getvalue()[-300:])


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
    kuru_sina()
    kaynak_temiz()
    bak("canlı klasör SHA256 aynı", _canli_sha() == once)
    print(f"SONUÇ: postgis göç {sum(SONUC)}/{len(SONUC)} geçti (gerçek PostGIS açılmadı)")
    return 0 if all(SONUC) else 1


if __name__ == "__main__":
    sys.exit(main())
