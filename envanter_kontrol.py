# -*- coding: utf-8 -*-
#
# ENVANTER ÖZ DENETİMİ — her çalıştırmanın sonunda (envanter.py son adımı). 2026-11-13 Claude gözle
# kontrolünde bulunan HER hata türü burada bir denetime dönüştü; başka ilçede de aynı denetimler çalışır.
#   PASS: sorun yok · WARN: insan/Claude bakmalı (liste rapora yazılır) · FAIL: çıktı kullanılmamalı
# Çıktı: <ilçe klasörü>/denetim.json
#   python envanter_kontrol.py [--ilce=... --il=...]

import json
import os
import re
import sys
from collections import Counter

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import dukkan_oku as d  # noqa: E402

TELEFON = re.compile(r"(\+?90|0)?\s?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{2}[\s.-]?\d{2}")
SON_YAN = {"kayip": None, "kesik": None}   # son main() D14/D15 sonucu (cikti_kapisi yeni-aday kapısı okur)


def main():
    sonuc, liste = [], {}

    def kayit(kod, durum, mesaj, ornek=None):
        sonuc.append({"kod": kod, "durum": durum, "mesaj": mesaj})
        if ornek:
            liste[kod] = ornek[:200]
        print(f"  [{durum}] {kod}: {mesaj}")

    print(f"{d.ilce_ayar.IL}/{d.ilce_ayar.ILCE} — {d.KLASOR}")
    dk_yol = os.path.join(d.KLASOR, "dukkanlar_teyit.geojson")
    dk = d._oku_json(dk_yol).get("features", []) if os.path.exists(dk_yol) else []
    kv_yol = os.path.join(d.KLASOR, "kovalar.geojson")
    kv = d._oku_json(kv_yol).get("features", []) if os.path.exists(kv_yol) else []

    # ---------- DÜKKÂN ----------
    if not dk:
        kayit("D0", "FAIL", "dukkanlar_teyit.geojson yok ya da boş")
    else:
        dis = [f["properties"]["ad"] for f in dk if not d.ilce_ayar.icinde(*f["geometry"]["coordinates"])]
        kayit("D1 sınır", "FAIL" if dis else "PASS", f"ilçe dışı dükkân {len(dis)}", dis)
        # 2026-11-25: claude_karar '__ayri__' ile açıkça ayrı dükkân olduğuna karar verilmiş çiftler mükerrer sayılmaz
        AY = d._ayri_etiket(d._oku_json(os.path.join(d.KLASOR, "claude_karar.json")))

        def _et(f):
            return set().union(*(AY.get(k, set()) for k in f["properties"].get("kanit", [])))
        P = [(f["geometry"]["coordinates"][1], f["geometry"]["coordinates"][0],
              " ".join(d._norm(f["properties"]["ad"])), f["properties"]["ad"], _et(f)) for f in dk]
        cift = [(a[3], b[3], round(d._m(a[:2], b[:2]))) for i, a in enumerate(P) for b in P[i + 1:]
                if abs(a[0] - b[0]) < 0.0003 and d._m(a[:2], b[:2]) <= 30 and d._ayni(a[2], b[2])
                and not d._ayri_mi(a[4], b[4])]
        kayit("D2 mükerrer", "FAIL" if cift else "PASS", f"30 m içinde aynı ad çifti {len(cift)}", cift)
        # 2026-11-24 (Opus): claude_tur.json ad düzeltmesi SONRASI mükerrer (envantere giren adlarla; dükkân dışı
        # türler hariç). İki ayrı Claude adının sıkı olmayan benzerliği WARN (tekil 'mukerrer_aday' bayrağı).
        import isletme_hat as h
        goz = d._oku_json(os.path.join(d.KLASOR, "claude_tur.json"))
        Q = []
        for f in dk:
            p = f["properties"]
            g = d.goz_bul(goz, p["kanit"], p["ad"]) or {}
            if g.get("tur") in h.DUKKAN_DEGIL and g.get("tur") != "kamu":
                continue
            Q.append((f["geometry"]["coordinates"][1], f["geometry"]["coordinates"][0],
                      " ".join(d._norm(g.get("ad") or p["ad"])), g.get("ad") or p["ad"], "mukerrer_aday" in p.get("supheli", []),
                      _et(f)))
        cift2 = [(a[3], b[3], round(d._m(a[:2], b[:2]))) for i, a in enumerate(Q) for b in Q[i + 1:]
                 if abs(a[0] - b[0]) < 0.0003 and d._m(a[:2], b[:2]) <= 30 and d._ayni(a[2], b[2])
                 and not d._ayri_mi(a[5], b[5])]
        aday = [c for c in cift2 if any(q[4] and q[3] in c[:2] for q in Q)]
        kesin2 = [c for c in cift2 if c not in aday]
        kayit("D2b mükerrer (ad düzeltme sonrası)", "FAIL" if kesin2 else ("WARN" if aday else "PASS"),
              f"30 m içinde aynı etkin ad çifti {len(kesin2)}; iki ayrı Claude adı (bakılmalı) {len(aday)}", kesin2 + aday)
        sy = os.path.join(d.KLASOR, "dukkan_supheli.json")
        s = d._oku_json(sy) if os.path.exists(sy) else {}
        el, bay = s.get("elenen", []), s.get("bayrakli", [])
        kayit("D8 şüpheli kuyruğu", "WARN" if el or bay else "PASS",
              f"kuralla elenen ama kırpıntısı envanterde olmayan {len(el)} kırpıntı · bayraklı kayıt {len(bay)} "
              f"({dict(Counter(n for b in bay for n in b['neden']))}) — dukkan_supheli.json, Claude bakmalı",
              [e["kirp"] for e in el])
        kucuk = [b["ad"] for b in bay if "kucuk_kirpinti" in b["neden"]]     # 2026-11-24
        kayit("D9 küçük kırpıntı kanıtı", "WARN" if kucuk else "PASS",
              f"yalnız <{getattr(d, 'KUCUK_PX', 80)} px kırpıntıyla kanıtlanan, gözle bakılmamış kayıt {len(kucuk)} "
              f"(net_kirp.py ile doğal çözünürlükte yeniden kesilip bakılmalı)", kucuk)
        # 2026-11-25 (Opus) D10: karar deposu bütünlüğü (karar_deposu.py). Biçim bozuk -> FAIL; güvenli yazıcı
        # dışında değişmiş (elle düzenleme, eski betik) -> WARN: günlüksüz/yedeksiz değişiklik gözden geçirilmeli.
        import karar_deposu as kd
        kdd = kd.denetle(sessiz=True)
        kayit("D10 karar deposu", "FAIL" if kdd["hata"] else ("WARN" if kdd["uyari"] else "PASS"),
              f"biçim hatası {len(kdd['hata'])} · yazıcı dışı değişiklik {len(kdd['uyari'])} "
              f"(python karar_deposu.py denetle)", kdd["hata"] + kdd["uyari"])
        # D11: riskli tür (banka/tasarruf/akaryakıt) gözle verilmiş ama ad/kanıt okumasında kesin kural kanıtı yok.
        # Kayıt değiştirilmez/silinmez; dukkan_supheli.json 'tur_supheli' kuyruğuna yazılır (Mapillary'ye bakılmalı).
        import envanter_cikti as ec
        son_dk = ec.kayitlar()[0]
        q = ec.SON["tur_supheli"]
        s["tur_supheli"] = q
        # 2026-11-25 (Opus) D14/D15 yan yana dükkân kaybı (yan_dukkan.py; sınıf yan_dukkan_kaybi): aynı/komşu
        # kırpıntıdaki ikinci dükkânın okuması "yanındakinin yanlış okuması" sanılıp silinince gerçek dükkân düşer
        # (BENAKS yanı YUSUFOĞULLARI / YENER / SİMİTÇİ). Karar vermez; kuyruk dukkan_supheli.json 'kayip_aday' ve
        # 'kesik_komsu'. Kapı (cikti_kapisi) son yayımlanan çalıştırmada OLMAYAN yeni adayda kapanır.
        import yan_dukkan as yd
        kay, kes = yd.adaylar(son_dk)
        s["kayip_aday"], s["kesik_komsu"] = kay, kes
        SON_YAN.update(kayip=kay, kesik=kes)
        kayit("D14 yan dükkân kaybı", "WARN" if kay else "PASS",
              f"yan dükkân işaretli, envanterde karşılığı olmayan güvenli okuma grubu {len(kay)} "
              f"(puan>={yd.ESIK}) — dukkan_supheli.json kayip_aday, Mapillary'ye bakılmalı",
              [f"{a['ad']} [{a['puan']}] {', '.join(a['isaret'])} ({a['anahtar']})" for a in kay])
        kayit("D15 kesik komşu ad", "WARN" if kes else "PASS",
              f"yakındaki uzun okumanın kelime ortasından parçası olan envanter adı {len(kes)} — "
              f"dukkan_supheli.json kesik_komsu", [f"{k['ad']} <- {k['tam_okuma']} ({k['anahtar']})" for k in kes])
        if os.path.exists(sy):
            d._yaz_json(sy, s)
        kayit("D11 riskli tür kanıtı", "WARN" if q else "PASS",
              f"kural kanıtı olmayan riskli tür kararı {len(q)} ({dict(Counter(x['tur'] for x in q))}) — "
              f"dukkan_supheli.json tur_supheli", [f"{x['ad']} ({x['tur']})" for x in q])
        kisisel = [f["properties"]["ad"] for f in dk if "metin" in f["properties"] or TELEFON.search(f["properties"]["ad"])]
        kayit("D3 kişisel veri", "FAIL" if kisisel else "PASS",
              f"ham metin alanı / telefonlu ad {len(kisisel)}", kisisel)
        degil = [f["properties"]["ad"] for f in dk if d._dukkan_degil(" ".join(d._norm(f["properties"]["ad"])), "", urun_ok=len(d._norm(f["properties"]["ad"])) >= 3)]
        kayit("D4 dükkân değil", "FAIL" if degil else "PASS", f"ilan/konut/ürün reklamı adı {len(degil)}", degil)
        yer, ok = d._oku_json(d.YER_YOL), d._oku_json(d.OKUMA_YOL)
        okunmamis = [k for v in yer.values() for k in v["kirpintilar"] if k not in ok]
        kayit("D5 okuma", "WARN" if okunmamis else "PASS", f"okunmamış tabela kırpıntısı {len(okunmamis)}",
              okunmamis)
        # 2026-11-25 (Opus) D12 konum kayması: kayıt konumu kanıt yerlerinin ORTALAMASI (tekil). Uzaktaki yanlış bir
        # kırpıntı bağlanınca (#8 ZEYNEP KUYUMCULUK: 48 m ötedeki afiş okuması) nokta hiçbir kanıtın olmadığı araya
        # düşer. Kayıt en yakın kanıt yerinden KONUM_M'den uzaksa WARN: kanıt kırpıntılarına bakılmalı (yanlış bağlı
        # okuma -> karar_deposu ile sil/ad). Yalnız uyarı; konum elle değiştirilmez.
        KONUM_M = 15
        kayan = []
        for f in dk:
            P = [(yer[ok[k]["yer"]]["lat"], yer[ok[k]["yer"]]["lon"]) for k in f["properties"].get("kanit", [])
                 if ok.get(k, {}).get("yer") in yer]
            if len(P) < 2:
                continue
            lon, lat = f["geometry"]["coordinates"]
            yak = min(d._m((lat, lon), q) for q in P)
            if yak > KONUM_M:
                kayan.append(f"{f['properties']['ad']} ({yak:.0f} m; kanıt {len(P)}: {f['properties']['kanit'][:3]})")
        kayit("D12 konum kayması", "WARN" if kayan else "PASS",
              f"en yakın kanıt yerinden >{KONUM_M} m uzak kayıt {len(kayan)} (yanlış bağlanmış uzak kırpıntı olabilir)",
              kayan)
        # 2026-11-25 (Opus) D13 kopuk tür kararı: claude_karar ile okumaya yeni 'ad' verilince claude_tur kaydı (anahtarı
        # eski okuma, 'ad' alanı yok) artık bu kayda eşleşmez -> tür kuraldan/'belirsiz'e düşer (BALIKESİR ET KASAP:
        # kasap -> belirsiz). Çözüm: claude_tur kaydına aynı 'ad'ı karar_deposu ile eklemek.
        KK = d._oku_json(os.path.join(d.KLASOR, "claude_karar.json"))
        kopuk = []
        for f in dk:
            p = f["properties"]
            if d.goz_bul(goz, p["kanit"], p["ad"]) is not None:
                continue
            a = " ".join(d._norm(p["ad"]))
            for kk, v in KK.items():
                if (isinstance(v, dict) and v.get("ad") and kk.split("|", 1)[0] in p["kanit"] and kk in goz
                        and " ".join(d._norm(v["ad"])) == a):
                    kopuk.append(f"{p['ad']} ({kk} -> claude_tur {goz[kk].get('tur')})")
                    break
        kayit("D13 kopuk tür kararı", "WARN" if kopuk else "PASS",
              f"ad düzeltmesi yüzünden claude_tur kararı eşleşmeyen kayıt {len(kopuk)}", kopuk)
        t = Counter(f["properties"]["teyit"] for f in dk)
        tek = [f["properties"]["ad"] for f in dk if f["properties"]["teyit"] == "tek_goruntu"]
        kayit("D6 teyit", "WARN" if len(tek) > 0.02 * len(dk) else "PASS",
              f"{len(dk)} dükkân {dict(t)} — tek görüntü (Claude bakmalı) {len(tek)}", tek)
        kesik = [f["properties"]["ad"] for f in dk if f["properties"].get("kesik")]
        kayit("D7 kesik ad", "WARN" if len(kesik) > 0.05 * len(dk) else "PASS", f"kesik okunmuş ad {len(kesik)}",
              kesik)

    # ---------- KOVA ----------
    if not kv:
        kayit("K0", "WARN", "kovalar.geojson yok (kova_yerel + kova_son çalışmadı)")
    else:
        dis = [f["properties"]["kanit"][0] for f in kv if not d.ilce_ayar.icinde(*f["geometry"]["coordinates"])]
        kayit("K1 sınır", "FAIL" if dis else "PASS", f"ilçe dışı kova {len(dis)}", dis)
        P = [(f["geometry"]["coordinates"][1], f["geometry"]["coordinates"][0], f["properties"]["bicim"],
              f["properties"]["kanit"][0]) for f in kv]
        cift = [(a[3], b[3]) for i, a in enumerate(P) for b in P[i + 1:]
                if abs(a[0] - b[0]) < 0.0001 and a[2] == b[2] and d._m(a[:2], b[:2]) <= 3]
        kayit("K2 mükerrer", "FAIL" if cift else "PASS", f"3 m içinde aynı biçim kova çifti {len(cift)}", cift)
        t = Counter(f["properties"]["teyit"] for f in kv)
        sorulmadi = [f["properties"]["kanit"][0] for f in kv if f["properties"]["teyit"] == "sorulmadi"]
        kayit("K3 doğrulama", "FAIL" if len(sorulmadi) > 0.05 * len(kv) else "PASS",
              f"{len(kv)} kova {dict(t)} — Qwen'e sorulmamış {len(sorulmadi)}", sorulmadi)
        sup = [f["properties"]["kanit"][0] for f in kv if f["properties"]["teyit"] == "supheli"]
        kayit("K4 şüpheli", "WARN" if sup else "PASS", f"Qwen 'göremiyorum' (Claude bakmalı) {len(sup)}", sup)
        kayit("K5 biçim", "PASS", str(dict(Counter(f["properties"]["bicim"] for f in kv))))

    # ---------- KAPSAMA ----------
    mah = [a for a, _ in d.ilce_ayar.sinir()[1]]
    dolu = Counter(d.ilce_ayar.mahalle(*f["geometry"]["coordinates"]) for f in dk + kv)
    bos = [a for a in mah if not dolu.get(a)]
    kayit("M1 kapsama", "WARN" if bos else "PASS",
          f"{len(mah)} mahalleden {len(mah) - len(bos)}'inde kayıt var; kayıtsız {len(bos)} (görüntü yok olabilir)", bos)

    genel = "FAIL" if any(s["durum"] == "FAIL" for s in sonuc) else (
        "WARN" if any(s["durum"] == "WARN" for s in sonuc) else "PASS")
    d._yaz_json(os.path.join(d.KLASOR, "denetim.json"), {"genel": genel, "denetimler": sonuc, "listeler": liste})
    print(f"GENEL: {genel}  ->  {os.path.join(d.KLASOR, 'denetim.json')}")
    return genel


if __name__ == "__main__":
    sys.exit(1 if main() == "FAIL" else 0)
