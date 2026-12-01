# -*- coding: utf-8 -*-
r"""karar_deposu kesinti / kurtarma / geri yükleme testleri (2026-12-01, A5). Çalıştır: python tests/karar_kurtar_test.py
Tamamen yalıtılmış: d.KLASOR geçici klasör. Canlı karar dosyalarının SHA256'sı önce/sonra karşılaştırılır.
  - kesinti 3 noktada (atomik yazımdan önce / yazımdan sonra günlükten önce / günlükten sonra işaret 'tamam'dan önce)
    -> aynı işi tekrar çalıştır -> çift kayıt 0 (yinelenen anahtar, yinelenen __birlestir__ grubu, yinelenen günlük satırı)
  - geri_yukle: geçerli yedek bayt bayt aynı + denetim temiz; biçim bozuk / JSON değil / liste -> reddedilir,
    dosya değişmez; fsync hatası -> dosya değişmez, geçici dosya kalmaz, kurtar 'yazilmamis'
  - _json_bayt, dukkan_oku._yaz_json ile bayt bayt aynı (yazım biçimi değişmedi)
"""
import glob
import hashlib
import json
import os
import shutil
import sys
import tempfile

TESTLER = os.path.dirname(os.path.abspath(__file__))
KOK = os.path.dirname(TESTLER)
sys.path.insert(0, KOK)

import dukkan_oku as d  # noqa: E402
import karar_deposu as kd  # noqa: E402

SONUC = []


def bak(ad, kosul, ek=""):
    SONUC.append(bool(kosul))
    print(f"  [{'GEÇTİ' if kosul else 'KALDI'}] {ad}" + (f"  :: {ek}" if ek and not kosul else ""))


