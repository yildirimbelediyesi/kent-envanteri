# -*- coding: utf-8 -*-
#
# YAN YANA DÜKKÂN KAYBI DENETİMİ (2026-11-25, Opus). Hata sınıfı `yan_dukkan_kaybi`:
#   Bir kırpıntı (özellikle geniş olanlar) yan yana birden çok dükkân taşır. Kararlar KIRPINTI|AD anahtarlıdır;
#   bir dükkânın okuması "yanındaki dükkânın yanlış okuması" sanılıp silinince (claude_tur silindi_goz / claude_karar
#   sil) GERÇEK ikinci dükkân envanterden düşer. Örnek (kullanıcı Mapillary fotoğrafı, BENAKS yanı): UVoQTuIY_tabela_400
#   kırpıntısında YAYLA DÖNER + YUSUFOĞLU DÖNER SALONU + YENER; YUSUFOĞLU "YAYLA DÖNER tabelasının yanlış okunması
#   (1 m)" diye, YENER (400 ve 405'te iki ayrı görüş) goz_kontrol ile, SİMİTÇİ "çöp kovası yazısı" diye silinmişti;
#   YAYLA DÖNER yalnız kesik 'AYLA DÖNER' olarak kalmıştı.
#
# Bu modül KARAR VERMEZ ve hiçbir karar dosyasına yazmaz: yalnız kayıp ADAYI listesi üretir (envanter_kontrol D14/D15,
# dukkan_supheli.json 'kayip_aday' / 'kesik_komsu'). Düzeltme yine karar_deposu.py ile, Mapillary'ye bakarak yapılır.
#
# Okumalar GORUS_M içinde benzer ada göre GRUPLANIR (aynı tabelanın farklı kırpıntılardaki okumaları). Grup kayıptır:
# hiçbir üyesi kapsanmamış (KAPSAMA_M içinde benzer adlı son kayıt yok VE son envantere girmiş bir teyit kümesinin
# kanıtı değil) ve en az bir üye güvenli okuma (kesik değil, ayırt edici kelimeli, sert kurala/ürün markasına
# takılmayan). Kayıp grup, işaret puanı >= ESIK ise aday olur:
#   neden_komsu_ad  (3) silme nedeni BAŞKA bir okumanın adını anıyor ("X tabelasının yanlış okunması/tekrarı") ama
#                   silinen ad X'e benzemiyor ve X yakında AYRICA okunmuş -> iki ayrı dükkân olabilir (YUSUFOĞLU)
#   neden_dogrulanamadi (3) gerekçe "çöp kovası yazısı" ama KOVA_M içinde kova yok (SİMİTÇİ: en yakın kova 24 m)
#   kararsiz_kayip  (3) hiçbir üyede silme kararı / D8 kural elemesi / düşen küme yok, yine de envanterde yok
#   coklu_gorus     (1; >=3 kırpıntı 2) aynı ad farklı kırpıntılarda bağımsız okunmuş (gerçek tabela)
#   ortak_kirpinti  (1) aynı kırpıntıdaki başka okuma envantere girmiş (yan dükkân ezilmesi)
#   toplu_silme     (1) silmelerin hepsi gerekçesiz toplu etiketle (goz_kontrol, claude_goz_tum): YENER 400+405
# Gürültü kontrolü: logo/reklam/vitrin gerekçeli silmeler neden_komsu_ad sayılmaz; tek görüşlü, gerekçeli, yanında
# envantere girmiş dükkân olmayan silmeler eşiğe ulaşmaz.
#
# Kesik komşu (D15): envanterdeki ad, KAPSAMA_M içindeki bir ham okumanın KELİME ORTASINDAN kesilmiş parçası
#   ('AYLA DÖNER' ⊂ 'YAYLA DÖNER') ve o uzun ad envanterde yok -> ad kesik olabilir.
#
#   python yan_dukkan.py            adayları yazdır (dosya yazmaz)
import difflib
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dukkan_oku as d  # noqa: E402

