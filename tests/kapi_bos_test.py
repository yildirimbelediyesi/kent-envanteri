# -*- coding: utf-8 -*-
r"""Çıktı kapısı boş/belirsiz girdi testleri (2026-12-01, A2-2/A2-3/A2-1). Çalıştır: python tests/kapi_bos_test.py
Tamamen yalıtılmış: d.KLASOR geçici klasör; regresyon (adt.olc), öz denetim (ek.main), geçmiş ve özet sahte.
Canlı klasöre yazmaz (kapi_rapor.json SHA256 önce/sonra karşılaştırılır).
  - boş regresyon kümesi (0/0) -> KAPALI; yayımlanacak dükkân 0 -> KAPALI; envanter_kontrol None -> KAPALI
  - sayi=False gerekçesiz -> ValueError; gerekçeli -> rapora yazılır
  - --kapi-gec: yalnız sayı engelini geçer; boş neden yok sayılır; regresyon/FAIL/boş girdiyi geçmez
"""
import hashlib
import os
import shutil
import sys
import tempfile

TESTLER = os.path.dirname(os.path.abspath(__file__))
KOK = os.path.dirname(TESTLER)
sys.path.insert(0, KOK)
sys.argv = [sys.argv[0]]

import ad_duzeltme_test as adt  # noqa: E402
import cikti_kapisi as kapi  # noqa: E402
import dukkan_oku as d  # noqa: E402
import envanter_kontrol as ek  # noqa: E402

SONUC = []


def bak(ad, kosul, ek_=""):
    SONUC.append(bool(kosul))
    print(f"  [{'GEÇTİ' if kosul else 'KALDI'}] {ad}" + (f"  :: {ek_}" if ek_ and not kosul else ""))


