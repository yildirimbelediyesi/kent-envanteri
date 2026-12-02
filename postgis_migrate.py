# -*- coding: utf-8 -*-
# POSTGIS ŞEMA GÖÇÜ (migration) — 2026-12-01, kullanıcı kararı K6.
# Eskiden postgis_aktar._baglan() her bağlanışta aşağıdaki SEMA'yı çalıştırıyordu (CREATE/ALTER/tetikleyici).
# Artık şema YALNIZ bu betikle kurulur/güncellenir; postgis_aktar bağlanırken yalnız okur (eksik şemada durur).
#
#   python postgis_migrate.py           şemayı uygula (idempotent: güncelse hiçbir DDL çalışmaz)
#   python postgis_migrate.py --durum   yalnız oku: uygulanmış sürüm(ler) ve bu dosyadaki SEMA'nın sha256'sı
#   python postgis_migrate.py --kuru    kuru çalıştırma (salt okur oturum): göç hedefine göre eksik/fazla tablo,
#                                       sütun, tetikleyici + sürüm kaydı; hiçbir şey yazmaz
#
# İdempotentlik iki katlı:
#   1) SEMA'nın her komutu tekrar çalıştırılabilir biçimdedir (IF NOT EXISTS / CREATE OR REPLACE /
#      DROP TRIGGER IF EXISTS + CREATE TRIGGER) — tests/postgis_migrate_test.py bunu metinden denetler.
#   2) Uygulanan SEMA'nın sha256'sı `sema_surum` tablosuna yazılır; aynı sha zaten kayıtlıysa SEMA hiç çalışmaz.
# Şemayı değiştirmek: SEMA'ya YENİ idempotent komut ekleyin (mevcut olanı silmeyin), sonra bu betiği çalıştırın.
# Bağlantı: postgis_aktar.BAGLANTI (PGHOST/PGPORT/PGUSER/PGDATABASE; parola pgpass.conf).
import hashlib
import sys

