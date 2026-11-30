# -*- coding: utf-8 -*-
# POSTGIS = TEK DOĞRU KAYNAK (2026-11-19) — taşınabilir kurulum C:\pgsql, yalnız localhost (pg.cmd baslat)
# Akış: hat -> envanter_cikti.kayitlar() -> envanter_yukle() -> PostGIS -> envanter_oku() -> Excel / GPKG / web geojson
#       yol_durumu.py -> yol_durumu*.geojson -> yol_yukle() -> PostGIS
# QGIS / psql ile PostGIS'e yapılan düzeltme (değiştir / sil / ekle) tetikleyiciyle "duzeltme" tablosuna yazılır;
# hat tabloyu yeniden yazınca duzeltme_uygula() hepsini geri uygular -> elle düzeltme kaybolmaz.
# Silme = durum 'silindi' (kayıt yok edilmez). Geri almak: duzeltme tablosundan satırı sil + yeniden çalıştır.
#   python postgis_aktar.py          envanter (envanter_cikti.kayitlar) + yol tablolarını yeniler, sayıları yazar
#   bağlantı: PGHOST/PGPORT/PGUSER/PGDATABASE (varsayılan 127.0.0.1:5432 envanter/yildirim), parola pgpass.conf
import json
import os
import sys

import psycopg

K = os.path.dirname(os.path.abspath(__file__))
YOL_AKTIF = False
YOL_SEG = os.path.join(K, "yol_durumu.geojson")
YOL_HASAR = os.path.join(K, "yol_durumu_hasarlar.geojson")
BAGLANTI = dict(host=os.getenv("PGHOST", "127.0.0.1"), port=int(os.getenv("PGPORT", "5432")),
                user=os.getenv("PGUSER", "envanter"), dbname=os.getenv("PGDATABASE", "yildirim"))

DUKKAN_ALAN = ["ad", "tur", "tur_ad", "tur_kaynak", "mahalle", "guven", "guven_neden", "teyit", "harita_adi", "kesik_ad",
               "foto_sayisi", "mapillary", "google_maps", "kirp", "kanit_kirp", "kanit_durum"]
KOVA_ALAN = ["bicim", "kategori", "mahalle", "guven", "teyit", "gozlem", "mapillary", "google_maps", "kirp"]
SEG_ALAN = ["mahalle", "sokak", "ornek", "incelenen_m", "puan", "durum", "cukur", "timsah_sirti", "boyuna_catlak",
            "enine_catlak", "adres", "google_maps", "mapillary"]
HASAR_ALAN = ["tur", "siddet", "guven", "kontrol", "mahalle", "sokak", "foto_tarih", "mapillary", "adres",
              "google_maps"]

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
-- 2026-11-24: tür kararının kaynağı: 'kural kararı' | 'görüntü tahmini (düşük güven)' | 'göz kararı (Claude)' | 'belirsiz'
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

DUZELTILEBILIR = {"dukkanlar": set(DUKKAN_ALAN) | {"durum"}, "kovalar": set(KOVA_ALAN) | {"durum"},
                  "yol_hasar": set(HASAR_ALAN) | {"durum"}}


def _hat_modu(cur):
    """Bu işlem (transaction) boyunca yapılan yazımlar elle düzeltme sayılmaz."""
    cur.execute("SELECT set_config('envanter.hat', 'on', true)")


