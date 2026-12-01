# -*- coding: utf-8 -*-
#
# DÜKKÂN TEKİLLEŞTİRME (2026-11-25, dukkan_oku.py'den ayrıldı): okunan dükkânları tek kayda indirir
# (kümeleme, doğrulanmış ad bölme, __birlestir__/__ayri__ kararları, parça/kesik birleşmesi, mükerrer ve bayrak
# denetimi) ve dukkanlar.geojson + dukkan_supheli.json yazar.
# ÖNEMLİ: yollar ve yardımcılar `import dukkan_oku as _o` ile ÇAĞRI ANINDA `_o.X` olarak okunur
# (`from dukkan_oku import KLASOR` YASAK): testler ve araçlar d.KLASOR / d.OKUMA_YOL / d._yaz_json'u çalışma
# anında değiştirir (monkeypatch), taşınan kod bunu görmeli. Ad kuralları dukkan_ad.py'den gelir.
# Çalıştırma: python dukkan_oku.py tekil  (dukkan_oku.tekil bu modüldeki tekil'e yönlenir)
import difflib
import json
import os

import dukkan_oku as _o
from dukkan_ad import *  # noqa: F401,F403
from dukkan_ad import _ayni, _ayni_kesin, _ayri_etiket, _ayri_mi, _dukkan_degil, _marka, _norm  # noqa: F401