SEMA = """
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE TABLE IF NOT EXISTS tarama (
  id serial PRIMARY KEY, kaynak text NOT NULL, aciklama text,
  baslangic timestamptz DEFAULT now(), goruntu_tarihi text);
CREATE TABLE IF NOT EXISTS dukkanlar (
  id serial PRIMARY KEY, tarama_id int REFERENCES tarama(id), durum text DEFAULT 'aktif',
  ad text, tur_ad text, mahalle text, guven text, guven_neden text, teyit text, foto_sayisi int,
  mapillary text, google_maps text, geom geometry(Point, 4326));
ALTER TABLE dukkanlar ADD COLUMN IF NOT EXISTS tur text, ADD COLUMN IF NOT EXISTS harita_adi text,
  ADD COLUMN IF NOT EXISTS kesik_ad boolean, ADD COLUMN IF NOT EXISTS kirp text;
CREATE TABLE IF NOT EXISTS kovalar (
  id serial PRIMARY KEY, tarama_id int REFERENCES tarama(id), durum text DEFAULT 'aktif',
  bicim text, kategori text, mahalle text, guven text, teyit text, gozlem int,
  mapillary text, google_maps text, geom geometry(Point, 4326));
ALTER TABLE kovalar ADD COLUMN IF NOT EXISTS kirp text;
CREATE TABLE IF NOT EXISTS yol_segment (
  id serial PRIMARY KEY, tarama_id int REFERENCES tarama(id),
  mahalle text, sokak text, ornek int, incelenen_m int, puan real, durum text,
  cukur int, timsah_sirti int, boyuna_catlak int, enine_catlak int, geom geometry(LineString, 4326));
CREATE TABLE IF NOT EXISTS yol_hasar (
  id serial PRIMARY KEY, tarama_id int REFERENCES tarama(id), durum text DEFAULT 'aktif',
  tur text, siddet text, guven text, mahalle text, sokak text, foto_tarih text, mapillary text,
  geom geometry(Point, 4326));
CREATE INDEX IF NOT EXISTS dukkanlar_geom ON dukkanlar USING gist (geom);
CREATE INDEX IF NOT EXISTS kovalar_geom ON kovalar USING gist (geom);
CREATE INDEX IF NOT EXISTS yol_segment_geom ON yol_segment USING gist (geom);
CREATE INDEX IF NOT EXISTS yol_hasar_geom ON yol_hasar USING gist (geom);
ALTER TABLE yol_hasar ADD COLUMN IF NOT EXISTS kirp text, ADD COLUMN IF NOT EXISTS kontrol text;
-- 2026-11-23 anahtar: elle düzeltme eşleşmesi için TEKİL kimlik (kirp tekil değil: bir kırpıntıda birden çok dükkân,
-- bir noktada aynı türden birden çok hasar). dükkân = kirp|ad, kova = kirp, hasar = foto|tür|kutu.
ALTER TABLE dukkanlar ADD COLUMN IF NOT EXISTS anahtar text;
-- 2026-11-24: tür kararının kaynağı: 'kural kararı' | 'görüntü tahmini (düşük güven)' | 'haiku tahmini (düşük güven, harici API)' | 'göz kararı (Claude)' | 'belirsiz'
ALTER TABLE dukkanlar ADD COLUMN IF NOT EXISTS tur_kaynak text;
-- 2026-11-24 KANIT GÖRÜNTÜSÜ DÜZELTMESİ: kirp (anahtarın parçası) DEĞİŞMEZ; kirp karesi komşu dükkânı gösteriyorsa ya da
-- daha iyi kare bulunduysa gösterilecek kare kanit_kirp ('kirp_duzeltme/<dosya>.jpg', _canli/<çalışma>/ altında),
-- kanit_durum 'dogrulandi' | 'kismi'. Kaynak: <çalışma>/kanit_kirp.json (envanter_cikti.kayitlar) -> her yüklemede yazılır.
-- Geri almak: ALTER TABLE dukkanlar DROP COLUMN kanit_kirp, DROP COLUMN kanit_durum (+ DUKKAN_ALAN'dan çıkar).
ALTER TABLE dukkanlar ADD COLUMN IF NOT EXISTS kanit_kirp text, ADD COLUMN IF NOT EXISTS kanit_durum text;
ALTER TABLE yol_segment ADD COLUMN IF NOT EXISTS adres text, ADD COLUMN IF NOT EXISTS google_maps text,
  ADD COLUMN IF NOT EXISTS mapillary text;
ALTER TABLE yol_hasar ADD COLUMN IF NOT EXISTS adres text, ADD COLUMN IF NOT EXISTS google_maps text;
ALTER TABLE kovalar ADD COLUMN IF NOT EXISTS anahtar text;
ALTER TABLE yol_hasar ADD COLUMN IF NOT EXISTS anahtar text;

-- ELLE DÜZELTME KORUMASI (2026-11-19): hat dışından (QGIS / psql) yapılan her değişiklik kaydedilir,
-- hat tabloları yeniden yazınca duzeltme_uygula() ile sırayla geri uygulanır. Eşleşme = anahtar sütunu.
-- Düzeltmeyi geri almak: ilgili duzeltme satırını sil, hattı / postgis_aktar.py'yi yeniden çalıştır.
CREATE TABLE IF NOT EXISTS duzeltme (
  id serial PRIMARY KEY, tablo text NOT NULL, anahtar text NOT NULL,
  islem text NOT NULL CHECK (islem IN ('guncelle', 'sil', 'ekle')),
  alanlar jsonb, geom geometry(Point, 4326), zaman timestamptz DEFAULT now(), kullanici text DEFAULT current_user);

CREATE OR REPLACE FUNCTION elle_kaydet() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE fark jsonb; did int;
BEGIN
  IF coalesce(current_setting('envanter.hat', true), '') = 'on' THEN      -- hat yazıyor: kaydetme
    RETURN CASE TG_OP WHEN 'DELETE' THEN OLD ELSE NEW END;
  END IF;
  IF TG_OP = 'INSERT' THEN                                                  -- elle yeni kayıt
    INSERT INTO duzeltme (tablo, anahtar, islem) VALUES (TG_TABLE_NAME, '', 'ekle') RETURNING id INTO did;
    NEW.anahtar := coalesce(NEW.anahtar, 'elle:' || did);
    NEW.durum := coalesce(NEW.durum, 'aktif');
    UPDATE duzeltme SET anahtar = NEW.anahtar,
      alanlar = to_jsonb(NEW) - 'id' - 'tarama_id' - 'geom', geom = NEW.geom WHERE id = did;
    RETURN NEW;
  ELSIF TG_OP = 'UPDATE' THEN
    SELECT jsonb_object_agg(n.key, n.value) INTO fark FROM jsonb_each(to_jsonb(NEW) - 'id' - 'tarama_id' - 'geom') n
      WHERE n.value IS DISTINCT FROM (to_jsonb(OLD) -> n.key);
    IF fark IS NOT NULL OR NOT ST_Equals(NEW.geom, OLD.geom) THEN
      INSERT INTO duzeltme (tablo, anahtar, islem, alanlar, geom) VALUES (TG_TABLE_NAME, OLD.anahtar, 'guncelle', fark,
        CASE WHEN ST_Equals(NEW.geom, OLD.geom) THEN NULL ELSE NEW.geom END);
    END IF;
    RETURN NEW;
  ELSE                                                                      -- DELETE
    INSERT INTO duzeltme (tablo, anahtar, islem) VALUES (TG_TABLE_NAME, OLD.anahtar, 'sil');
    RETURN OLD;
  END IF;
END $$;
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['dukkanlar', 'kovalar', 'yol_hasar'] LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS elle_duzeltme ON %I', t);
    EXECUTE format('CREATE TRIGGER elle_duzeltme BEFORE INSERT OR UPDATE OR DELETE ON %I '
                   'FOR EACH ROW EXECUTE FUNCTION elle_kaydet()', t);
  END LOOP; END $$;
"""

