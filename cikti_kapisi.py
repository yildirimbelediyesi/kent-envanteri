# -*- coding: utf-8 -*-
#
# ÇIKTI KAPISI (2026-11-25, Opus mimari kararı) — PostGIS'e yazmadan ve Excel/GPKG üretmeden ÖNCE çalışır.
# Kapı kapalıysa HİÇBİR çıktı yazılmaz (önceki PostGIS/Excel/GPKG korunur), çıkış kodu 2, rapor kapi_rapor.json.
#   1. Regresyon seti: ad_duzeltme_test.py — tek test kalsa kapı kapanır (geçersiz kılınamaz; test yanlışsa
#      testi düzelt — ad_duzeltme_testi.json'daki değişiklik görünür ve gerekçelidir).
#   2. Öz denetim: envanter_kontrol.py — FAIL varsa kapı kapanır.
#   3. Sayı koruma: toplam dükkân / kova / her tür, calisma_gecmisi.json'daki son YAYIMLANAN çalıştırmaya göre
#      açıklamasız düşerse kapanır. Açıklama = o zamandan beri eklenen sil / birleştirme / dükkân-dışı tür
#      kararları (karar_deposu.sayac). Eşik: max(3, min(20, %3)) kayıt. Bilinçli büyük değişiklik:
#      --kapi-gec="neden" (yalnız 3. adımı geçer; neden geçmişe yazılır).
#      3b (2026-11-25): yan dükkân kaybı / kesik komşu ad adayı (envanter_kontrol D14/D15, yan_dukkan.py) son
#      yayımlanan çalıştırmada yoksa YENİ sayılır ve kapı kapanır (aynı --kapi-gec ile geçilir).
#   Boş girdi (2026-12-01, A2-3): regresyon kümesi 0/0, yayımlanacak dükkân 0 ya da envanter_kontrol sonucu
#      PASS/WARN dışı ise kapı KAPALI (belirsiz = açık değil). --kapi-gec bunları geçmez; boş neden ("--kapi-gec=")
#      bayrak yok sayılır (kapi_gec_nedeni). sayi=False yalnız sayi_kapali_neden ile (yoksa ValueError).
#      Testler: tests/kapi_bos_test.py
#   EK KAYITLAR (2026-12-03, Opus): ek_kayitlar.json (ek_kayit.py) hattın üretmediği yayın kayıtlarıdır.
#      3a. ek bütünlüğü (--kapi-gec ve sayi=False GEÇMEZ): dosya geçersiz | etkin ek kayıt yayında da değil
#          birleşmiş de değil (KAYIP) | 'inceleme' kaydı 'Yüksek' yayımlanıyor | tabandaki ek kimliği dosyadan
#          silinmiş (kaldırmak = durum 'kaldirildi' + kaldirma{neden, zaman, kim}) -> engel.
#      3. adımda düşüş açıklaması ayrıştırılır: karar (sil/birleştirme/dükkân-dışı) + ek birleşen + ek kaldırılan
#          (tür bazında) + açıklanmayan. Eşikler DEĞİŞMEDİ.
#      Anahtar sınıflaması (bilgi): yayin_anahtar.json (son yayımın anahtarları) ile korunan / yeni / bilinçli
#          silinen (karar) / ek birleşen / ad değişen (aynı kırpıntı) / açıklanmayan kayıp listelenir.
#   python envanter_cikti.py --kuru      kapıyı çalıştır, hiçbir şey yazma (0: açık, 2: kapalı)
import datetime
import json
import math
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dukkan_oku as d  # noqa: E402

GECMIS = "calisma_gecmisi.json"
RAPOR = "kapi_rapor.json"
ANAHTAR = "yayin_anahtar.json"      # son yayımlanan dükkân/kova anahtarları (kaydet yazar; sınıflama için)


def esik(onceki):
    return max(3, min(20, math.ceil(0.03 * onceki)))


def _gecmis():
    g = d._oku_json(os.path.join(d.KLASOR, GECMIS))
    return g.get("calismalar", []) if g else []


def ozet(dukkan, kova):
    import karar_deposu as kd
    return {"dukkan": len(dukkan), "kova": len(kova), "tur": dict(Counter(r["tur"] for r in dukkan if r.get("tur"))),
            "karar": kd.sayac()}