def duzeltme_uygula(cur, tablolar):
    """Kayıtlı elle düzeltmeleri sırayla yeniden uygular (hat tabloyu yeniden yazdıktan sonra)."""
    say = {"guncelle": 0, "sil": 0, "ekle": 0, "bulunamadi": 0}
    for did, tablo, anahtar, islem, alanlar, geom in cur.execute(
            "SELECT id, tablo, anahtar, islem, alanlar, geom FROM duzeltme WHERE tablo = ANY(%s) ORDER BY id",
            (list(tablolar),)).fetchall():
        izinli = DUZELTILEBILIR[tablo] - {"anahtar"}        # anahtar değiştirilemez / ayrıca yazılır
        alanlar = {k: v for k, v in (alanlar or {}).items() if k in izinli}
        if islem == "ekle":
            cur.execute(f"DELETE FROM {tablo} WHERE anahtar = %s", (anahtar,))
            kol = list(alanlar)
            cur.execute(f"INSERT INTO {tablo} (anahtar{''.join(', ' + k for k in kol)}, geom) "
                        f"VALUES (%s{', %s' * len(kol)}, %s)", [anahtar] + [alanlar[k] for k in kol] + [geom])
            say["ekle"] += 1
            continue
        if islem == "sil":
            n = cur.execute(f"UPDATE {tablo} SET durum = 'silindi' WHERE anahtar = %s", (anahtar,)).rowcount
        else:
            kol = list(alanlar)
            parca = [f"{k} = %s" for k in kol] + (["geom = %s"] if geom else [])
            if not parca:
                continue
            n = cur.execute(f"UPDATE {tablo} SET {', '.join(parca)} WHERE anahtar = %s",
                            [alanlar[k] for k in kol] + ([geom] if geom else []) + [anahtar]).rowcount
        say[islem if n else "bulunamadi"] += 1
    if any(say.values()):
        print(f"elle düzeltme yeniden uygulandı: {say}")
    return say


def _baglan():
    try:
        con = psycopg.connect(**BAGLANTI, connect_timeout=5)
    except psycopg.OperationalError as e:
        sys.exit(f"PostGIS'e bağlanılamadı ({e.__class__.__name__}). Önce: pg baslat")
    con.execute(SEMA)
    return con


def _tarama(cur, kaynak, aciklama, tablolar):
    """Aynı kaynağın önceki taramasını (ve kayıtlarını) yeniler; yeni tarama kimliği döner."""
    eski = [r[0] for r in cur.execute("SELECT id FROM tarama WHERE kaynak = %s", (kaynak,))]
    for t in tablolar:      # tarama_id NULL = elle eklenmiş; duzeltme_uygula() 'ekle' kaydından yeniden kurar
        cur.execute(f"DELETE FROM {t} WHERE tarama_id = ANY(%s) OR tarama_id IS NULL", (eski,))
    cur.execute("DELETE FROM tarama WHERE id = ANY(%s)", (eski,))
    return cur.execute("INSERT INTO tarama (kaynak, aciklama, goruntu_tarihi) VALUES (%s, %s, %s) RETURNING id",
                       (kaynak, aciklama, "2026-05-28..2026-07-02 (Mapillary)")).fetchone()[0]


def _tekil(anahtarlar):
    """Aynı anahtar ikinci kez gelirse sonuna #2, #3 eklenir (sıra hat çıktısında sabittir)."""
    gor, out = {}, []
    for a in anahtarlar:
        gor[a] = gor.get(a, 0) + 1
        out.append(a if gor[a] == 1 else f"{a}#{gor[a]}")
    return out


def _nokta_ekle(cur, tablo, alanlar, t, satirlar, anahtar):
    an = _tekil([anahtar(r) for r in satirlar])
    cur.executemany(f"INSERT INTO {tablo} (tarama_id, anahtar, {', '.join(alanlar)}, geom) VALUES "
                    f"(%s, %s, {', '.join(['%s'] * len(alanlar))}, ST_SetSRID(ST_MakePoint(%s, %s), 4326))",
                    [[t, a] + [r.get(x) for x in alanlar] + [r["lon"], r["lat"]] for r, a in zip(satirlar, an)])


def envanter_yukle(dukkan, kova):
    with _baglan() as con, con.cursor() as cur:
        _hat_modu(cur)
        t = _tarama(cur, "mapillary_envanter", "dükkân + kova (Mapillary 360°, Claude gözle doğrulama)",
                    ("dukkanlar", "kovalar"))
        _nokta_ekle(cur, "dukkanlar", DUKKAN_ALAN, t, dukkan, lambda r: f"{r['kirp']}|{r['ad']}")
        _nokta_ekle(cur, "kovalar", KOVA_ALAN, t, kova, lambda r: r["kirp"])
        print(f"PostGIS <- dükkân {len(dukkan)} · kova {len(kova)} (tarama {t})")
        duzeltme_uygula(cur, ("dukkanlar", "kovalar"))