SURUM_TABLO = "sema_surum"
SURUM_SQL = (f"CREATE TABLE IF NOT EXISTS {SURUM_TABLO} (sha text PRIMARY KEY, "
             "uygulandi timestamptz DEFAULT now(), kullanici text DEFAULT current_user)")
SEMA_SHA = hashlib.sha256(SEMA.encode("utf-8")).hexdigest()


def uygulanmis(con):
    """Yalnız okur: kayıtlı sha listesi (tablo yoksa [])."""
    if con.execute("SELECT to_regclass(%s)", (SURUM_TABLO,)).fetchone()[0] is None:
        return []
    return [r[0] for r in con.execute(f"SELECT sha FROM {SURUM_TABLO} ORDER BY uygulandi").fetchall()]


def uygula(con):
    """SEMA'yı uygular (tek işlem). -> 'guncel' (hiç DDL yok) | 'uygulandi'."""
    if SEMA_SHA in uygulanmis(con):
        return "guncel"
    con.execute(SURUM_SQL)
    con.execute(SEMA)
    con.execute(f"INSERT INTO {SURUM_TABLO} (sha) VALUES (%s) ON CONFLICT (sha) DO NOTHING", (SEMA_SHA,))
    con.commit()
    return "uygulandi"


def _sutun_bol(govde):
    """CREATE TABLE gövdesini üst düzey virgüllerden böl (geometry(Point, 4326) içindeki virgül bölmez)."""
    parca, cur, der = [], "", 0
    for ch in govde:
        if ch == "(":
            der += 1
        elif ch == ")":
            der -= 1
        if ch == "," and der == 0:
            parca.append(cur)
            cur = ""
        else:
            cur += ch
    return parca + [cur]


def hedef_sema():
    """YALNIZ METİN: SEMA + SURUM_SQL'in kurduğu hedef -> ({tablo: {sütun}}, {elle_duzeltme tetikleyicili tablo}).
    Veritabanına dokunmaz; --kuru farkı bunun ile katalog arasında hesaplar."""
    import re
    metin = "\n".join(s for s in (SEMA + ";\n" + SURUM_SQL + ";").splitlines() if not s.strip().startswith("--"))
    tablolar = {}
    for m in re.finditer(r"CREATE TABLE IF NOT EXISTS (\w+)\s*\(", metin):
        i, der = m.end(), 1
        while der:
            der += {"(": 1, ")": -1}.get(metin[i], 0)
            i += 1
        sut = set()
        for p in _sutun_bol(metin[m.end():i - 1]):
            ad = p.split()[0] if p.split() else ""
            if ad and ad.upper() not in ("PRIMARY", "CONSTRAINT", "UNIQUE", "CHECK", "FOREIGN"):
                sut.add(ad)
        tablolar.setdefault(m.group(1), set()).update(sut)
    for m in re.finditer(r"ALTER TABLE (\w+)(.*?);", metin, re.S):
        tablolar.setdefault(m.group(1), set()).update(re.findall(r"ADD COLUMN IF NOT EXISTS (\w+)", m.group(2)))
    tetik = set()
    for m in re.finditer(r"ARRAY\[([^\]]*)\]\s+LOOP.*?CREATE TRIGGER elle_duzeltme", metin, re.S):
        tetik |= set(re.findall(r"'(\w+)'", m.group(1)))
    return tablolar, tetik