def _sha(yol):
    if not os.path.exists(yol):
        return None
    with open(yol, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


DK = [{"ad": "A", "tur": "market"}] * 100
ONCEKI_BUYUK = {"dukkan": 200, "kova": 0, "tur": {}, "karar": {}}     # 200 -> 100: açıklamasız düşüş (sayı engeli)


def kos(dukkan=DK, olc=(5, 5), genel="PASS", gecmis=None, argv=None, **kw):
    adt.olc = lambda *a, **k: olc
    ek.main = lambda: genel
    ek.SON_YAN.update(kayip=[], kesik=[])
    kapi._gecmis = lambda: [gecmis] if gecmis else []
    sys.argv = ["test"] + (argv or [])
    return kapi.denetle(dukkan, [], **kw)


def main():
    gercek_klasor = d.KLASOR
    canli_rapor = os.path.join(gercek_klasor, kapi.RAPOR)
    once = _sha(canli_rapor)
    asil = (adt.olc, ek.main, kapi._gecmis, kapi.ozet, dict(ek.SON_YAN), sys.argv)
    tmp = tempfile.mkdtemp(prefix="kapi_bos_")
    try:
        d.KLASOR = tmp
        kapi.ozet = lambda dukkan, kova: {"dukkan": len(dukkan), "kova": len(kova), "tur": {}, "karar": {}}
        print("— boş / belirsiz girdi")
        acik, r = kos()
        bak("pozitif kontrol: dolu girdi, 5/5, PASS -> AÇIK", acik, r["engel"])
        acik, r = kos(olc=(0, 0))
        bak("boş regresyon kümesi (0/0) -> KAPALI", not acik and any("0/0" in x for x in r["engel"]), r["engel"])
        acik, r = kos(dukkan=[])
        bak("yayımlanacak dükkân 0 -> KAPALI", not acik and any("boş girdi" in x for x in r["engel"]), r["engel"])
        acik, r = kos(genel=None)
        bak("envanter_kontrol None -> KAPALI", not acik and any("belirsiz" in x for x in r["engel"]), r["engel"])
        acik, r = kos(genel="WARN")
        bak("envanter_kontrol WARN -> AÇIK (tasarım gereği)", acik, r["engel"])
        acik, r = kos(genel="FAIL")
        bak("envanter_kontrol FAIL -> KAPALI", not acik)
        acik, r = kos(olc=(4, 5))
        bak("regresyon 4/5 -> KAPALI", not acik)
        ek.SON_YAN.update(kayip=None, kesik=None)
        adt.olc, ek.main, kapi._gecmis = (lambda *a, **k: (5, 5)), (lambda: "PASS"), (lambda: [])
        sys.argv = ["test"]
        acik, r = kapi.denetle(DK, [])
        bak("yan dükkân denetimi sonuç vermedi -> bilgiye yazıldı (sessiz değil)",
            any("D14/D15" in x for x in r["bilgi"]), r["bilgi"])
        print("— sayi=False yalnız açık gerekçeyle")
        for neden in (None, "", "   "):
            try:
                kos(sayi=False, sayi_kapali_neden=neden)
                bak(f"sayi=False gerekçe={neden!r} -> ValueError", False, "hata beklenirdi")
            except ValueError:
                bak(f"sayi=False gerekçe={neden!r} -> ValueError", True)
        acik, r = kos(gecmis=ONCEKI_BUYUK)
        bak("sayı engeli (200 -> 100) -> KAPALI", not acik and any("dükkân toplam" in x for x in r["engel"]), r["engel"])
        acik, r = kos(gecmis=ONCEKI_BUYUK, sayi=False, sayi_kapali_neden="sinama")
        bak("sayi=False + gerekçe -> AÇIK, gerekçe raporda", acik and r.get("sayi_kapali") == "sinama"
            and any("SAYI DENETİMİ KAPALI" in x for x in r["bilgi"]), r)
        acik, r = kos(olc=(0, 0), sayi=False, sayi_kapali_neden="sinama")
        bak("sayi=False boş regresyonu geçmez -> KAPALI", not acik)
        print("— --kapi-gec davranışı")
        acik, r = kos(gecmis=ONCEKI_BUYUK, argv=["--kapi-gec=bilinçli düşüş"])
        bak("--kapi-gec=neden sayı engelini geçer, neden raporda", acik and r.get("kapi_gec") == "bilinçli düşüş", r)
        for bos in ("--kapi-gec=", "--kapi-gec=   "):
            acik, r = kos(gecmis=ONCEKI_BUYUK, argv=[bos])
            bak(f"{bos!r} (boş neden) yok sayılır -> KAPALI", not acik and "kapi_gec" not in r, r["engel"])
        acik, _ = kos(gecmis=ONCEKI_BUYUK, olc=(0, 0), argv=["--kapi-gec=x"])
        bak("--kapi-gec boş regresyonu geçmez", not acik)
        acik, _ = kos(gecmis=ONCEKI_BUYUK, olc=(4, 5), argv=["--kapi-gec=x"])
        bak("--kapi-gec kalan regresyon testini geçmez", not acik)
        acik, _ = kos(gecmis=ONCEKI_BUYUK, genel="FAIL", argv=["--kapi-gec=x"])
        bak("--kapi-gec envanter_kontrol FAIL'i geçmez", not acik)
        acik, _ = kos(dukkan=[], argv=["--kapi-gec=x"])
        bak("--kapi-gec boş dükkân girdisini geçmez", not acik)
        bak("kapi_gec_nedeni(argv) birimi", kapi.kapi_gec_nedeni(["--kapi-gec= a "]) == "a"
            and kapi.kapi_gec_nedeni(["--kapi-gec="]) is None and kapi.kapi_gec_nedeni([]) is None)
        bak("rapor geçici klasöre yazıldı", os.path.exists(os.path.join(tmp, kapi.RAPOR)))
    finally:
        d.KLASOR = gercek_klasor
        adt.olc, ek.main, kapi._gecmis, kapi.ozet, son_yan, sys.argv = asil
        ek.SON_YAN.clear()
        ek.SON_YAN.update(son_yan)
        shutil.rmtree(tmp, ignore_errors=True)
    bak("canlı kapi_rapor.json SHA256 değişmedi", _sha(canli_rapor) == once)
    print(f"SONUÇ: kapı boş girdi {sum(SONUC)}/{len(SONUC)} geçti")
    return 0 if all(SONUC) else 1


if __name__ == "__main__":
    sys.exit(main())