def ek_aciklama(simdi_ek, onceki, ek_bilgi):
    """Tabanda yayımlanmış olup şimdi 'birlesti' / 'kaldirildi' olan ek kayıtlar -> düşüş açıklaması.
    -> {"dukkan": {"birlesti": n, "kaldirildi": n}, "kova": {...}, "tur": {"birlesti": {tur: n}, "kaldirildi": {tur: n}}}
    Tabanda ek alanı yoksa (ek_kayitlar.json öncesi yayım) dosyadaki tüm kimlikler tabanda yayımlanmış sayılır."""
    out = {"dukkan": {"birlesti": 0, "kaldirildi": 0}, "kova": {"birlesti": 0, "kaldirildi": 0},
           "tur": {"birlesti": {}, "kaldirildi": {}}}
    if not ek_bilgi:
        return out
    once = set((onceki or {}).get("ek", {}).get("yayinda", [])) if (onceki or {}).get("ek") is not None else set(ek_bilgi)
    for k, b in ek_bilgi.items():
        if k in once and b["durum"] in ("birlesti", "kaldirildi"):
            out[b["varlik"]][b["durum"]] += 1
            if b["varlik"] == "dukkan":
                t = b.get("tur") or "belirsiz"
                out["tur"][b["durum"]][t] = out["tur"][b["durum"]].get(t, 0) + 1
    return out


def sayi_denetle(simdi, onceki, ek=None):
    """-> (engel listesi, bilgi listesi). onceki None ise (ilk çalıştırma) engel yok.
    ek: ek_aciklama() çıktısı (verilmezse ek açıklaması 0). Eşikler değişmez; açıklama kalemleri ayrı yazılır."""
    if not onceki:
        return [], ["geçmiş yok: bu çalıştırma taban olur"]
    ka, kb = onceki.get("karar", {}), simdi["karar"]
    ac = sum(max(0, kb.get(x, 0) - ka.get(x, 0)) for x in ("sil", "birlestir_kirp", "tur_dukkan_degil"))
    ac_kova = max(0, kb.get("kova_sil", 0) - ka.get("kova_sil", 0))
    ek = ek or {"dukkan": {}, "kova": {}, "tur": {}}
    ed, ekv = ek.get("dukkan", {}), ek.get("kova", {})
    engel, bilgi = [], [f"açıklama (yeni sil/birleştirme/dükkân-dışı kararı): dükkân {ac} · kova {ac_kova}"]
    if any(ed.values()) or any(ekv.values()):
        bilgi.append(f"açıklama (ek kayıt): dükkân birleşen {ed.get('birlesti', 0)} · kaldırılan {ed.get('kaldirildi', 0)}"
                     f" | kova birleşen {ekv.get('birlesti', 0)} · kaldırılan {ekv.get('kaldirildi', 0)}")

    def bak(ad, once, sim, karar, ek_b=0, ek_k=0):
        dus = once - sim
        acik = karar + ek_b + ek_k
        if dus > 0 and dus - acik > esik(once):
            engel.append(f"{ad}: {once} -> {sim} (düşüş {dus}; açıklanan {acik} = karar {karar} + ek birleşen {ek_b}"
                         f" + ek kaldırılan {ek_k}; açıklanmayan {dus - acik}, eşik {esik(once)})")
        elif sim - once > esik(once):
            bilgi.append(f"{ad}: {once} -> {sim} (artış {sim - once}; beklenmiyorsa bakın)")
        elif sim != once:
            bilgi.append(f"{ad}: {once} -> {sim}" + (f" (ek birleşen {ek_b}, ek kaldırılan {ek_k})" if ek_b or ek_k else ""))
    bak("dükkân toplam", onceki["dukkan"], simdi["dukkan"], ac, ed.get("birlesti", 0), ed.get("kaldirildi", 0))
    bak("kova toplam", onceki["kova"], simdi["kova"], ac_kova, ekv.get("birlesti", 0), ekv.get("kaldirildi", 0))
    # türler arası kayma: tür değişikliği bir türü düşürür (açıklama: aynı karar sayısı + O TÜRDEN ek birleşen/kaldırılan)
    for t in sorted(set(onceki.get("tur", {})) | set(simdi["tur"])):
        et = ek.get("tur") or {}
        bak(f"tür {t}", onceki.get("tur", {}).get(t, 0), simdi["tur"].get(t, 0), ac,
            (et.get("birlesti") or {}).get(t, 0), (et.get("kaldirildi") or {}).get(t, 0))
    # 2026-11-25 (Opus) yan dükkân kaybı (D14/D15): son yayımlanan çalıştırmada OLMAYAN aday grubu = yeni kayıp
    # şüphesi -> kapı kapanır (eski birikim geçer; Mapillary'ye bakıp karar_deposu ile düzelt ya da --kapi-gec).
    if "yan_dukkan" in simdi:
        if "yan_dukkan" not in onceki:
            bilgi.append(f"yan dükkân adayı {len(simdi['yan_dukkan'])}: tabanda alan yok, bu çalıştırma taban olur")
        else:
            eski = {k for g in onceki["yan_dukkan"] for k in g["anahtar"]}
            yeni = [g for g in simdi["yan_dukkan"] if not set(g["anahtar"]) & eski]
            if yeni:
                engel.append(f"yeni yan dükkân kaybı/kesik ad adayı {len(yeni)} (dukkan_supheli.json kayip_aday/"
                             f"kesik_komsu): " + "; ".join(g["ad"] for g in yeni[:10]))
            elif len(simdi["yan_dukkan"]) != len(onceki["yan_dukkan"]):
                bilgi.append(f"yan dükkân adayı: {len(onceki['yan_dukkan'])} -> {len(simdi['yan_dukkan'])}")
    return engel, bilgi