def kuru(con):
    """SALT OKUR (yalnız SELECT, commit yok): mevcut şema ile göçün hedefi arasındaki fark.
    -> {'eksik_tablo', 'eksik_sutun', 'fazla_sutun', 'eksik_tetik', 'fazla_tetik', 'postgis', 'surum', 'hat_eksik', 'fark'}
    fazla_* göçün DOKUNMADIĞI şeylerdir (göç sütun/tetikleyici silmez); bilgi olarak raporlanır."""
    import postgis_aktar as pa
    hedef, tetik = hedef_sema()
    var = {}
    for t, c in con.execute("SELECT table_name, column_name FROM information_schema.columns "
                            "WHERE table_schema = current_schema()").fetchall():
        var.setdefault(t, set()).add(c)
    tetikli = {r[0] for r in con.execute("SELECT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                                         "WHERE t.tgname = 'elle_duzeltme' AND NOT t.tgisinternal").fetchall()}
    pg = con.execute("SELECT extversion FROM pg_extension WHERE extname = 'postgis'").fetchone()
    k = uygulanmis(con)
    r = {"eksik_tablo": sorted(t for t in hedef if t not in var),
         "eksik_sutun": [f"{t}.{c}" for t in sorted(hedef) if t in var for c in sorted(hedef[t] - var[t])],
         "fazla_sutun": [f"{t}.{c}" for t in sorted(hedef) if t in var for c in sorted(var[t] - hedef[t])],
         "eksik_tetik": sorted(tetik - tetikli), "fazla_tetik": sorted(tetikli - tetik),
         "postgis": pg[0] if pg else None,
         "surum": "guncel" if SEMA_SHA in k else ("kayit_yok" if not k else "farkli_sha"),
         "hat_eksik": pa.sema_eksik(con)}
    r["fark"] = bool(r["eksik_tablo"] or r["eksik_sutun"] or r["fazla_sutun"] or r["eksik_tetik"]
                     or r["fazla_tetik"] or not r["postgis"] or r["surum"] != "guncel" or r["hat_eksik"])
    con.rollback()                     # okuma işlemini kapat; hiçbir şey yazılmadı
    return r


def kuru_metin(r):
    sat = [f"SEMA sha256 {SEMA_SHA}", f"postgis eklentisi: {r['postgis'] or 'YOK'}",
           f"sema_surum: {r['surum']}"]
    for ad in ("eksik_tablo", "eksik_sutun", "fazla_sutun", "eksik_tetik", "fazla_tetik", "hat_eksik"):
        sat.append(f"{ad} ({len(r[ad])}): {', '.join(r[ad]) or '-'}")
    sat.append("SONUÇ: " + ("FARK VAR — göç yazma işlemidir, kullanıcı onayı olmadan çalıştırmayın "
                            "(python postgis_migrate.py)" if r["fark"] else "şema güncel (göç gerekmez)"))
    return "\n".join(sat)


def _baglanti():
    import psycopg
    import postgis_aktar as pa
    try:
        return psycopg.connect(**pa.BAGLANTI, connect_timeout=5)
    except psycopg.OperationalError as e:
        sys.exit(f"PostGIS'e bağlanılamadı ({e.__class__.__name__}). Önce: pg baslat")


def main():
    with _baglanti() as con:
        if "--kuru" in sys.argv:               # 2026-12-01: kuru çalıştırma, salt okur oturum, hiçbir DDL/INSERT yok
            con.read_only = True
            print(kuru_metin(kuru(con)))
            return
        if "--durum" in sys.argv:
            k = uygulanmis(con)
            print(f"SEMA sha256 {SEMA_SHA}\nuygulanmış: {k or 'yok'}\n"
                  f"durum: {'GÜNCEL' if SEMA_SHA in k else 'GÖÇ GEREKLİ (python postgis_migrate.py)'}")
            return
        print(f"şema: {uygula(con)} (sha {SEMA_SHA[:12]})")


if __name__ == "__main__":
    main()