KAPSAMA_M = 30         # bu yarıçapta benzer adlı envanter kaydı varsa okuma "kapsanmış" sayılır
GORUS_M = 30           # çoklu görüş: aynı adın başka kırpıntıdaki okuması bu yarıçapta
KOMSU_M = 15           # silme nedeninde anılan ad bu yarıçapta okunmuş olmalı
KOVA_M = 10            # "çöp kovası yazısı" gerekçesi: bu yarıçapta kova yoksa iddia doğrulanamaz
ESIK = 3               # aday puan eşiği (neden_komsu_ad/kova_yok/kararsiz 3, coklu 1-2, ortak 1, toplu 1)
TELEFON = re.compile(r"\d{3}[\s.-]?\d{2}[\s.-]?\d{2}")
# _norm sonrası (küçük harf, Türkçe harf sadeleşmiş) silme nedeninde "yanlış okuma / tekrar" iddiası
ACIK_NEDEN = re.compile(r"(yanlis okun|tekrar|ayni tabela|ayni magaza|ayni dukkan|ile ayni|karisik okuma)")
LOGO_NEDEN = re.compile(r"(logo|reklam|vitrin|slogan|marka|levha|yazisi|panosu|totem|giydirme|afis)")


def _n(s):
    return " ".join(d._norm(s or ""))


def _benzerlik(a, b):
    """Ayırt edici kısımların yazım benzerliği (yanlış okuma olabilir mi?)."""
    xa, ya = " ".join(_ayirt(a)) or a, " ".join(_ayirt(b)) or b
    return max(difflib.SequenceMatcher(None, xa, ya).ratio(),
               difflib.SequenceMatcher(None, a.replace(" ", ""), b.replace(" ", "")).ratio())


def _ayirt(a):
    return [t for t in a.split() if len(t) >= 3 and t not in d.SEKTOR and t not in d.GENEL]


def benzer(a, b):
    """İki normalize ad aynı dükkânı mı anlatıyor (gevşek: kapsama için; yanlış alarmı azaltır)."""
    if not a or not b:
        return False
    if a == b or d._ayni(a, b) or d._ayni_kesin(a, b):
        return True
    x, y = a.replace(" ", ""), b.replace(" ", "")
    if min(len(x), len(y)) >= 4 and (x in y or y in x):
        return True
    xa, ya = " ".join(_ayirt(a)), " ".join(_ayirt(b))
    if xa and ya and difflib.SequenceMatcher(None, xa, ya).ratio() >= 0.75:
        return True
    return difflib.SequenceMatcher(None, x, y).ratio() >= 0.8


def guvenli_okuma(ad_ham, metin, kesik):
    """Kayıp adayı olabilecek kadar güvenli okuma mı."""
    a = _n(ad_ham)
    if kesik or len(a.replace(" ", "")) < 5:
        return False
    if not [t for t in _ayirt(a) if len(t) >= 4]:
        return False
    if d._dukkan_degil(a, metin or "", urun_ok=False) or d._marka(a) or TELEFON.search(ad_ham or ""):
        return False
    if set(a.split()) <= d.MENU | d.GENEL | d.SEKTOR:
        return False
    return True


def _okumalar(okuma, yer, K, T):
    """Her ham okuma: anahtar, kırpıntı, konum, etkin ad, durum (aktif | karar_sil | goz_<tür>), neden."""
    import isletme_hat as h
    R = []
    for k, o in okuma.items():
        y = yer.get(o.get("yer") or "")
        if not y:
            continue
        for x in o.get("dukkanlar", []):
            ham = x.get("ad") or x.get("metin") or ""
            an = k + "|" + ham
            kr, gz = K.get(an) or {}, T.get(an) or {}
            etkin = gz.get("ad") or kr.get("ad") or ham
            if kr.get("sil"):
                durum, neden = "karar_sil", kr.get("neden", "")
            elif gz.get("tur") in h.DUKKAN_DEGIL and gz.get("tur") not in ("kamu", "atm"):
                durum, neden = "goz_" + gz["tur"], gz.get("neden", "")
            else:
                durum, neden = "aktif", ""
            R.append({"anahtar": an, "kirp": k, "yer": o["yer"], "lat": y["lat"], "lon": y["lon"], "ham": ham,
                      "ad": etkin, "n": _n(etkin), "metin": x.get("metin") or "", "kesik": bool(x.get("kesik")),
                      "durum": durum, "neden": neden, "onay": bool(kr.get("ad") or gz.get("ad"))})
    return R


