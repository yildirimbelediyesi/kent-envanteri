# -*- coding: utf-8 -*-
#
# CANLI HAT — BÜTÜN YILDIRIM (Mapillary 360° kapsaması) (C:\yv, GPU)
# ------------------------------------------------------------------
# canli_hat.py'nin tespit / ışın takibi / birleştirme / tabela boyutu adımlarını ilçedeki
# bütün 360° Mapillary dizilerine uygular. Ek veri gelince yalnız giriş değişecek.
#
#   1) kare seçimi : mapillary_envanter.mapillary_topla() karo önbelleğinden (API yok) ilçe
#                    sınırındaki 360° kareler; aynı sokak birden çok kez çekildiği için her
#                    SEYRELT_M hücresi + 45°'lik yön dilimi başına tek kare (en yeni)
#   2) dizi dizi   : kareler dizinin zaman sırasıyla işlenir; panorama indirilir, işlenir,
#                    SİLİNİR (disk); her dizinin sonucu _canli/<ad>/diziler (eski yildirim çalışması: _arsiv/canli_eski/yildirim)/<id>.json
#                    (yarıda kalırsa kaldığı diziden sürer)
#   3) birleştirme : farklı dizilerin gördüğü aynı nesne mesafeyle birleştirilir
#   4) kıyas       : mevcut envanterle (taranan güzergaha KORIDOR_M yakın olanlar)
#
# Tabela boyutu henüz saha ölçümüyle doğrulanmadı (2026-11-03): çıktıda "dogrulanmadi" işaretli.
# Çıktı: _canli/<ad>/nesneler.geojson, ozet.json, kirp/  -> canli_zenginlestir.py --ad=yildirim
# Kullanım: C:\yv\Scripts\python.exe canli_ilce.py [--limit-dizi=2]

import json
import math
import os
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import requests
from PIL import Image

import canli_hat as ch
import canli_yollari
import ilce_ayar
import kova_turu as yd                      # _graph (Mapillary Graph API)
from pano_bakis import bakis

_KOKIN = os.path.dirname(os.path.abspath(__file__))
# --ad=yildirim_v2 (2026-11-11): SAM 3 yeni ayarıyla SIFIRDAN tarama; eski "yildirim" sonuçlarına dokunmaz,
# kare seçimini oradan kopyalar (API yok).
# İlçe ilce_ayar'dan (--ilce= --il=); --ad= yalnız eski klasör adlarını (yildirim, yildirim_v2) seçmek için.
AD = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--ad=")), None)     or os.path.basename(ilce_ayar.KLASOR)
KLASOR = canli_yollari.calisma(AD)         # _canli/<AD>; eski "yildirim" 2026-11-30'dan beri _arsiv/canli_eski/yildirim
DIZI_KLASOR = os.path.join(KLASOR, "diziler")
KIRP_KLASOR = os.path.join(KLASOR, "kirp")
GECICI = os.path.join(KLASOR, "gecici_pano")
SECIM_YOL = os.path.join(KLASOR, "kare_secimi.json")
SEYRELT_M = 7.0
YON_DILIM = 45
ILCE_BIRLESTIR_M = {"kova": 2.5, "tabela": 1.5}
ONDEN_INDIR = 3                                 # eşzamanlı indirme (kuyruk = 2 katı kadar kare önde)
YOLO_KLASOR = r"C:\yolveri\canli" if AD == "yildirim" else rf"C:\yolveri\{AD}"   # görüş + etiket (kanıt/kontrol)
YOLO_SINIF = {"kova": 0, "tabela": 1}
BOS_ORAN = 0.05                                 # nesnesiz görüşlerin %5'i "boş" örnek
LON0, LAT0 = ilce_ayar.merkez()                 # ilçe için tek yerel koordinat başlangıcı