def yan_ozet(kayip, kesik):
    """D14/D15 sonucunu geçmişe yazılacak biçime indir: [{ad, anahtar:[...]}] (grup = tüm üye okuma anahtarları)."""
    if kayip is None:
        return None
    return ([{"ad": a["ad"], "anahtar": sorted([a["anahtar"]] + a.get("ayni_ad_anahtar", []))} for a in kayip]
            + [{"ad": f"{k['ad']} <- {k['tam_okuma']}", "anahtar": ["kesik:" + k["anahtar"]]} for k in kesik or []])


def ek_denetle(dukkan, kova, onceki):
    """3a. EK BÜTÜNLÜĞÜ -> (engel, bilgi, sonuc, ozet). --kapi-gec / sayi=False bunu GEÇMEZ."""
    import ek_kayit
    veri, hata = ek_kayit.oku()
    engel, bilgi = [], []
    onceki_ek = (onceki or {}).get("ek") or {}
    taban_id = {k for v in onceki_ek.values() for k in v}
    if hata:
        engel.append(f"ek_kayitlar.json geçersiz ({len(hata)}): " + "; ".join(hata[:5]))
        return engel, bilgi, {}, None
    if veri is None:
        if taban_id:
            engel.append(f"ek_kayitlar.json YOK ama son yayımda {len(taban_id)} ek kayıt vardı (dosya silinmiş/taşınmış)")
        return engel, bilgi, {}, None
    sonuc, yuksek = ek_kayit.siniflandir(dukkan, kova, veri)
    kayip = sorted(k for k, b in sonuc.items() if b["durum"] == "kayip")
    if kayip:
        engel.append(f"ek kayıt KAYBI {len(kayip)} (yayında yok, birleşmedi, kaldırılmadı): " + ", ".join(kayip[:10]))
    if yuksek:
        engel.append(f"'inceleme' durumundaki ek kayıt 'Yüksek' güvenle yayımlanıyor {len(yuksek)}: " + ", ".join(yuksek[:10]))
    silinen = sorted(taban_id - set(sonuc))
    if silinen:
        engel.append(f"ek kimliği dosyadan silinmiş {len(silinen)} (kaldırmak = durum 'kaldirildi' + kaldirma): "
                     + ", ".join(silinen[:10]))
    oz = ek_kayit.ozet(sonuc)
    say = {k: len(v) for k, v in oz.items()}
    bilgi.append(f"ek kayıt: {say} (dosya {len(sonuc)}; doğrulandı "
                 f"{sum(1 for e in veri['kayitlar'] if e['durum'] == 'dogrulandi')}, inceleme "
                 f"{sum(1 for e in veri['kayitlar'] if e['durum'] == 'inceleme')})")
    if onceki is not None and "ek" in onceki:
        yeni = sorted(set(oz.get("yayinda", [])) - set(onceki_ek.get("yayinda", [])))
        if yeni:
            bilgi.append(f"beklenen yeni ek kayıt {len(yeni)}: " + ", ".join(yeni[:10]))
    elif onceki is not None:
        bilgi.append("tabanda ek bilgisi yok (ek_kayitlar.json öncesi yayım): dosyadaki kayıtlar tabanda yayımlanmış sayıldı")
    for k in oz.get("birlesti", []):
        bilgi.append(f"ek {k} dedup ile birleşti -> {sonuc[k]['hedef']}")
    celisen = [e["ek_id"] for e in veri["kayitlar"] if e["durum"] != "kaldirildi"
               and any((v or {}).get("sil") for v in ((e.get("eslesme") or {}).get("eski_karar") or {}).values())]
    if celisen:
        bilgi.append(f"eski göz 'sil' kararıyla çelişen ek kayıt {len(celisen)} (bilinçli; ek_kayitlar.json eslesme.eski_karar)")
    return engel, bilgi, sonuc, oz