def tekil():
    """Okunan dükkânları tek kayda indir: aynı yerde aynı ad bir kez; 30 m içinde aynı ad -> tek dükkân."""
    yer, okuma = _o._oku_json(_o.YER_YOL), _o._oku_json(_o.OKUMA_YOL)
    karar = _o._oku_json(os.path.join(_o.KLASOR, "claude_karar.json"))   # Claude gözle kontrol: {kirp|ad: sil / ad}
    mahalle_ad = {" ".join(t for t in _norm(a) if t not in ("mahallesi", "mahellesi", "mehallesi"))   # yalnız
                  for a, _ in _o.ilce_ayar.sinir()[1]}                                                     # mahalle adı
    goz = _o._oku_json(os.path.join(_o.KLASOR, "claude_tur.json"))   # Claude geniş görüntü kararı (ad düzeltmesi burada)
    kayit, elenen = [], []
    AYRI = _ayri_etiket(karar)       # açık "ayrı dükkân" kararları: bu kümeler hiçbir otomatik adımda birleşmez
    for k, o in okuma.items():
        y = yer.get(o.get("yer") or "")
        if not y:
            continue
        for d in o["dukkanlar"]:
            kr = karar.get(k + "|" + (d["ad"] or d["metin"]))
            if not kr and FIYAT.search(d["ad"] or ""):         # karar, fiyatı temizlenmiş adla da yazılmış olabilir
                kr = karar.get(k + "|" + FIYAT.sub("", d["ad"]).strip(" -·"))
            if FIYAT.search(d["ad"] or ""):                # "OTO EKSPERTİZ 3.500₺": fiyat adın parçası değil
                d = {**d, "ad": FIYAT.sub("", d["ad"]).strip(" -·")}
            if kr and kr.get("sil"):
                continue
            # 2026-11-23 onay = ADI Claude yazdı (claude_ek ekleme ya da karar "ad" düzeltmesi). Karar "dogru"
            # dükkânın var olduğunu onaylar, okunan adın tam olduğunu değil ("ZLAR", "KURU") -> onay sayılmaz.
            onay = bool(d.get("claude_ek")) or bool(kr and kr.get("ad"))
            if kr and kr.get("ad"):
                d = {**d, "ad": kr["ad"], "metin": kr["ad"], "kesik": False}
            ad = " ".join(_norm(d["ad"] or d["metin"]))
            # 2026-11-24 (Opus) KÖK NEDEN: kısa/yarım Qwen okumaları ("YILDIRIM", "ERIKLI") yumuşak kurallarla (mahalle
            # adı, <3 harf, yalnız GENEL, marka) eleniyordu ve iz kalmıyordu. Şimdi: (a) adı Claude yazdıysa (onay)
            # yumuşak kurallar uygulanmaz — gözle görülen tabela kurala üstündür ("YILDIRIM" gerçekten tabela olabilir);
            # (b) onaysız okuma yine envantere GİRMEZ ama kırpıntısı hiçbir dükkâna kanıt olmazsa şüpheli kuyruğuna
            # (dukkan_supheli.json) yazılır. Sert kurallar (ilan, konut, trafik, menü) her durumda eler.
            yumusak = ("kisa" if len(ad) < 3 else "genel" if set(ad.split()) <= GENEL else
                       "mahalle_adi" if (ad in mahalle_ad or ad.replace(" ", "") in mahalle_ad) else
                       "urun_marka" if _marka(ad, urun_ok=onay and len(ad.split()) >= 3) else None)
            if len(ad.replace(" ", "")) < 2 or (yumusak == "urun_marka" and onay):   # Claude adı da marka olamaz
                continue
            if _dukkan_degil(ad, d["metin"] or "", urun_ok=onay and len(ad.split()) >= 3) and yumusak != "urun_marka":
                continue
            if yumusak and not onay:
                elenen.append({"kirp": k, "okuma": d["ad"] or d["metin"], "neden": yumusak, "yer": o["yer"],
                               "lat": y["lat"], "lon": y["lon"], "claude": "dogru" if kr else None})
                continue
            kayit.append({"ad": d["ad"] or d["metin"], "anahtar": ad, "metin": d["metin"], "kesik": d["kesik"],
                          "lat": y["lat"], "lon": y["lon"], "yer": o["yer"], "kirp": k, "onay": onay,
                          "ayri": set(AYRI.get(k, ()))})
    # kümeleme (union-find): 50 m içinde aynı/kesik ad -> tek dükkân (zincir halinde de birleşir)
    ana = list(range(len(kayit)))

    def bul(i):
        while ana[i] != i:
            ana[i] = ana[ana[i]]
            i = ana[i]
        return i
    for i, a in enumerate(kayit):
        for j in range(i + 1, len(kayit)):
            b = kayit[j]
            if abs(a["lat"] - b["lat"]) < 0.0006 and _o._m((a["lat"], a["lon"]), (b["lat"], b["lon"])) <= _o.TEKIL_M                     and _ayni(a["anahtar"], b["anahtar"]) and not _ayri_mi(a["ayri"], b["ayri"]):
                ana[bul(i)] = bul(j)
    gruplar = {}
    for i, r in enumerate(kayit):
        gruplar.setdefault(bul(i), []).append(r)
    # 2026-11-23 KÖK NEDEN DÜZELTMESİ: zincirleme birleşme ("METRO SÜ" kesik okuması METRO SÜT ile METRO SÜRÜCÜ
    # KURSU'nu bağlıyordu) -> grupta adı açıkça farklı DOĞRULANMIŞ dükkânlar varsa grup bölünür; doğrulanmamış
    # okumalar en benzer doğrulanmış alt gruba katılır.
    bolunmus = []
    for g in gruplar.values():
        V = [r for r in g if r["onay"]]
        alt = []
        for v in V:
            hit = [a for a in alt if any(_ayni_kesin(v["anahtar"], w["anahtar"]) for w in a)
                   and not any(_ayri_mi(v["ayri"], w["ayri"]) for w in a)]
            for a in hit[1:]:                              # __ayri__: iki alt grup birbirine ayrı ise köprülenmez
                if any(_ayri_mi(x["ayri"], w["ayri"]) for x in hit[0] for w in a):
                    hit.remove(a)
            for a in hit[1:]:
                hit[0].extend(a)
                alt.remove(a)
            (hit[0].append(v) if hit else alt.append([v]))
        if not alt and not any(_ayri_mi(x["ayri"], z["ayri"]) for x in g for z in g):
            bolunmus.append(g)
            continue
        # doğrulanmamış okuma: doğrulanmış bir ada (sıkı ya da >=0.6 yazım benzerliği) uyuyorsa ona katılır;
        # hiçbirine uymuyorsa ("METRO SÜRÜCÜ KURSU" ~ doğrulanmış "METRO SÜT") ayrı dükkân olarak kalır
        artan = []
        for r in g:
            if r["onay"]:
                continue
            alt_tum = alt
            alt = [a for a in alt_tum if not any(_ayri_mi(r["ayri"], w["ayri"]) for w in a)]   # __ayri__
            puan = [(max(difflib.SequenceMatcher(None, r["anahtar"], w["anahtar"]).ratio() for w in a), a)
                    for a in alt if any(_ayni_kesin(r["anahtar"], w["anahtar"]) for w in a)
                    or max(difflib.SequenceMatcher(None, r["anahtar"], w["anahtar"]).ratio() for w in a) >= 0.6]
            # kısa / genel / doğrudan benzer okuma ("AKY", "YATAK", "KOPERATİF") ayrı dükkân sayılmaz
            ayirt = [t for t in r["anahtar"].split() if t not in SEKTOR and t not in GENEL and len(t) >= 3]
            if not puan and (len(r["anahtar"].replace(" ", "")) < 7 or not ayirt
                             or any(_ayni(r["anahtar"], w["anahtar"]) for a in alt for w in a)):
                puan = [(max(difflib.SequenceMatcher(None, r["anahtar"], w["anahtar"]).ratio() for w in a), a)
                        for a in alt]
            (max(puan, key=lambda t: t[0])[1].append(r) if puan else artan.append(r))
            alt = alt_tum
        bolunmus.extend(alt)
        while artan:                                  # artanlar kendi aralarında (_ayni) kümelenir
            k0 = [artan.pop(0)]
            for r in list(artan):
                if any(_ayni(r["anahtar"], x["anahtar"]) for x in k0) \
                        and not any(_ayri_mi(r["ayri"], x["ayri"]) for x in k0):
                    k0.append(r)
                    artan.remove(r)
            bolunmus.append(k0)
    birlesik = []
    for g in bolunmus:
        # temsilci ad: Claude'un doğruladığı adlar içinden kesik olmayan en uzun (en bilgili) ad; doğrulanmış yoksa
        # eskisi gibi en uzun okuma. (Oy sayısı kullanılmaz: kısa genel okumalar — "ECZANE" — öne geçiyordu.)
        en = max(g, key=lambda r: (r["onay"], not r["kesik"], len(r["anahtar"]), r["kirp"]))
        if en["onay"]:   # doğrulanmış kısa adı kelime kelime içeren daha uzun okuma ("LİNA" -> "LİNA DİZAYN MOBİLYA")
            tam = [r for r in g if not r["onay"] and len(r["anahtar"]) > len(en["anahtar"])
                   and all(any(w == t or w.startswith(t) for w in r["anahtar"].split())
                           for t in en["anahtar"].split())]                     # "PANTER AY" -> "PANTER AYAKKABI"
            if tam:
                en = max(tam, key=lambda r: len(r["anahtar"]))
        en = {**en, "kanit": sorted({r["kirp"] for r in g}), "_okumalar": sorted({r["anahtar"] for r in g}),
              "ayri": set().union(*(r["ayri"] for r in g))}
        en["lat"] = sum(r["lat"] for r in g) / len(g)                                   # konum: kanıtların ortası
        en["lon"] = sum(r["lon"] for r in g) / len(g)
        birlesik.append(en)
    # Claude gözle kontrolü: uzaktan görülen aynı dükkân (>50 m ayrık konum) -> tek kayıt
    for grup in karar.get("__birlestir__", []):
        G = set(grup)
        uyan = [b for b in birlesik if G & set(b["kanit"])]
        if len(uyan) < 2:
            continue
        en = max(uyan, key=lambda r: (not r["kesik"], len(r["kanit"]), len(r["anahtar"])))   # en çok kanıtlı ad
        # 2026-11-23: liste KIRPINTI adı tutar; aynı kırpıntıda başka dükkân tabelası da olabilir ("SALON İPEK" ->
        # "Akyüzler Mobilya" yutuluyordu) -> yalnız adı uyan kayıtlar birleşir
        def _uyar(b):        # aynı dükkânın farklı yazımı: benzer ad ya da ortak uzun kelime ("PERFORMANS", "SÜRÜCÜ")
            ortak = {t for t in b["anahtar"].split() if len(t) >= 5 and t not in GENEL} & set(en["anahtar"].split())
            return (_ayni(b["anahtar"], en["anahtar"]) or bool(ortak)
                    or difflib.SequenceMatcher(None, b["anahtar"], en["anahtar"]).ratio() >= 0.6)
        uyan = [b for b in uyan if b is en or _uyar(b)]
        for b in uyan:
            if b is not en:
                if os.getenv("TEKIL_IZ") and b.get("onay"): print("IZ birlestir:", b["ad"], "->", en["ad"])
                en["kanit"] = sorted(set(en["kanit"]) | set(b["kanit"]))
                en["_okumalar"] = sorted(set(en["_okumalar"]) | set(b["_okumalar"]))
                en["ayri"] = en["ayri"] | b["ayri"]
                birlesik.remove(b)
    # ayırt edici kelimesi olmayan parça ("OTOMOTİV", "UN SALONU"): 50 m içinde onu içeren tam ad varsa o dükkânın
    # kesik okumasıdır -> ayrı kayıt olmaz, kanıtı tam ada eklenir
    def _parca(x):
        # 2026-11-18: "OPTİK AY OPTİK" -> "AY" 2 harfli ama ayırt edici; >=2 harf sayılır (GÖKBERK OPTİK'e katılıyordu)
        return not [t for t in x["anahtar"].split() if len(t) >= 2 and t not in SEKTOR and t not in GENEL]
    for x in sorted([b for b in birlesik if _parca(b) and not b["onay"]], key=lambda b: len(b["anahtar"])):
        tam = [b for b in birlesik if b is not x and not _parca(b) and _o._m((b["lat"], b["lon"]), (x["lat"], x["lon"])) <= _o.TEKIL_M
               and (b["anahtar"].endswith(x["anahtar"]) or x["anahtar"].split()[-1] in b["anahtar"].split())
               and not _ayri_mi(b["ayri"], x["ayri"])]
        if tam:
            if os.getenv("TEKIL_IZ") and x.get("onay"): print("IZ parca:", x["ad"], "->", tam[0]["ad"])
            tam[0]["kanit"] = sorted(set(tam[0]["kanit"]) | set(x["kanit"]))
            tam[0]["_okumalar"] = sorted(set(tam[0]["_okumalar"]) | set(x["_okumalar"]))
            tam[0]["ayri"] = tam[0]["ayri"] | x["ayri"]
            birlesik.remove(x)
    # kesik parça (2026-11-13 çift kontrolü): 40 m içinde tam adın içinde geçen kısa ad ("Elit" ~ "ELİT ÇAMAŞIR",
    # "PetrolOfis" ~ "Petrol Ofisi") ya da çok benzer yazım ("DEKO" ~ "DEHO") -> en çok kanıtlı kayda katılır
    def _bitisik(x):
        return x["anahtar"].replace(" ", "")
    degisti = True
    while degisti:
        degisti = False
        for x in sorted(birlesik, key=lambda b: (len(b["kanit"]), len(b["anahtar"]))):
            kx = _bitisik(x)
            if len(kx) < 4:
                continue
            es = [b for b in birlesik if b is not x and abs(b["lat"] - x["lat"]) < 0.0005
                  and _o._m((b["lat"], b["lon"]), (x["lat"], x["lon"])) <= 40
                  and ((kx in _bitisik(b) and len(_bitisik(b)) > len(kx))
                       or difflib.SequenceMatcher(None, kx, _bitisik(b)).ratio() >= 0.85)]
            if x["onay"]:            # doğrulanmış ad yalnız gerçekten aynı / kesik okumasına katılır
                es = [b for b in es if _ayni_kesin(kx, _bitisik(b)) or _ayni_kesin(x["anahtar"], b["anahtar"])]
            es = [b for b in es if not _ayri_mi(x["ayri"], b["ayri"])]          # __ayri__ kararı (2026-11-25)
            if es:
                hedef = max(es, key=lambda b: (b["onay"], len(b["kanit"]), len(b["anahtar"])))
                if x["onay"] and not hedef["onay"]:      # doğrulanmamış kayıt doğrulanmış ada katılır, tersi değil
                    x, hedef = hedef, x
                if os.getenv("TEKIL_IZ") and x.get("onay"): print("IZ kesik:", x["ad"], "->", hedef["ad"])
                hedef["kanit"] = sorted(set(hedef["kanit"]) | set(x["kanit"]))
                hedef["_okumalar"] = sorted(set(hedef["_okumalar"]) | set(x["_okumalar"]))
                hedef["ayri"] = hedef["ayri"] | x["ayri"]
                birlesik.remove(x)
                degisti = True
                break
    _mukerrer_ve_bayrak(birlesik, kayit, elenen, goz)
    # 2026-11-30 (Opus): otomatik süzme katmanı (birleştirme + "dükkân mı" bandı). Varsayılan KAPALI: yalnız
    # OTOMATIK_SUZME=1 / --otomatik-suzme ve model varsa çalışır; kapalıyken listeyi değiştirmeden döndürür.
    import otomatik_suzme
    birlesik = otomatik_suzme.tekil_kancasi(birlesik, kayit, karar, goz)
    for b in birlesik:
        b.pop("ayri", None)
    with open(_o.GEOJSON_YOL, "w", encoding="utf-8") as f:
        json.dump({"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [b["lon"], b["lat"]]},
             "properties": {k: v for k, v in b.items() if k not in ("lat", "lon", "anahtar", "metin", "onay", "_okumalar")}}
            for b in birlesik]}, f, ensure_ascii=False)
    print(f"{len(kayit)} okunan dükkân -> {len(birlesik)} tekil dükkân "
          f"({len(kayit) - len(birlesik)} tekrar birleştirildi); kesik: {sum(b['kesik'] for b in birlesik)}")