def _sha(yol):
    if not os.path.exists(yol):
        return None
    with open(yol, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class Kesinti(Exception):
    pass


def _cift_anahtar(yol):
    """JSON metninde aynı anahtar iki kez geçiyor mu (json.loads bunu sessizce yutar)."""
    cift = []

    def kanca(ciftler):
        g = set()
        for k, _ in ciftler:
            if k in g:
                cift.append(k)
            g.add(k)
        return dict(ciftler)
    with open(yol, encoding="utf-8") as f:
        json.load(f, object_pairs_hook=kanca)
    return cift


def _gunluk():
    yol = kd._yol(kd.GUNLUK)
    if not os.path.exists(yol):
        return []
    with open(yol, encoding="utf-8") as f:
        return [json.loads(s) for s in f if s.strip()]


def _cift_sayisi():
    """-> (yinelenen anahtar, yinelenen birleştirme grubu, yinelenen günlük satırı)"""
    yol = kd._yol(kd.KARAR)
    K = d._oku_json(yol)
    gruplar = [tuple(g) for g in K.get("__birlestir__", [])]
    satir = [(g["islem"], g["anahtar"], json.dumps(g.get("yeni"), sort_keys=True)) for g in _gunluk()
             if g["islem"] in ("ekle", "degistir", "birlestir")]
    return len(_cift_anahtar(yol)), len(gruplar) - len(set(gruplar)), len(satir) - len(set(satir))


def _karar_uyari(dn):
    """Fikstürde claude_tur.json yok ('özet yok' uyarısı beklenir); yalnız claude_karar uyarıları sayılır."""
    return [u for u in dn["uyari"] if u.startswith(kd.KARAR)]


def _is(n):
    """Aynı iş: 2 yeni karar + 1 birleştirme grubu."""
    t = kd.Toplu("kurtar_test")
    t.ekle(f"kirp/y{n}a.jpg|YENI {n}", {"dogru": True, "neden": "test"})
    t.ekle(f"kirp/y{n}b.jpg|YENİ {n}", {"ad": f"YENİ {n}", "neden": "test"})
    t.birlestir([f"kirp/y{n}a.jpg", f"kirp/y{n}b.jpg"])
    return t


def _kesintili(n, yama_ad, yama):
    asil = getattr(kd, yama_ad)
    setattr(kd, yama_ad, yama(asil))
    try:
        _is(n).yaz()
        return False
    except Kesinti:
        return True
    finally:
        setattr(kd, yama_ad, asil)


def senaryo(n, ad, yama_ad, yama, beklenen):
    print(f"— kesinti: {ad}")
    once = _sha(kd._yol(kd.KARAR))
    kesildi = _kesintili(n, yama_ad, yama)
    c = kd._checkpoint_oku().get(kd.KARAR, {})
    bak(f"[{n}] kesinti oldu, işaret 'yaziliyor'", kesildi and c.get("asama") == "yaziliyor", c)
    if beklenen == "yazilmamis":
        bak(f"[{n}] karar dosyası eski hâlinde", _sha(kd._yol(kd.KARAR)) == once)
    else:
        bak(f"[{n}] karar dosyası hedef hâlinde", _sha(kd._yol(kd.KARAR)) == c.get("sha_hedef"))
    bak(f"[{n}] denetim yarım yazımı UYARI olarak gösterir",
        any("yarıda kalmış" in u for u in kd.denetle(sessiz=True)["uyari"]))
    r = _is(n).yaz()                              # aynı işi tekrar çalıştır
    bak(f"[{n}] tekrar: kurtarma = {beklenen}", r.get("kurtarma") == beklenen, r.get("kurtarma"))
    cift = _cift_sayisi()
    bak(f"[{n}] çift kayıt 0 (anahtar, grup, günlük) = {cift}", cift == (0, 0, 0))
    K = d._oku_json(kd._yol(kd.KARAR))
    bak(f"[{n}] iki karar + grup yerinde", f"kirp/y{n}a.jpg|YENI {n}" in K and f"kirp/y{n}b.jpg|YENİ {n}" in K
        and [f"kirp/y{n}a.jpg", f"kirp/y{n}b.jpg"] in K.get("__birlestir__", []))
    ekle = [g for g in _gunluk() if g["islem"] == "ekle" and g["anahtar"].startswith(f"kirp/y{n}")]
    bak(f"[{n}] günlükte her ekleme tam 1 kez", len(ekle) == 2, len(ekle))
    c = kd._checkpoint_oku().get(kd.KARAR, {})
    bak(f"[{n}] işaret 'tamam'", c.get("asama") == "tamam", c)
    dn = kd.denetle(sessiz=True)
    bak(f"[{n}] denetim temiz (hata 0, claude_karar uyarısı 0)", not dn["hata"] and not _karar_uyari(dn), dn)
    bak(f"[{n}] üçüncü çalıştırma hiçbir şey eklemez", not _is(n).yaz()["ekle"] and _cift_sayisi() == (0, 0, 0))


def yazim_oncesi(asil):
    def f(yol, bayt):
        if yol == kd._yol(kd.KARAR):
            raise Kesinti()
        return asil(yol, bayt)
    return f


def gunluk_oncesi(asil):
    def f(satirlar):
        raise Kesinti()
    return f


def tamam_oncesi(asil):
    def f(dosya, kayit):
        if kayit.get("asama") == "tamam":
            raise Kesinti()
        return asil(dosya, kayit)
    return f


def geri_testleri():
    print("— geri yükleme biçim denetimi")
    yol = kd._yol(kd.KARAR)
    yedekler = sorted(glob.glob(os.path.join(kd._yol(kd.YEDEK_KLASOR), "claude_karar.*.json")))
    kaynak = yedekler[0]
    kd.geri_yukle(kaynak)
    with open(kaynak, "rb") as a, open(yol, "rb") as b:
        bak("geçerli yedek: bayt bayt aynı geri yüklendi", a.read() == b.read())
    dn = kd.denetle(sessiz=True)
    bak("geri yükleme sonrası denetim temiz + işaret tamam", not dn["hata"] and not _karar_uyari(dn)
        and kd._checkpoint_oku()[kd.KARAR]["asama"] == "tamam", dn)
    bak("geri yükleme günlüğe yazıldı", any(g["islem"] == "geri" for g in _gunluk()))
    tmp = os.path.dirname(yol)
    kotu = {"bicim": json.dumps({"kirp/a.jpg|X": {"dogru": True}}, ensure_ascii=False),        # neden yok
            "anahtar": json.dumps({"yanlis_anahtar": {"dogru": True, "neden": "x"}}),
            "json_degil": "{bozuk",
            "liste": json.dumps([{"a": 1}]),
            "utf8_degil": None}
    for ad, metin in kotu.items():
        p = os.path.join(tmp, f"kotu_{ad}.json")
        with open(p, "wb") as f:
            f.write(metin.encode("utf-8") if metin is not None else b"\xff\xfe{}")
        once = _sha(yol)
        try:
            kd.geri_yukle(p)
            red = False
        except kd.KararHatasi:
            red = True
        bak(f"bozuk yedek ({ad}) reddedildi, dosya değişmedi", red and _sha(yol) == once)
    print("— fsync hatası (yazım ortasında kesinti)")
    once = _sha(yol)
    asil = os.fsync

    sayac = [0]

    def bozuk_fsync(fd):                       # 1. fsync = işaret 'yaziliyor', 2. fsync = karar dosyası
        sayac[0] += 1
        if sayac[0] >= 2:
            raise OSError("disk hatası (benzetim)")
        return asil(fd)
    hedef_kaynak = yedekler[-1]
    os.fsync = bozuk_fsync
    try:
        kd.geri_yukle(hedef_kaynak)
        hata = False
    except OSError:
        hata = True
    finally:
        os.fsync = asil
    bak("fsync hatası yükseldi, dosya değişmedi", hata and _sha(yol) == once)
    bak("geçici dosya kalmadı", not glob.glob(os.path.join(tmp, "*.tmp")), glob.glob(os.path.join(tmp, "*.tmp")))
    with kd._Kilit(yol):
        durum = kd.kurtar(kd.KARAR)
    bak("kurtar -> 'yazilmamis' (eski hâl korunmuş)", durum == "yazilmamis" and _sha(yol) == once, durum)
    print("— beklenmeyen hâl")
    kd._checkpoint_yaz(kd.KARAR, {"islem_id": "x", "asama": "yaziliyor", "sha_once": "a" * 64,
                                  "sha_hedef": "b" * 64, "gunluk": []})
    try:
        with kd._Kilit(yol):
            kd.kurtar(kd.KARAR)
        bak("ne önceki ne hedef sha -> KararHatasi (sessizce kapatılmaz)", False)
    except kd.KararHatasi:
        bak("ne önceki ne hedef sha -> KararHatasi (sessizce kapatılmaz)", True)
    kd._checkpoint_yaz(kd.KARAR, {"islem_id": "x", "asama": "tamam"})


def main():
    gercek = d.KLASOR
    canli = [os.path.join(gercek, n) for n in kd.DOSYALAR + (kd.OZET, kd.GUNLUK, kd.CHECKPOINT)]
    once = {p: _sha(p) for p in canli}
    tmp = tempfile.mkdtemp(prefix="karar_kurtar_")
    try:
        d.KLASOR = tmp
        print("— biçim")
        ornek = {"kirp/a.jpg|ÇAĞ": {"dogru": True, "neden": "ğüşıöç"}, "__birlestir__": [["kirp/a.jpg", "kirp/b.jpg"]]}
        p = os.path.join(tmp, "bicim.json")
        d._yaz_json(p, ornek)
        with open(p, "rb") as f:
            bak("_json_bayt == dukkan_oku._yaz_json (bayt bayt)", f.read() == kd._json_bayt(ornek))
        t = kd.Toplu("kurtar_test")
        t.ekle("kirp/ilk.jpg|İLK", {"dogru": True, "neden": "başlangıç"})
        r = t.yaz()
        bak("ilk yazım: işaret tamam, kurtarma 'yok'", r.get("kurtarma") == "yok"
            and kd._checkpoint_oku()[kd.KARAR]["asama"] == "tamam")
        senaryo(1, "atomik yazımdan önce", "_atomik_yaz", yazim_oncesi, "yazilmamis")
        senaryo(2, "yazımdan sonra, günlükten önce", "_gunluge", gunluk_oncesi, "tamamlandi")
        senaryo(3, "günlükten sonra, işaret 'tamam'dan önce", "_checkpoint_yaz", tamam_oncesi, "tamamlandi")
        geri_testleri()
        bak("geçici klasörde .tmp kalmadı", not glob.glob(os.path.join(tmp, "*.tmp")))
    finally:
        d.KLASOR = gercek
        shutil.rmtree(tmp, ignore_errors=True)
    degisen = [os.path.basename(p) for p in canli if _sha(p) != once[p]]
    bak("canlı karar dosyaları / özet / günlük / işaret SHA256 değişmedi", not degisen, degisen)
    print(f"SONUÇ: karar kurtarma {sum(SONUC)}/{len(SONUC)} geçti")
    return 0 if all(SONUC) else 1


if __name__ == "__main__":
    sys.exit(main())