def anahtar_siniflama(dukkan, kova, ek_sonuc=None):
    """Bilgi amaçlı: son yayımın anahtarlarına (yayin_anahtar.json) göre korunan / yeni / kaybolan kayıtların nedeni.
    -> (ozet dict | None, bilgi listesi). Kapıyı KAPATMAZ (sayı kapısı ve 3a ayrıca çalışır)."""
    eski = d._oku_json(os.path.join(d.KLASOR, ANAHTAR)) if os.path.isfile(os.path.join(d.KLASOR, ANAHTAR)) else None
    if not eski:
        return None, ["anahtar sınıflaması: yayin_anahtar.json yok (ilk kayıtta oluşur)"]
    K = d._oku_json(os.path.join(d.KLASOR, "claude_karar.json")) or {}
    T = d._oku_json(os.path.join(d.KLASOR, "claude_tur.json")) or {}
    KV = d._oku_json(os.path.join(d.KLASOR, "kova_karar.json")) or {}
    birlesen = {k for g in K.get("__birlestir__", []) for k in g} if isinstance(K.get("__birlestir__"), list) else set()
    ek_hedef = {}
    try:
        import ek_kayit
        veri, hata = ek_kayit.oku()
        for e in (veri or {}).get("kayitlar", []) if not hata else []:
            ek_hedef[(e["varlik"], ek_kayit.anahtar(e["varlik"], e["kayit"]))] = (ek_sonuc or {}).get(e["ek_id"], {}).get("durum")
    except Exception:
        pass
    out, bilgi = {}, []
    for v, satir in (("dukkan", dukkan), ("kova", kova)):
        simdi = {f"{r.get('kirp') or ''}|{r.get('ad') or ''}" if v == "dukkan" else (r.get("kirp") or "") for r in satir}
        once = set(eski.get(v, []))
        kirp_simdi = {a.split("|")[0] for a in simdi}
        sinif = {"korunan": len(once & simdi), "yeni": len(simdi - once), "karar_silindi": [], "ek_birlesti": [],
                 "ek_kaldirildi": [], "ad_degisti": [], "aciklanmayan": []}
        for a in sorted(once - simdi):
            kirp = a.split("|")[0]
            ed = ek_hedef.get((v, a))
            if ed in ("birlesti", "kaldirildi"):
                sinif["ek_" + ed].append(a)
            elif v == "dukkan" and ((K.get(a) or {}).get("sil") or kirp in birlesen
                                    or _dukkan_degil((T.get(a) or {}).get("tur") if isinstance(T.get(a), dict) else None)):
                sinif["karar_silindi"].append(a)
            elif v == "kova" and (KV.get(a) or {}).get("sil"):
                sinif["karar_silindi"].append(a)
            elif kirp in kirp_simdi:
                sinif["ad_degisti"].append(a)
            else:
                sinif["aciklanmayan"].append(a)
        out[v] = {k: (len(x) if isinstance(x, list) else x) for k, x in sinif.items()}
        out[v]["aciklanmayan_ornek"] = sinif["aciklanmayan"][:20]
        bilgi.append(f"anahtar sınıflaması {v}: korunan {sinif['korunan']} · yeni {sinif['yeni']} · bilinçli silinen "
                     f"(karar) {len(sinif['karar_silindi'])} · ek birleşen {len(sinif['ek_birlesti'])} · ek kaldırılan "
                     f"{len(sinif['ek_kaldirildi'])} · ad değişen {len(sinif['ad_degisti'])} · AÇIKLANMAYAN KAYIP "
                     f"{len(sinif['aciklanmayan'])}" + (f" ({'; '.join(sinif['aciklanmayan'][:5])})"
                                                         if sinif["aciklanmayan"] else ""))
    return out, bilgi