def _mukerrer_ve_bayrak(birlesik, kayit, elenen, goz):
    """2026-11-24 (Opus). (1) Mükerrer önleme: Claude'un claude_tur.json ad düzeltmesi tekil'den SONRA (envanter_cikti)
    uygulanıyordu; düzeltilen ad yakındaki başka kaydın adıyla aynı olunca envanterde çift kalıyordu ("iD Bayan" ->
    "İDEAL BAYAN KUAFÖRÜ" + 30 m'deki "IDEAL"). Burada ETKİN ad (düzeltme varsa o) ile 30 m + _ayni (envanter_kontrol
    D2 ile aynı ölçüt) ya da 50 m + _ayni_kesin olan kayıtlar birleşir. Kazanan: dükkân-dışı türü olmayan, Claude
    düzeltmeli/onaylı, çok kanıtlı kayıt; kazananın kanit[0]'ı ve konumu korunur (claude_tur anahtarı bozulmasın).
    İki ayrı Claude adı yalnız sıkı benzerlikte birleşir, yoksa 'mukerrer_aday' bayrağı alır.
    (2) Şüpheli bayrağı ('supheli' listesi; teyit adımı gözle bakılmamış kaydı 'supheli' yapar):
       okuma_farki  — aynı dükkânda ayırt edici kelimesi farklı okumalar ("ÇEYZA" / "ÇEYZU")
       kismi_okuma  — biri ötekinin parçası ("ECZANE" / "ZÜMRÜTEVLER ECZANE")
       ayni_tabela  — aynı kırpıntıda benzer iki ayrı ad ("KARADENİZ OTO LASTİK" / "KANGALAN OTO LASTİK")
    (3) Şüpheli kuyruğu dukkan_supheli.json (ham okuma içerir -> yalnız iç dosya, çıktıya girmez)."""
    import isletme_hat as h

    def etkin(b):
        g = goz_bul(goz, b["kanit"], b["ad"]) or {}
        return " ".join(_norm(g.get("ad") or b["ad"])), g

    def puan(b):
        a, g = etkin(b)
        return (g.get("tur") not in h.DUKKAN_DEGIL, bool(g.get("ad")) or b["onay"], len(b["kanit"]), len(a))
    def kapsar(k, u):            # k'nin kelimeleri u'nun baş/son kelimeleri ("ideal" ~ "ideal bayan kuaforu")
        tk, tu = k.split(), u.split()
        n = len(tk)
        return n < len(tu) and (tu[:n] == tk or tu[-n:] == tk) and \
            any(len(t) >= 4 and t not in SEKTOR and t not in GENEL for t in tk)
    # Ölçüt bilerek SIKI (ilk denemede _ayni/_ayni_kesin ile 64 birleşme oldu; "PRENS KUAFÖR"~"PEKİN KUAFÖR",
    # "KARDELEN BAYAN KUAFÖRÜ"~"İDEAL BAYAN KUAFÖRÜ" gibi ayrı dükkânlar yutuluyordu): etkin ad AYNI (<=50 m) ya da
    # biri ötekinin baş/son kelimeleri (<=50 m) -> birleşir; yalnız benzer (D2 _ayni, <=30 m) -> 'mukerrer_aday'.
    birlestirilen, aday = [], []
    degisti = True
    while degisti:
        degisti = False
        E = [(b, *etkin(b)) for b in birlesik]
        for i, (a, ea, ga) in enumerate(E):
            for b, eb, gb in E[i + 1:]:
                if abs(a["lat"] - b["lat"]) > 0.0006 or len(ea) < 3 or len(eb) < 3:
                    continue
                m = _o._m((a["lat"], a["lon"]), (b["lat"], b["lon"]))
                if m > _o.TEKIL_M:
                    continue
                ayni = ea.replace(" ", "") == eb.replace(" ", "") or (m <= _o.TEKIL_M and (kapsar(ea, eb) or kapsar(eb, ea)))
                if _ayri_mi(a.get("ayri", ()), b.get("ayri", ())):
                    continue     # __ayri__: ayrı olduğuna karar verilmiş; birleşmez, mükerrer adayı da sayılmaz
                if not ayni:
                    if m <= 30 and _ayni(ea, eb) and (a, b) not in aday:
                        aday.append((a, b))
                    continue
                w, x = (a, b) if puan(a) >= puan(b) else (b, a)
                w["kanit"] = w["kanit"][:1] + sorted((set(w["kanit"]) | set(x["kanit"])) - {w["kanit"][0]})
                w["_okumalar"] = sorted(set(w["_okumalar"]) | set(x["_okumalar"]))
                w["ayri"] = w.get("ayri", set()) | x.get("ayri", set())
                birlestirilen.append(f"{x['ad']} ({etkin(x)[0]}) -> {w['ad']} ({etkin(w)[0]}) {round(m)} m")
                birlesik.remove(x)
                degisti = True
                break
            if degisti:
                break
    # şüpheli bayrakları
    for b in birlesik:
        b["supheli"] = []
    for a, b in aday:
        for x in (a, b):
            if x in birlesik and "mukerrer_aday" not in x["supheli"]:
                x["supheli"].append("mukerrer_aday")

    def ayirt(s):
        return " ".join(t for t in s.split() if t not in SEKTOR and t not in GENEL)
    for b in birlesik:
        if b["onay"] or goz_bul(goz, b["kanit"], b["ad"]) is not None:
            continue                       # adı Claude yazdı/gördü: okuma farkı kararı verilmiş
        ok = [o for o in b["_okumalar"] if o != b["anahtar"]]
        if not ok:
            continue
        ab = ayirt(b["anahtar"])
        if any(ayirt(o) and ayirt(o) != ab and ayirt(o) not in ab and ab not in ayirt(o) for o in ok):
            b["supheli"].append("okuma_farki")
        else:
            b["supheli"].append("kismi_okuma")
    # 2026-11-24: yalnız küçük kırpıntıyla (<KUCUK_PX genişlik) kanıtlanan, gözle bakılmamış kayıt -> bayrak.
    # Ölçüm (claude_karar): <60 px okumaların %71'i, 60-80 px %54'ü sonradan silindi/düzeltildi; >=140 px %41.
    # kirp_net/<ad> (doğal çözünürlük) varsa onun genişliği / ölçek değil, kendisi sayılır (okuma o görüntüden yapılır).
    from PIL import Image
    for b in birlesik:
        if b["onay"] or goz_bul(goz, b["kanit"], b["ad"]) is not None:
            continue
        gen = 0
        for k in b["kanit"]:
            for yol in (os.path.join(_o.KLASOR, "kirp_net", os.path.basename(k)), os.path.join(_o.KLASOR, k)):
                if os.path.exists(yol):
                    try:
                        with Image.open(yol) as im:
                            gen = max(gen, im.width)
                    except OSError:
                        pass
                    break
        if 0 < gen < _o.KUCUK_PX:
            b["supheli"].append("kucuk_kirpinti")
    sahip = {}
    for b in birlesik:
        for k in b["kanit"]:
            sahip.setdefault(k, []).append(b)
    for k, bs in sahip.items():
        for i, a in enumerate(bs):
            for b in bs[i + 1:]:
                if a["onay"] and b["onay"]:
                    continue
                # aynı sektör kuyruğu ("... OTO LASTİK") + ayırt edici kısımlar farklı ama benzer -> aynı tabela 2 okuma
                ta, tb = a["anahtar"].split(), b["anahtar"].split()
                xa, xb = ayirt(a["anahtar"]), ayirt(b["anahtar"])
                if len(ta) >= 2 and len(tb) >= 2 and ta[-1] == tb[-1] and ta[-1] in SEKTOR and xa and xb \
                        and xa != xb and difflib.SequenceMatcher(None, xa, xb).ratio() >= 0.4:
                    for x in (a, b):
                        if "ayni_tabela" not in x["supheli"]:
                            x["supheli"].append("ayni_tabela")
    # elenen ama mekânı olan kırpıntı: kırpıntısı hiçbir dükkâna kanıt değilse kuyruğa (envantere girmez)
    kanitli = set(sahip)
    yetim = [e for e in elenen if e["kirp"] not in kanitli]
    yetim_kirp = {}
    for e in yetim:
        yetim_kirp.setdefault(e["kirp"], []).append(e)
    for b in birlesik:
        if not b["supheli"]:
            del b["supheli"]
    _o._yaz_json(os.path.join(_o.KLASOR, "dukkan_supheli.json"), {
        "_aciklama": "tekil() şüpheli kuyruğu (2026-11-24). elenen: yumuşak kuralla elenip kırpıntısı hiçbir dükkâna "
                     "kanıt olmayan okumalar (envanterde YOK; Claude gözle bakıp claude_karar.json'a {'ad':TAM AD} "
                     "ya da {'sil':true} yazmalı). bayrakli: envanterde olan ama okuma farkı/mükerrer adayı kayıtlar. "
                     "ipucu (Overture/OSM) yalnız yardımcıdır, karar kaynağı değildir. Ham okuma içerir: dışarı verilmez.",
        "elenen": [{"kirp": k, "okumalar": [{"okuma": e["okuma"], "neden": e["neden"], "claude": e["claude"]} for e in es],
                    "yer": es[0]["yer"], "lat": es[0]["lat"], "lon": es[0]["lon"]} for k, es in sorted(yetim_kirp.items())],
        "bayrakli": [{"ad": b["ad"], "kanit": b["kanit"], "neden": b["supheli"], "okumalar": b["_okumalar"],
                      "lat": b["lat"], "lon": b["lon"]} for b in birlesik if b.get("supheli")],
        "birlestirilen": birlestirilen})
    print(f"şüpheli kuyruğu: elenen-yetim kırpıntı {len(yetim_kirp)} · bayraklı kayıt "
          f"{sum(1 for b in birlesik if b.get('supheli'))} · ad-düzeltme sonrası birleşen {len(birlestirilen)} · "
          f"mükerrer adayı (iki ayrı Claude adı) {len(aday)}")