def _izgara(noktalar, hucre=0.0004):
    g = {}
    for i, p in enumerate(noktalar):
        g.setdefault((round(p["lat"] / hucre), round(p["lon"] / hucre)), []).append(i)
    return g, hucre


def _yakin(g, noktalar, p, m):
    G, hc = g
    cy, cx = round(p["lat"] / hc), round(p["lon"] / hc)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            for i in G.get((cy + dy, cx + dx), []):
                q = noktalar[i]
                if d._m((p["lat"], p["lon"]), (q["lat"], q["lon"])) <= m:
                    yield q


def _teyit_kumeleri(teyit, son_kirp):
    """kırpıntı -> [(küme adı normalize, küme son envantere girdi mi)] (dukkanlar_teyit kümeleri)."""
    M = {}
    for f in teyit:
        p = f["properties"]
        kanit = p.get("kanit") or []
        if not kanit:
            continue
        kaldi = kanit[0] in son_kirp
        for k in kanit:
            M.setdefault(k, []).append((_n(p.get("ad")), kaldi))
    return M


def _toplu_neden(nd):
    """Gerekçesiz/toplu etiket ('goz_kontrol', 'claude_goz_tum', boş): tek tek bakılmış değil."""
    nd = (nd or "").strip()
    return not nd or " " not in nd


def _ayirt4(a):
    return [t for t in _ayirt(a) if len(t) >= 4]


def _anar(nn, ad_n):
    """Normalize neden metni, adın tüm ayırt edici (>=4) kelimelerini anıyor mu."""
    t = _ayirt4(ad_n)
    return bool(t) and all(re.search(r"\b" + re.escape(x) + r"\b", nn) for x in t)