def _dukkan_degil(tur):
    import isletme_hat as h
    return bool(tur) and tur in h.DUKKAN_DEGIL and tur != "kamu"


def kapi_gec_nedeni(argv=None):
    """--kapi-gec="neden" bayrağı (2026-12-01, A2-1 belgelendi):
    - YALNIZ 3. adımı (sayı koruma + 3b yan dükkân) geçer; regresyon (1), öz denetim FAIL (2) ve boş girdi
      engellerini GEÇMEZ.
    - Neden metni zorunlu: boş ya da yalnız boşluk ise bayrak YOK sayılır (kapı kapalı kalır).
    - Kullanılırsa kapi_rapor.json 'kapi_gec' alanına ve (kaydet ile) calisma_gecmisi.json'a yazılır.
    - Kaynak: sys.argv (envanter_cikti.py / postgis_aktar.py komut satırı); argv verilirse o kullanılır."""
    gec = next((a.split("=", 1)[1] for a in (sys.argv if argv is None else argv) if a.startswith("--kapi-gec=")), None)
    return gec.strip() if gec and gec.strip() else None


def denetle(dukkan, kova, hat_dukkan=None, sayi=True, sayi_kapali_neden=None):
    """dukkan/kova: yayımlanacak kayıtlar (PostGIS'ten okunmuş olabilir). hat_dukkan: regresyon testinin ölçtüğü hat
    kayıtları (envanter_cikti.kayitlar; verilmezse dukkan). -> (acik, rapor)
    2026-12-01 (A2-2/A2-3):
    - Boş girdi KAPALI: regresyon kümesi boş (0/0 = belirsiz, geçti sayılmaz) ya da yayımlanacak dükkân 0 ise engel.
    - envanter_kontrol PASS/WARN dışında bir şey döndürürse (None vb.) engel (yalnız tam "FAIL" değil).
    - sayi=False (sayı denetimini kapatma) yalnız açık gerekçeyle: sayi_kapali_neden boşsa ValueError; gerekçe
      rapora ('sayi_kapali') ve bilgiye yazılır, sessizce düşmez.
    - yan dükkân denetimi çalışmadıysa (SON_YAN boş) bilgiye yazılır."""
    if not sayi and not (isinstance(sayi_kapali_neden, str) and sayi_kapali_neden.strip()):
        raise ValueError("denetle(sayi=False) açık gerekçe ister: sayi_kapali_neden='...'")
    import ad_duzeltme_test as adt
    import envanter_kontrol as ek
    rapor = {"zaman": datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"), "engel": [], "bilgi": []}
    if not dukkan:
        rapor["engel"].append("boş girdi: yayımlanacak dükkân 0 (kapı boş girdide açılmaz)")
    print("\n=== ÇIKTI KAPISI 1/3: regresyon seti (ad_duzeltme_test) ===")
    gecen, toplam = adt.olc(hat_dukkan if hat_dukkan is not None else dukkan)
    if not toplam:
        rapor["engel"].append("regresyon kümesi boş (0/0): sonuç belirsiz, geçti sayılmaz")
    elif gecen != toplam:
        rapor["engel"].append(f"regresyon testi {gecen}/{toplam}: kalan testler yukarıda (KALDI)")
    print("\n=== ÇIKTI KAPISI 2/3: öz denetim (envanter_kontrol) ===")
    genel = ek.main()
    if genel == "FAIL":
        rapor["engel"].append("envanter_kontrol FAIL (denetim.json)")
    elif genel not in ("PASS", "WARN"):
        rapor["engel"].append(f"envanter_kontrol sonucu belirsiz ({genel!r}): geçti sayılmaz")
    simdi = ozet(dukkan, kova)
    yo = yan_ozet(ek.SON_YAN.get("kayip"), ek.SON_YAN.get("kesik"))
    if yo is not None:
        simdi["yan_dukkan"] = yo
    else:
        rapor["bilgi"].append("yan dükkân denetimi (D14/D15) bu çalıştırmada sonuç vermedi: 3b atlandı")
    rapor["simdi"] = simdi
    rapor["anahtar"] = {"dukkan": sorted({f"{r.get('kirp') or ''}|{r.get('ad') or ''}" for r in dukkan}),
                        "kova": sorted({r.get("kirp") or "" for r in kova})}
    g = _gecmis()
    onceki = g[-1] if g else None
    print("\n=== ÇIKTI KAPISI 3a: ek kayıt bütünlüğü (ek_kayitlar.json) ===")
    ek_engel, ek_bilgi, ek_sonuc, ek_oz = ek_denetle(dukkan, kova, onceki)
    if ek_oz is not None:
        simdi["ek"] = ek_oz
    rapor["engel"] += ek_engel                    # --kapi-gec / sayi=False GEÇMEZ
    rapor["bilgi"] += ek_bilgi
    for x in ek_bilgi + ["✗ " + x for x in ek_engel]:
        print("  ", x)
    sinif, sb = anahtar_siniflama(dukkan, kova, ek_sonuc)
    if sinif is not None:
        rapor["siniflama"] = sinif
    rapor["bilgi"] += sb
    for x in sb:
        print("  ", x)
    print("\n=== ÇIKTI KAPISI 3/3: sayı koruma (calisma_gecmisi.json) ===")
    engel, bilgi = sayi_denetle(simdi, onceki, ek_aciklama(simdi.get("ek"), onceki, ek_sonuc))
    gec = kapi_gec_nedeni()
    if engel and gec:
        bilgi.append(f"SAYI KAPISI ELLE GEÇİLDİ: {gec}")
        rapor["kapi_gec"] = gec
        engel = []
    if not sayi:
        bilgi.append(f"SAYI DENETİMİ KAPALI (çağıran gerekçesi): {sayi_kapali_neden.strip()}"
                     + (f" — bastırılan engel {len(engel)}" if engel else ""))
        rapor["sayi_kapali"] = sayi_kapali_neden.strip()
        engel = []
    rapor["engel"] += engel
    rapor["bilgi"] += bilgi
    for x in bilgi:
        print("  ", x)
    acik = not rapor["engel"]
    rapor["sonuc"] = "ACIK" if acik else "KAPALI"
    d._yaz_json(os.path.join(d.KLASOR, RAPOR), {k: v for k, v in rapor.items() if k != "anahtar"})
    if acik:
        print(f"KAPI AÇIK: dükkân {simdi['dukkan']} · kova {simdi['kova']}")
    else:
        print("KAPI KAPALI — çıktı YAZILMADI, önceki PostGIS/Excel/GPKG korundu:")
        for x in rapor["engel"]:
            print("   ✗", x)
        print(f"   rapor: {os.path.join(d.KLASOR, RAPOR)}")
    return acik, rapor


def kaydet(rapor, mod):
    """Başarıyla yayımlanan çalıştırmayı geçmişe ekle (sonraki çalıştırmanın tabanı)."""
    yol = os.path.join(d.KLASOR, GECMIS)
    g = d._oku_json(yol) or {"_aciklama": "Yayımlanan her envanter çalıştırmasının sayıları (cikti_kapisi.py). "
                                          "Son giriş = sayı kapısının tabanı. Elle silmeyin."}
    s = dict(rapor["simdi"], zaman=rapor["zaman"], mod=mod)
    if rapor.get("kapi_gec"):
        s["kapi_gec"] = rapor["kapi_gec"]
    g.setdefault("calismalar", []).append(s)
    d._yaz_json(yol, g)
    an = rapor.get("anahtar")
    if an:                                   # 2026-12-03: son yayımın anahtarları (sınıflama tabanı; yalnız bilgi)
        d._yaz_json(os.path.join(d.KLASOR, ANAHTAR), dict(an, zaman=rapor["zaman"], mod=mod))
