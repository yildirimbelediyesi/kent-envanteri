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

# 2026-12-01 (K6): şema komutları (CREATE/ALTER/tetikleyici) postgis_migrate.py'ye taşındı. Bağlanış (_baglan)
# artık yalnız OKUR: gerekli tablo/sütun/tetikleyici yoksa durur ve `python postgis_migrate.py` ister.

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


def gerekli_sema():
    """Hattın okuyup yazdığı (tablo -> sütunlar) ve elle düzeltme tetikleyicisi gereken tablolar."""
    ortak = {"id", "tarama_id", "durum", "anahtar", "geom"}
    g = {"tarama": {"id", "kaynak", "aciklama", "goruntu_tarihi"},
         "dukkanlar": set(DUKKAN_ALAN) | ortak, "kovalar": set(KOVA_ALAN) | ortak,
         "duzeltme": {"id", "tablo", "anahtar", "islem", "alanlar", "geom"}}
    tetik = {"dukkanlar", "kovalar"}
    if YOL_AKTIF:
        g["yol_segment"] = set(SEG_ALAN) | {"id", "tarama_id", "geom"}
        g["yol_hasar"] = set(HASAR_ALAN) | ortak | {"kirp"}
        tetik.add("yol_hasar")
    return g, tetik


def sema_eksik(con):
    """YALNIZ OKUR (information_schema / pg_trigger): eksik 'tablo.sütun' ve 'tetikleyici:tablo' listesi."""
    var = {}
    for t, c in con.execute("SELECT table_name, column_name FROM information_schema.columns "
                            "WHERE table_schema = current_schema()").fetchall():
        var.setdefault(t, set()).add(c)
    tetikli = {r[0] for r in con.execute("SELECT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                                         "WHERE t.tgname = 'elle_duzeltme' AND NOT t.tgisinternal").fetchall()}
    g, tetik = gerekli_sema()
    eksik = [f"{t}.{c}" for t in sorted(g) for c in sorted(g[t] - var.get(t, set()))]
    return eksik + [f"tetikleyici:{t}" for t in sorted(tetik - tetikli)]


def _baglan():
    """2026-12-01 (K6): bağlanış şemayı DEĞİŞTİRMEZ, yalnız okur. Eksik şemada durur: python postgis_migrate.py"""
    try:
        con = psycopg.connect(**BAGLANTI, connect_timeout=5)
    except psycopg.OperationalError as e:
        sys.exit(f"PostGIS'e bağlanılamadı ({e.__class__.__name__}). Önce: pg baslat")
    eksik = sema_eksik(con)
    if eksik:
        con.close()
        sys.exit(f"PostGIS şeması eksik ({len(eksik)}: {', '.join(eksik[:8])}{' …' if len(eksik) > 8 else ''}). "
                 "Önce: python postgis_migrate.py")
    con.rollback()                     # okuma sorgularının açtığı işlemi kapat; çağıran temiz işlemle başlar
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


HAT_KAYNAK = "mapillary_envanter"
KORUNAN_KAYNAK = {"mapillary_envanter", "yol_durumu"}


def _kaynaga_gore(satirlar):
    """2026-12-03: satır '_kaynak' alanı (ek_kayit.yayin_satiri) -> {kaynak: [satır]}; alanı olmayan = hat."""
    out = {}
    for r in satirlar:
        out.setdefault(r.get("_kaynak") or HAT_KAYNAK, []).append(r)
    return out


def envanter_yukle(dukkan, kova, ek_kaynaklar=None):
    """Hat satırları -> tarama 'mapillary_envanter'; ek satırlar (ek_kayitlar.json) -> kendi kaynak taramaları
    (her kaynak tek işlemde yenilenir: aynı anahtar ikinci kez yazılmaz, tekrar çalıştırma yinelenme üretmez).
    ek_kaynaklar: ek dosyasının bildirdiği kaynaklar (satırı kalmayan kaynak da boşaltılır). Tabloda satırı olan
    ama ne hat ne ek dosyasınca bilinen kaynak varsa HİÇBİR ŞEY yazılmaz (sessiz eski kayıt yayımı yok)."""
    if ek_kaynaklar is None:
        import ek_kayit
        veri, hata = ek_kayit.oku()
        if hata:
            sys.exit(f"ek_kayitlar.json geçersiz, PostGIS'e yazılmadı: {hata[:3]}")
        ek_kaynaklar = ek_kayit.kaynaklar(veri)
    dk, kv = _kaynaga_gore(dukkan), _kaynaga_gore(kova)
    ek = sorted((set(ek_kaynaklar) | set(dk) | set(kv)) - {HAT_KAYNAK})
    yasak = [k for k in ek if k in KORUNAN_KAYNAK]
    if yasak:
        sys.exit(f"ek kaynak hat kaynağıyla aynı olamaz: {yasak}")
    with _baglan() as con, con.cursor() as cur:
        _hat_modu(cur)
        bilinen = {HAT_KAYNAK} | set(ek)
        tablodaki = {r[0] for r in cur.execute(
            "SELECT DISTINCT s.kaynak FROM tarama s WHERE EXISTS (SELECT 1 FROM dukkanlar t WHERE t.tarama_id = s.id) "
            "OR EXISTS (SELECT 1 FROM kovalar t WHERE t.tarama_id = s.id)")}
        bilinmeyen = sorted(tablodaki - bilinen)
        if bilinmeyen:
            con.rollback()
            sys.exit(f"PostGIS'te tanımsız tarama kaynağı {bilinmeyen}: ek_kayitlar.json'a ekleyin ya da bilinçli "
                     "kaldırın (hiçbir şey yazılmadı)")
        t = _tarama(cur, HAT_KAYNAK, "dükkân + kova (Mapillary 360°, Claude gözle doğrulama)",
                    ("dukkanlar", "kovalar"))
        _nokta_ekle(cur, "dukkanlar", DUKKAN_ALAN, t, dk.get(HAT_KAYNAK, []), lambda r: f"{r['kirp']}|{r['ad']}")
        _nokta_ekle(cur, "kovalar", KOVA_ALAN, t, kv.get(HAT_KAYNAK, []), lambda r: r["kirp"])
        print(f"PostGIS <- dükkân {len(dk.get(HAT_KAYNAK, []))} · kova {len(kv.get(HAT_KAYNAK, []))} (tarama {t})")
        for k in ek:
            te = _tarama(cur, k, f"ek kayıtlar (ek_kayitlar.json, kaynak {k})", ("dukkanlar", "kovalar"))
            _nokta_ekle(cur, "dukkanlar", DUKKAN_ALAN, te, dk.get(k, []), lambda r: f"{r['kirp']}|{r['ad']}")
            _nokta_ekle(cur, "kovalar", KOVA_ALAN, te, kv.get(k, []), lambda r: r["kirp"])
            print(f"PostGIS <- ek '{k}': dükkân {len(dk.get(k, []))} · kova {len(kv.get(k, []))} (tarama {te})")
        for tablo in ("dukkanlar", "kovalar"):        # aynı anahtar iki kez (hat + ek) yazılmamalı
            cift = cur.execute(f"SELECT anahtar, count(*) FROM {tablo} WHERE durum = 'aktif' GROUP BY 1 "
                               "HAVING count(*) > 1 LIMIT 5").fetchall()
            if cift:
                con.rollback()
                sys.exit(f"PostGIS {tablo}: yinelenen anahtar {cift} — hiçbir şey yazılmadı")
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
    dukkan, kova, _ = ec.yayin_kayitlari()        # 2026-12-03: hat + ek_kayitlar.json
    if not kapi.denetle(dukkan, kova, hat_dukkan=ec.SON["hat_dukkan"])[0]:        # 2026-11-25: kapı kapalıysa PostGIS'e yazma (önceki veri korunur)
        sys.exit(2)
    envanter_yukle(dukkan, kova)
    # 2026-11-25: yol hasarı projeden kaldırıldı (yedek: _arsiv/yol_hasari_20261125/); geri açmak için True yap
    if YOL_AKTIF:
        yol_yukle()
    ozet()


if __name__ == "__main__":
    main()