def adaylar(dukkan, okuma=None, yer=None, K=None, T=None, elenen=None, teyit=None, kova=None):
    """dukkan: envanter_cikti.kayitlar()[0] (son envanter). -> (kayip_aday listesi, kesik_komsu listesi).
    Parametreler verilmezse canlı klasörden okunur (birim testinde enjekte edilir)."""
    okuma = okuma if okuma is not None else d._oku_json(d.OKUMA_YOL)
    yer = yer if yer is not None else d._oku_json(d.YER_YOL)
    K = K if K is not None else d._oku_json(os.path.join(d.KLASOR, "claude_karar.json"))
    T = T if T is not None else d._oku_json(os.path.join(d.KLASOR, "claude_tur.json"))
    if teyit is None:
        ty = os.path.join(d.KLASOR, "dukkanlar_teyit.geojson")
        teyit = d._oku_json(ty).get("features", []) if os.path.exists(ty) else []
    if kova is None:
        kv = os.path.join(d.KLASOR, "kovalar.geojson")
        kova = [(f["geometry"]["coordinates"][1], f["geometry"]["coordinates"][0])
                for f in (d._oku_json(kv).get("features", []) if os.path.exists(kv) else [])]
    if elenen is None:
        sy = os.path.join(d.KLASOR, "dukkan_supheli.json")
        elenen = {(e["kirp"], o["okuma"]) for e in (d._oku_json(sy).get("elenen", []) if os.path.exists(sy) else [])
                  for o in e.get("okumalar", [])}
    import isletme_hat as h
    R = _okumalar(okuma, yer, K, T)
    E = [{"lat": float(r["lat"]), "lon": float(r["lon"]), "n": _n(r["ad"]), "ad": r["ad"], "kirp": r.get("kirp")}
         for r in dukkan]
    son_kirp = {e["kirp"] for e in E if e["kirp"]}
    TK = _teyit_kumeleri(teyit, son_kirp)
    ge, gr = _izgara(E), _izgara(R)

    # kapsama: (a) yakında benzer adlı son kayıt, (b) okuma, son envantere girmiş bir teyit kümesinin kanıtı ve küme
    # adına benziyor (göz adı farklı olsa da: ATINKÜRE -> ÖZEL ALTIN KÜRE). Küme düşmüşse okuma 'kume_dustu' (kümenin
    # kendi kararıyla düşmüş; mekanik kayıp değil).
    for r in R:
        hn = _n(r["ham"])
        # ATM katmanına bilerek taşınan okuma (sil neden 'atm_goz') kayıp değildir
        r["kap"] = _n(r["neden"]).startswith("atm") or \
            any(benzer(r["n"], e["n"]) for e in _yakin(ge, E, r, KAPSAMA_M))
        r["kume_dustu"] = False
        for kn, kaldi in TK.get(r["kirp"], []):
            if benzer(r["n"], kn) or benzer(hn, kn):
                if kaldi:
                    r["kap"] = True
                else:
                    r["kume_dustu"] = True
    # benzer adlı okumaları GORUS_M içinde grupla (birleşim-bul): grup, hiçbir üyesi kapsanmamışsa kayıptır
    ata = list(range(len(R)))
    sira = {id(r): i for i, r in enumerate(R)}

    def bul(i):
        while ata[i] != i:
            ata[i] = ata[ata[i]]
            i = ata[i]
        return i
    for i, r in enumerate(R):
        for q in _yakin(gr, R, r, GORUS_M):
            j = sira[id(q)]
            if j > i and benzer(r["n"], q["n"]):
                ata[bul(j)] = bul(i)
    grup = {}
    for i, r in enumerate(R):
        grup.setdefault(bul(i), []).append(r)
    kirp_okuma = {}
    for r in R:
        kirp_okuma.setdefault(r["kirp"], []).append(r)

    kayip = []
    for uyeler in grup.values():
        if any(r["kap"] for r in uyeler):
            continue
        uygun = [r for r in uyeler if guvenli_okuma(r["ad"], r["metin"], r["kesik"] and not r["onay"])
                 and h.kural_karar(r["metin"] or r["ad"], r["ad"])[0] not in h.DUKKAN_DEGIL]
        if not uygun:
            continue
        uid = {id(r) for r in uyeler}
        isaret, puan = [], 0
        silinen = [r for r in uyeler if r["durum"] != "aktif"]
        # 1. silme nedeni "X'in yanlış okunması/tekrarı" diyor, X yakında AYRICA okunmuş ve silinen ad X'e BENZEMİYOR
        #    (logo/reklam/vitrin gerekçeleri ayrı tür karardır, burada sayılmaz)
        for r in silinen:
            nn = _n(r["neden"])
            if not ACIK_NEDEN.search(nn) or LOGO_NEDEN.search(nn) or _anar(nn, r["n"]):
                continue
            q = next((q for q in _yakin(gr, R, r, KOMSU_M) if id(q) not in uid and not benzer(q["n"], r["n"])
                      and _benzerlik(q["n"], r["n"]) < 0.5 and _anar(nn, q["n"])), None)
            if q:
                isaret.append(f"neden_komsu_ad:{q['ad']}")
                puan += 3
                break
        # 2. silme nedeni çöp kovası diyor ama KOVA_M içinde kova yok (iddia doğrulanamıyor: SİMİTÇİ, en yakın kova 24 m)
        for r in silinen:
            if re.search(r"\b(kova|cop)", _n(r["neden"])) and kova and \
                    min(d._m((r["lat"], r["lon"]), k) for k in kova) > KOVA_M:
                isaret.append("neden_dogrulanamadi:kova_yok")
                puan += 3
                break
        # 3. aynı ad >=2 farklı kırpıntıda bağımsız okunmuş (gerçek tabela), hepsi kayıp
        gorus = len({r["kirp"] for r in uyeler})
        if gorus >= 2:
            isaret.append(f"coklu_gorus:{gorus}")
            puan += 2 if gorus >= 3 else 1
        # 4. kararsız kayıp: hiçbir üyede silme kararı, kural elemesi (D8) ya da düşen küme yok -> mekanik kayıp
        if all(r["durum"] == "aktif" and (r["kirp"], r["ham"]) not in elenen and not r["kume_dustu"] for r in uyeler):
            isaret.append("kararsiz_kayip")
            puan += 3
        # 5. aynı kırpıntıdaki başka (benzemeyen) okuma envantere girmiş (yan dükkân)
        komsu = next((q for r in uyeler for q in kirp_okuma[r["kirp"]] if id(q) not in uid and q["kap"]), None)
        if komsu:
            isaret.append(f"ortak_kirpinti:{komsu['ad']}")
            puan += 1
        # 6. silmelerin hepsi gerekçesiz toplu etiketle (goz_kontrol...) yapılmış
        if silinen and all(_toplu_neden(r["neden"]) for r in silinen):
            isaret.append("toplu_silme")
            puan += 1
        if puan < ESIK:
            continue
        tem = max(uygun, key=lambda r: (r["durum"] != "aktif", r["onay"], len(r["n"]), r["anahtar"]))
        kayip.append({"anahtar": tem["anahtar"], "ad": tem["ad"], "durum": tem["durum"], "neden": tem["neden"],
                      "isaret": isaret, "puan": puan, "lat": round(tem["lat"], 6), "lon": round(tem["lon"], 6),
                      "kirpintida": [q["ham"] for q in kirp_okuma[tem["kirp"]] if q is not tem],
                      "ayni_ad_anahtar": sorted(r["anahtar"] for r in uyeler if r is not tem)})
    kayip.sort(key=lambda a: (-a["puan"], a["anahtar"]))
    tek = kayip
    # D15 kesik komşu: envanter adı, yakındaki uzun ham okumanın kelime ORTASINDAN parçası
    kesik = []
    for e in E:
        x = e["n"]
        if len(x.replace(" ", "")) < 4:
            continue
        for q in _yakin(gr, R, e, KAPSAMA_M):
            u = q["n"]
            i = u.find(x)
            if i < 0 or len(u) <= len(x):
                continue
            sol = i == 0 or u[i - 1] == " "
            sag = i + len(x) == len(u) or u[i + len(x)] == " "
            if sol and sag:
                continue                 # kelime sınırında: kısa ad seçilmiş olabilir ("KOÇTAŞ" ⊂ "KOÇTAŞ YAPI")
            if any(f["n"] == u for f in _yakin(ge, E, e, KAPSAMA_M)):
                continue                 # uzun ad zaten envanterde
            kesik.append({"ad": e["ad"], "tam_okuma": q["ham"], "anahtar": q["anahtar"], "durum": q["durum"],
                          "lat": round(e["lat"], 6), "lon": round(e["lon"], 6)})
            break
    return tek, kesik


def main():
    import envanter_cikti as ec
    dk = ec.kayitlar()[0]
    kayip, kesik = adaylar(dk)
    from collections import Counter
    print(f"envanter {len(dk)} dükkân · kayıp adayı {len(kayip)} "
          f"({dict(Counter(i.split(':')[0] for a in kayip for i in a['isaret']))}) · kesik komşu {len(kesik)}")
    for a in kayip:
        print(f"  [{a['puan']}] {a['ad']!r:40} {a['durum']:16} {', '.join(a['isaret'])[:70]:70} "
              f"{a['anahtar'].split('|')[0]} neden={a['neden'][:50]!r} +{len(a['ayni_ad_anahtar'])}")
    print("--- kesik komşu")
    for k in kesik:
        print(f"  {k['ad']!r:30} <- {k['tam_okuma']!r} ({k['durum']}, {k['anahtar'].split('|')[0]})")


if __name__ == "__main__":
    main()