def envanter_oku():
    """PostGIS'ten (durum='aktif') envanter_cikti.yaz() biçiminde (dukkan, kova)."""
    with _baglan() as con, con.cursor() as cur:
        out = []
        for tablo, alanlar in (("dukkanlar", DUKKAN_ALAN), ("kovalar", KOVA_ALAN)):
            cur.execute(f"SELECT {', '.join(alanlar)}, round(ST_Y(geom)::numeric, 6), round(ST_X(geom)::numeric, 6) "
                        f"FROM {tablo} WHERE durum = 'aktif' ORDER BY id")
            out.append([dict(zip(alanlar + ["lat", "lon"], r[:-2] + (float(r[-2]), float(r[-1])))) for r in cur])
    print(f"PostGIS -> dükkân {len(out[0])} · kova {len(out[1])}")
    return out


def yol_yukle():
    seg = json.load(open(YOL_SEG, encoding="utf-8"))["features"]
    hs = json.load(open(YOL_HASAR, encoding="utf-8"))["features"]
    an = _tekil([f"{f['properties'].get('mapillary')}|{f['properties'].get('tur')}|"
                 f"{','.join(map(str, f['properties'].get('kutu') or []))}" for f in hs])
    for f, a in zip(hs, an):           # kalıcı anahtar (elle düzeltme eşleşmesi): fotoğraf | tür | kutu
        lon, lat = f["geometry"]["coordinates"]
        f["properties"]["kirp"] = f"{f['properties'].get('mapillary')}|{f['properties'].get('tur')}|{lat:.6f},{lon:.6f}"
        f["properties"]["anahtar"] = a
    with _baglan() as con, con.cursor() as cur:
        _hat_modu(cur)
        t = _tarama(cur, "yol_durumu", "yol hasarı (tamako_yildirim + yerel Ollama)", ("yol_segment", "yol_hasar"))
        for tablo, alanlar, fs in (("yol_segment", SEG_ALAN, seg), ("yol_hasar", HASAR_ALAN + ["kirp", "anahtar"], hs)):
            cur.executemany(f"INSERT INTO {tablo} (tarama_id, {', '.join(alanlar)}, geom) VALUES "
                            f"(%s, {', '.join(['%s'] * len(alanlar))}, ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326))",
                            [[t] + [f["properties"].get(a) for a in alanlar] + [json.dumps(f["geometry"])]
                             for f in fs])
        print(f"PostGIS <- yol parçası {len(seg)} · yol hasarı {len(hs)} (tarama {t})")
        duzeltme_uygula(cur, ("yol_hasar",))


def ozet():
    with _baglan() as con, con.cursor() as cur:
        for tablo in ("dukkanlar", "kovalar") + (("yol_segment", "yol_hasar") if YOL_AKTIF else ()):
            n, kutu = cur.execute(f"SELECT count(*), ST_Extent(geom)::text FROM {tablo}").fetchone()
            print(f"{tablo:12s} {n:5d} kayıt · {kutu}")


def main():
    import envanter_cikti as ec
    import cikti_kapisi as kapi
    dukkan, kova, _ = ec.kayitlar()
    if not kapi.denetle(dukkan, kova)[0]:        # 2026-11-25: kapı kapalıysa PostGIS'e yazma (önceki veri korunur)
        sys.exit(2)
    envanter_yukle(dukkan, kova)
    # 2026-11-25: yol hasarı projeden kaldırıldı (yedek: _arsiv/yol_hasari_20261125/); geri açmak için True yap
    if YOL_AKTIF:
        yol_yukle()
    ozet()


if __name__ == "__main__":
    main()