def kare_sec():
    """Karo önbelleğinden ilçedeki 360° kareleri seyrelt -> {dizi: [kare_id, ...]}."""
    if os.path.exists(SECIM_YOL):
        with open(SECIM_YOL, encoding="utf-8") as f:
            return json.load(f)
    me = ilce_ayar.me()                                 # karo önbelleği bu ilçenin klasöründe
    ilce = ilce_ayar.sinir()[0]                         # --mahalle= verilirse yalnız o mahallenin karoları
    _, gor = me.mapillary_topla(ilce, False)
    yerel = ch.Yerel(LON0, LAT0)
    hucre = {}
    for gid, (lon, lat, o) in gor.items():
        if not o.get("is_pano") or not ilce_ayar.icinde(lon, lat):   # sınır dışı kare hiç seçilmez (API yok)
            continue
        x, y = yerel.xy(lon, lat)
        anahtar = (int(x // SEYRELT_M), int(y // SEYRELT_M), int((o.get("compass_angle") or 0) // YON_DILIM))
        if anahtar not in hucre or o["captured_at"] > hucre[anahtar][1]["captured_at"]:
            hucre[anahtar] = (gid, o)
    diziler = defaultdict(list)
    for gid, o in hucre.values():
        diziler[o["sequence_id"]].append((o["captured_at"], str(gid)))
    secim = {d: [g for _, g in sorted(k)] for d, k in diziler.items()}
    os.makedirs(KLASOR, exist_ok=True)
    with open(SECIM_YOL, "w", encoding="utf-8") as f:
        json.dump(secim, f)
    print(f"360° kare {sum(1 for v in gor.values() if v[2].get('is_pano'))} -> seyreltilmiş "
          f"{sum(len(v) for v in secim.values())} ({len(secim)} dizi)")
    return secim


def _dene(fn, deneme=4):
    """Geçici ağ / Mapillary hatalarında bekleyip yeniden dene (2026-11-03: 1.081 karelik dizide
    236 kare 'connection aborted' ile kaybolmuştu)."""
    for i in range(deneme):
        try:
            return fn()
        except Exception:
            if i == deneme - 1:
                raise
            time.sleep(5 * (i + 1))


def _ilce_icinde(lon, lat):
    """2026-11-12 kontrol: taranan dükkân yerlerinin %38'i ilçe DIŞINDAYDI (Osmangazi). Kullanıcı kararı: pay YOK,
    yalnız ilçe sınırı İÇİ kareler taranır (sınır ilce_ayar'dan)."""
    return ilce_ayar.icinde(lon, lat)


def _kare_bilgi(gid):
    f = _dene(lambda: yd._graph(gid, fields="captured_at,computed_geometry,computed_compass_angle,thumb_original_url"))
    if not f or f.get("computed_compass_angle") is None or not f.get("computed_geometry"):
        return None
    if AD != "yildirim" and not _ilce_icinde(*f["computed_geometry"]["coordinates"]):
        return None                                   # ilçe dışı: indirilmez, taranmaz (atlanan sayılır)
    yol = os.path.join(GECICI, f"{gid}.jpg")
    if not os.path.exists(yol):
        def indir():
            r = requests.get(f["thumb_original_url"], timeout=120)
            r.raise_for_status()
            with open(yol + ".tmp", "wb") as o:
                o.write(r.content)
            os.replace(yol + ".tmp", yol)
        _dene(indir)
    lon, lat = f["computed_geometry"]["coordinates"]
    return {"id": gid, "zaman": f["captured_at"], "lon": lon, "lat": lat,
            "pusula": f["computed_compass_angle"], "yol": yol}


def dizi_isle(dizi, kimlikler, tespit, yerel):
    """Bir diziyi işle -> nesne sözlükleri (konum, gözlem, boyut, kırpıntı)."""
    os.makedirs(GECICI, exist_ok=True)
    f_od = (ch.GW / 2) / math.tan(math.radians(ch.FOV) / 2)
    nesneler, kareler, atlanan = [], {}, 0
    t0 = time.time()
    # KARE ÖNBELLEĞİ (2026-11-12, kullanıcı: "gereksiz yere taradığın yerleri tekrar yapma"): her karenin
    # SAM 3 sonucu anında yazılır; yarıda kalan dizi yeniden başlayınca o kareler indirilmez/taranmaz.
    ob_yol = os.path.join(KLASOR, "tespit_onbellek", f"{dizi}.jsonl")
    os.makedirs(os.path.dirname(ob_yol), exist_ok=True)
    onbellek = {}
    if os.path.exists(ob_yol):
        for satir in open(ob_yol, encoding="utf-8"):
            try:
                x = json.loads(satir)
                onbellek[x["k"]["id"]] = x
            except ValueError:
                pass                                      # yarım yazılmış son satır
    ob_dosya = open(ob_yol, "a", encoding="utf-8")

    def _bilgi(g):
        return onbellek[g]["k"] if g in onbellek else _guvenli(_kare_bilgi, g)
    with ThreadPoolExecutor(ONDEN_INDIR) as ex:         # indirme GPU ile örtüşsün, ama SINIRLI ön indirme
        bekleyen = [ex.submit(_bilgi, g) for g in kimlikler[:ONDEN_INDIR * 2]]
        sonraki = len(bekleyen)
        for sira in range(len(kimlikler)):
            k = bekleyen.pop(0).result()
            if sonraki < len(kimlikler):
                bekleyen.append(ex.submit(_bilgi, kimlikler[sonraki]))
                sonraki += 1
            if (sira + 1) % 50 == 0:
                print(f"    {dizi[:8]} {sira + 1}/{len(kimlikler)} kare · {len(nesneler)} iz · "
                      f"{atlanan} atlandı · {(time.time() - t0) / (sira + 1):.1f} sn/kare", flush=True)
            if not k:
                atlanan += 1
                continue
            kareler[k["id"]] = k
            ox, oy = yerel.xy(k["lon"], k["lat"])
            if k["id"] in onbellek:
                kare_tespit = {int(o): v for o, v in onbellek[k["id"]]["t"].items()}
            else:
                pano = Image.open(k["yol"])
                kare_tespit = {}
                for ofset in ch.GORUSLER:
                    gor = bakis(pano, k["pusula"], (k["pusula"] + ofset) % 360, pitch=0, fov=ch.FOV,
                                genislik=ch.GW, yukseklik=ch.GH)
                    kare_tespit[ofset] = [[s_, round(p_, 4), [round(v, 1) for v in b_]] for s_, p_, b_ in tespit(gor)]
                ob_dosya.write(json.dumps({"k": k, "t": kare_tespit}) + "\n")
                ob_dosya.flush()
            for ofset in ch.GORUSLER:
                bakis_yonu = (k["pusula"] + ofset) % 360
                for sinif, puan, b in kare_tespit.get(ofset, []):
                    px = (b[0] + b[2]) / 2 - ch.GW / 2
                    yon = (bakis_yonu + math.degrees(math.atan2(px, f_od))) % 360
                    yer_d = None
                    if sinif == "kova":
                        dusus = math.degrees(math.atan2(b[3] - ch.GH / 2, math.hypot(px, f_od)))
                        if dusus > 2:
                            yer_d = ch.KAMERA_Y_M / math.tan(math.radians(dusus))
                            if not ch.MIN_M <= yer_d <= ch.MAX_M:
                                yer_d = None
                    ch.takip((ox, oy, yon, yer_d, sira, puan, (b[2] - b[0]) * (b[3] - b[1]),
                              (k["id"], ofset, [round(v) for v in b]), sinif), nesneler, sira)
    ob_dosya.close()
    son = [n for n in nesneler if n.p is not None and (len(n.isinlar) >= 2 or max(i[5] for i in n.isinlar) >= 0.7)]
    son = ch.birlestir(son)
    cikti = []
    os.makedirs(KIRP_KLASOR, exist_ok=True)
    for n in son:
        en_buyuk = max(n.isinlar, key=lambda i: i[6])
        foto_id, ofset, b = en_buyuk[7]
        k = kareler[foto_id]
        if not os.path.exists(k["yol"]):                 # önbellekten gelen kare: panorama yalnız kırpıntı için indirilir
            k = _guvenli(_kare_bilgi, foto_id) or k
            if not os.path.exists(k["yol"]):
                continue
        gor = bakis(Image.open(k["yol"]), k["pusula"], (k["pusula"] + ofset) % 360, pitch=0, fov=ch.FOV,
                    genislik=ch.GW, yukseklik=ch.GH)
        pay = 0.3 * max(b[2] - b[0], b[3] - b[1]) + 10
        ad = f"{dizi[:8]}_{n.sinif}_{n.no}.jpg"
        gor.crop((max(0, b[0] - pay), max(0, b[1] - pay), min(ch.GW, b[2] + pay), min(ch.GH, b[3] + pay))) \
            .save(os.path.join(KIRP_KLASOR, ad), quality=88)
        if n.sinif == "tabela":                        # 2026-11-24: aynı pencere, panoramanın doğal çözünürlüğünde
            try:                                       # (okuma/göz kontrolü için; tespit/konum değişmez, hata akışı durdurmaz)
                from pano_bakis import net_kirp
                with Image.open(k["yol"]) as pano:
                    net, _ = net_kirp(pano, k["pusula"], (k["pusula"] + ofset) % 360, b, fov=ch.FOV,
                                      genislik=ch.GW, yukseklik=ch.GH)
                os.makedirs(os.path.join(KLASOR, "kirp_net"), exist_ok=True)
                net.save(os.path.join(KLASOR, "kirp_net", ad), quality=92)
            except Exception as e:  # noqa: BLE001
                print(f"  net kırpıntı atlandı {ad}: {e}", flush=True)
        lon, lat = yerel.lonlat(*n.p)
        cikti.append({"sinif": n.sinif, "lon": round(lon, 7), "lat": round(lat, 7), "gozlem": len(n.isinlar),
                      "en_yuksek_puan": round(max(i[5] for i in n.isinlar), 2), "foto_id": foto_id,
                      "kirp": f"kirp/{ad}", **(ch.tabela_boyutu(n) if n.sinif == "tabela" else {})})
    if AD == "yildirim":                                 # YOLO bırakıldı (2026-11-11); v2'de eğitim verisi yazılmaz
        yolo_kaydet(dizi, son, kareler)
    guzergah = [[round(k["lon"], 6), round(k["lat"], 6)] for k in kareler.values()]
    for k in kareler.values():                           # disk: panoramayı sil
        try:
            os.remove(k["yol"])
        except OSError:
            pass
    return {"dizi": dizi, "kare": len(kareler), "atlanan": atlanan, "nesneler": cikti, "guzergah": guzergah}


def yolo_kaydet(dizi, son, kareler):
    """YOLO eğitim verisi (SAM 3 öğretmen -> YOLO öğrenci). Panoramalar silinmeden önce:
    güvenilir nesnelerin (>=2 gözlem, takip + birleştirme sonrası) göründüğü her düz görüş
    görüntüsü + o görüşteki bütün güvenilir kutular YOLO biçiminde. Tek karelik / şüpheli
    tespitler etikete girmez; bu görüşlerin hiçbiri 'boş' örnek olarak da kullanılmaz (çelişki).
    Boş görüşlerden BOS_ORAN kadarı 'nesne yok' örneği olarak saklanır."""
    import random
    guvenilir = [n for n in son if len(n.isinlar) >= 2]
    gorus_kutu, supheli = defaultdict(list), set()
    for n in son:
        for *_, (fid, of, b) in n.isinlar:
            (gorus_kutu[(fid, of)].append((YOLO_SINIF[n.sinif], b)) if n in guvenilir else supheli.add((fid, of)))
    rnd = random.Random(hash(dizi) & 0xffff)
    bos = [(fid, of) for fid in kareler for of in ch.GORUSLER
           if (fid, of) not in gorus_kutu and (fid, of) not in supheli and rnd.random() < BOS_ORAN]
    gi, ge = os.path.join(YOLO_KLASOR, "images"), os.path.join(YOLO_KLASOR, "labels")
    os.makedirs(gi, exist_ok=True), os.makedirs(ge, exist_ok=True)
    # şüpheli tespit de içeren görüş atlanır (etiketsiz nesne = YOLO'ya yanlış "arka plan" öğretir)
    for (fid, of) in [g for g in gorus_kutu if g not in supheli] + bos:
        k = kareler[fid]
        ad = f"{fid}_{of + 180}"
        gor = bakis(Image.open(k["yol"]), k["pusula"], (k["pusula"] + of) % 360, pitch=0, fov=ch.FOV,
                    genislik=ch.GW, yukseklik=ch.GH)
        gor.save(os.path.join(gi, ad + ".jpg"), quality=90)
        with open(os.path.join(ge, ad + ".txt"), "w") as f:
            for sinif, b in gorus_kutu.get((fid, of), []):
                f.write(f"{sinif} {(b[0] + b[2]) / 2 / ch.GW:.5f} {(b[1] + b[3]) / 2 / ch.GH:.5f} "
                        f"{(b[2] - b[0]) / ch.GW:.5f} {(b[3] - b[1]) / ch.GH:.5f}\n")


def _guvenli(fn, *a):
    try:
        return fn(*a)
    except Exception as e:
        print("   kare atlandı:", str(e)[:120])
        return None


def ilce_birlestir(diziler):
    """Diziler arası: aynı sınıftan ILCE_BIRLESTIR_M içindekileri gözlem ağırlıklı birleştir."""
    yerel = ch.Yerel(LON0, LAT0)
    hepsi = []
    for d in diziler:
        for n in d["nesneler"]:
            n = dict(n, x=yerel.xy(n["lon"], n["lat"])[0], y=yerel.xy(n["lon"], n["lat"])[1])
            hepsi.append(n)
    izgara = defaultdict(list)
    sonuc = []
    for n in sorted(hepsi, key=lambda n: -n["gozlem"]):  # en çok görülen temsilci olur
        cx, cy = int(n["x"] // 3), int(n["y"] // 3)
        es = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for m in izgara[(n["sinif"], cx + dx, cy + dy)]:
                    if math.hypot(m["x"] - n["x"], m["y"] - n["y"]) <= ILCE_BIRLESTIR_M[n["sinif"]]:
                        es = m
                        break
        if es:
            toplam = es["gozlem"] + n["gozlem"]
            es["x"] = (es["x"] * es["gozlem"] + n["x"] * n["gozlem"]) / toplam
            es["y"] = (es["y"] * es["gozlem"] + n["y"] * n["gozlem"]) / toplam
            es["gozlem"], es["dizi_sayisi"] = toplam, es.get("dizi_sayisi", 1) + 1
        else:
            izgara[(n["sinif"], cx, cy)].append(n)
            sonuc.append(n)
    for i, n in enumerate(sonuc, 1):
        n["no"] = i
        n["lon"], n["lat"] = (round(v, 7) for v in yerel.lonlat(n["x"], n["y"]))
    return sonuc, yerel


def envanter_kiyas(nesneler, guzergah, yerel):
    import sqlite3
    db = sqlite3.connect(ch.DB_YOL)
    tur = {"cop_kovasi": "kova", "magaza_tabelasi": "tabela", "reklam_tabelasi": "tabela"}
    yol_izgara = set()
    for lon, lat in guzergah:
        x, y = yerel.xy(lon, lat)
        yol_izgara.add((int(x // ch.KORIDOR_M), int(y // ch.KORIDOR_M)))
    env = []
    for i, t, lon, lat in db.execute("SELECT id, tur, lon, lat FROM nesneler WHERE tur IN "
                                     "('cop_kovasi','magaza_tabelasi','reklam_tabelasi')"):
        x, y = yerel.xy(lon, lat)
        if any((int(x // ch.KORIDOR_M) + dx, int(y // ch.KORIDOR_M) + dy) in yol_izgara
               for dx in (-1, 0, 1) for dy in (-1, 0, 1)):
            env.append({"id": i, "sinif": tur[t], "x": x, "y": y})
    db.close()
    ozet = {}
    for sinif in ("kova", "tabela"):
        bizim = [n for n in nesneler if n["sinif"] == sinif]
        onlar = [e for e in env if e["sinif"] == sinif]
        iz = defaultdict(list)
        for e in onlar:
            iz[(int(e["x"] // 10), int(e["y"] // 10))].append(e)
        ciftler = []
        for n in bizim:
            cx, cy = int(n["x"] // 10), int(n["y"] // 10)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for e in iz[(cx + dx, cy + dy)]:
                        d = math.hypot(n["x"] - e["x"], n["y"] - e["y"])
                        if d <= ch.ENVANTER_ESLE_M[sinif]:
                            ciftler.append((d, n["no"], e["id"]))
        kn, ke, hata = {}, set(), []
        for d, nn, ee in sorted(ciftler):
            if nn in kn or ee in ke:
                continue
            kn[nn] = ee
            ke.add(ee)
            hata.append(d)
        for n in bizim:
            n["envanter"] = "eslesti" if n["no"] in kn else "yeni_aday"
            n["envanter_id"] = kn.get(n["no"])
        ozet[sinif] = {"hat_buldu": len(bizim), "envanterde_guzergahta": len(onlar), "eslesen": len(hata),
                       "yeni_aday": len(bizim) - len(hata), "kacirilan": len(onlar) - len(hata),
                       "konum_hatasi_ortanca_m": round(float(np.median(hata)), 1) if hata else None}
    return ozet


def kismi_bitir(secim, sira):
    """--kismi: kullanıcı 'taradığın yerde dur' dedi (2026-11-03). Yarım kalan dizide yalnız
    panoraması diskte olan (= daha önce taranmış) ardışık kareler işlenir, 'kismi' işaretiyle
    kaydedilir; yeni indirme yapılmaz. Kalan kareler sonra --devam ile taranabilir."""
    for dizi in sira:
        if os.path.exists(os.path.join(DIZI_KLASOR, f"{dizi}.json")):
            continue
        kimlikler = []
        for g in secim[dizi]:                           # indirme sırayla yapıldı: diskteki önek
            if not os.path.exists(os.path.join(GECICI, f"{g}.jpg")):
                break
            kimlikler.append(g)
        if not kimlikler:
            return
        print(f"  kısmi: {dizi} {len(kimlikler)}/{len(secim[dizi])} kare (diskte olanlar)", flush=True)
        r = dizi_isle(dizi, kimlikler, ch.Sam3Tespit(), ch.Yerel(LON0, LAT0))
        r["kismi"], r["kalan_kare"] = True, secim[dizi][len(kimlikler):]
        with open(os.path.join(DIZI_KLASOR, f"{dizi}.json"), "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False)
        return


def main():
    limit = next((int(a.split("=", 1)[1]) for a in sys.argv if a.startswith("--limit-dizi=")), None)
    os.makedirs(DIZI_KLASOR, exist_ok=True)
    secim = kare_sec()
    sira = sorted(secim, key=lambda d: -len(secim[d]))[:limit]
    if "--kismi" in sys.argv:
        kismi_bitir(secim, sira)
        sira = [d for d in sira if os.path.exists(os.path.join(DIZI_KLASOR, f"{d}.json"))]
    yerel = ch.Yerel(LON0, LAT0)
    tespit = None
    t0, toplam_kare = time.time(), 0
    for i, dizi in enumerate(sira, 1):
        yol = os.path.join(DIZI_KLASOR, f"{dizi}.json")
        if os.path.exists(yol):
            continue
        if tespit is None:
            tespit = ch.Sam3Tespit()
        s = time.time()
        r = dizi_isle(dizi, secim[dizi], tespit, yerel)
        with open(yol, "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False)
        toplam_kare += r["kare"]
        print(f"  dizi {i}/{len(sira)} {dizi}: {r['kare']} kare, "
              f"{dict(Counter(n['sinif'] for n in r['nesneler']))} · {time.time() - s:.0f} sn "
              f"· toplam {toplam_kare} kare, {(time.time() - t0) / 3600:.1f} sa", flush=True)

    diziler = []
    for d in sira:
        yol = os.path.join(DIZI_KLASOR, f"{d}.json")
        if os.path.exists(yol):
            with open(yol, encoding="utf-8") as f:
                diziler.append(json.load(f))
    nesneler, yerel = ilce_birlestir(diziler)
    guzergah = [p for d in diziler for p in d["guzergah"]]
    kiyas = envanter_kiyas(nesneler, guzergah, yerel)
    ozellikler = []
    for n in nesneler:
        p = {k: v for k, v in n.items() if k not in ("x", "y", "lon", "lat")}
        if n["sinif"] == "tabela" and p.get("alan_m2"):
            p["boyut_dogrulama"] = "dogrulanmadi"
        ozellikler.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [n["lon"], n["lat"]]},
                           "properties": p})
    with open(os.path.join(KLASOR, "nesneler.geojson"), "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": ozellikler}, f, ensure_ascii=False)
    ozet = {"dizi": len(diziler), "kare": sum(d["kare"] for d in diziler),
            "nesne": dict(Counter(n["sinif"] for n in nesneler)), "envanter_kiyas": kiyas}
    with open(os.path.join(KLASOR, "ozet.json"), "w", encoding="utf-8") as f:
        json.dump(ozet, f, ensure_ascii=False, indent=1)
    print(json.dumps(ozet, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
