# -*- coding: utf-8 -*-
#
# Kova ÇOK AÇILI bakış — aynı kovaya 2 farklı Mapillary fotoğrafından daha bakıp oylama
# ----------------------------------------------------------------------------------
# kova_turu.py her kova için kovanın en büyük göründüğü TEK fotoğrafı kullanıyor.
# Bir açıdan pano gibi görünen nesne başka açıdan tekerlekleriyle konteyner olarak
# seçilebilir. Bu betik her kova için en yakın MLY_ADAY_FOTO fotoğraftan, mevcut
# fotoğraf dışındaki en iyi EK_GORUS kadarını alır (kova_turu ile aynı yön eşleşmesi
# ve kırpma), sonra her görüşü SAM 3 + Yıldırım AI v3 ile değerlendirip oylar.
#
# Adımlar (sırayla):
#   python kova_coklu.py indir     [--hepsi]   ek fotoğrafları indir, kırp (Mapillary)
#   C:\yv\Scripts\python.exe kova_sam3.py --coklu    ek kareleri SAM 3 ile kırp
#   python kova_coklu.py sor       [--hepsi]   ek kareleri Yıldırım AI v3'e sor
#   python kova_coklu.py rapor                 oylama + elle etiketle ölçüm
# --hepsi verilmezse yalnız elle etiketlenmiş kovalar (deneme).
#
# Oylama: görüşler = ana görüş (kova_dogrula.json) + ek görüşler. "goremiyorum"
# oy sayılmaz. Görünen oyların hepsi aynıysa OTOMATİK karar; ayrılık varsa ya da
# hiç görünen oy yoksa İNSAN KONTROLÜ.
#
# Çıktı: _mly_onbellek/kova_coklu.json, _kova_kareler_coklu/<kova_id>_<foto_id>.jpg

import io
import json
import os
import shutil
import sqlite3
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from PIL import Image

import kova_dogrula
import kova_turu
import sokak

_KOKIN = os.path.dirname(os.path.abspath(__file__))
SONUC_YOL = os.path.join(_KOKIN, "_mly_onbellek", "kova_coklu.json")
KARE_KLASOR = os.path.join(_KOKIN, "_kova_kareler_coklu")
# hakem: kural A ile yeniden bakılmış etiketler varsa onlar (elle_etiket.py --kural-a)
ELLE_YOL = next(y for y in (os.path.join(_KOKIN, "_egitim", "elle_etiket_a.json"),
                            os.path.join(_KOKIN, "_egitim", "elle_etiket.json")) if os.path.exists(y))
MLY_ADAY_FOTO = 8         # kovaya en yakın kaç fotoğrafa bakılır (kova_turu: 5)
EK_GORUS = 2              # ana fotoğraf dışında kaç görüş daha
ESZAMANLI = 4
TEKRAR_M = 6.0            # çift sayma: bitişik bulunan kova ile başka kova noktası arası
SURUM = "sam3+yildirim_ai_v3+coklu_gorus"


def _oku(yol):
    if os.path.exists(yol):
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _hedefler(hepsi):
    kova = _oku(kova_dogrula.YEDEK_YOL) or _oku(kova_dogrula.KOVA_TURU_YOL)
    if hepsi:
        return sorted(k for k, v in kova.items() if v.get("kaynak") == "mapillary")
    return sorted(k for k, v in _oku(ELLE_YOL).items() if v in ("cop_kovasi", "cop_degil"))


def _kirp_kaydet(img, kutu, yol):
    """kova_turu.mly_dene ile aynı kırpma."""
    x0, y0, x1, y1 = kutu
    W, H = img.size
    pay = 0.6 * max((x1 - x0) * W, (y1 - y0) * H) + 20
    kirp = img.crop((max(0, x0 * W - pay), max(0, y0 * H - pay),
                     min(W, x1 * W + pay), min(H, y1 * H + pay)))
    if max(kirp.size) < kova_turu.KIRPINTI_MIN_PX:
        o = kova_turu.KIRPINTI_MIN_PX / max(kirp.size)
        kirp = kirp.resize((round(kirp.width * o), round(kirp.height * o)), Image.LANCZOS)
    kirp.save(yol, quality=90)


def ek_gorusler(nid, lon, lat, ana_foto):
    ozellik = kova_turu._graph(nid, fields="images")
    fotolar = (ozellik or {}).get("images", {}).get("data", [])
    fotolar.sort(key=lambda p: sokak.mesafe_m(*p["geometry"]["coordinates"], lon, lat))
    adaylar = []
    for p in fotolar[:MLY_ADAY_FOTO]:
        if p["id"] == ana_foto:
            continue
        a = kova_turu._mly_aday(p["id"], lon, lat)
        if a and a[0] >= kova_turu.MLY_MIN_KUTU_PX:
            adaylar.append((a[0], a[1], a[2], p["id"]))
    gorusler = []
    for kutu_px, kutu, f, foto_id in sorted(adaylar, key=lambda a: -a[0])[:EK_GORUS]:
        r = requests.get(f["thumb_original_url"], timeout=120)
        r.raise_for_status()
        yol = os.path.join(KARE_KLASOR, f"{nid}_{foto_id}.jpg")
        _kirp_kaydet(Image.open(io.BytesIO(r.content)).convert("RGB"), kutu, yol)
        gorusler.append({"foto_id": foto_id, "kutu_px": round(kutu_px),
                         "mesafe_m": round(f["mesafe"], 1), "kare": os.path.relpath(yol, _KOKIN)})
    return gorusler


def indir(hepsi):
    os.makedirs(KARE_KLASOR, exist_ok=True)
    sonuc = _oku(SONUC_YOL)
    kova = _oku(kova_dogrula.YEDEK_YOL) or _oku(kova_dogrula.KOVA_TURU_YOL)
    hedef = [k for k in _hedefler(hepsi) if k not in sonuc and kova.get(k, {}).get("kaynak") == "mapillary"]
    db = sqlite3.connect(kova_turu.DB_YOL)
    konum = {r[0]: (r[1], r[2]) for r in db.execute("SELECT id, lon, lat FROM nesneler")}
    db.close()
    print(f"ek görüş indirilecek: {len(hedef)} kova")
    with ThreadPoolExecutor(ESZAMANLI) as ex:
        isler = {ex.submit(ek_gorusler, k, *konum[k], kova[k].get("foto_id")): k
                 for k in hedef if k in konum}
        for n, f in enumerate(as_completed(isler), 1):
            k = isler[f]
            try:
                sonuc[k] = {"gorusler": f.result()}
            except Exception as e:
                print(f"  {k}: hata {e}")             # yazılmaz, sonra yeniden denenir
            if n % 10 == 0 or n == len(isler):
                kova_dogrula._yaz(SONUC_YOL, sonuc)
                print(f"  {n}/{len(isler)}")
    print("ek görüş sayısı:", dict(Counter(len(sonuc[k]["gorusler"]) for k in hedef if k in sonuc)))


def sor(hepsi):
    sonuc = _oku(SONUC_YOL)
    sam3 = _oku(os.path.join(_KOKIN, "_mly_onbellek", "kova_sam3_coklu.json"))
    isler = []
    for k in _hedefler(hepsi):
        for g in sonuc.get(k, {}).get("gorusler", []):
            anahtar = f"{k}_{g['foto_id']}"
            girdi = (sam3.get(anahtar) or {}).get("kirp") or g["kare"]
            if g.get("ai", {}).get("girdi") != girdi or g["ai"].get("durum") == "hata":
                isler.append((g, os.path.join(_KOKIN, girdi)))
    print(f"Yıldırım AI v3: {len(isler)} ek görüş sorulacak")

    def tek(g, girdi):
        rel = os.path.relpath(girdi, _KOKIN)
        try:
            c = kova_dogrula._sor(girdi)
            s = kova_turu._sonuc(c, girdi=rel)
            b = str(c.get("bicim", "")).strip().lower()
            s["tip"] = b if s["durum"] == "tamam" and b in kova_dogrula.BICIM_AD else None
        except Exception as e:
            s = {"durum": "hata", "hata": str(e)[:200], "girdi": rel}
        g["ai"] = s

    with ThreadPoolExecutor(ESZAMANLI) as ex:
        for n, _ in enumerate(as_completed([ex.submit(tek, g, y) for g, y in isler]), 1):
            if n % 20 == 0 or n == len(isler):
                kova_dogrula._yaz(SONUC_YOL, sonuc)
                print(f"  {n}/{len(isler)}")


def oyla(ana, ek):
    """ana: kova_dogrula sonucu; ek: ek görüşlerin AI sonuçları -> (karar, otomatik_mi, oylar)."""
    oylar = [s["durum"] for s in [ana] + ek if s and s.get("durum") in ("tamam", "cop_degil")]
    if not oylar:
        return "gorunmuyor", False, oylar
    say = Counter(oylar)
    karar = "tamam" if say["tamam"] >= say["cop_degil"] else "cop_degil"
    return karar, len(say) == 1, oylar


def rapor():
    elle = {k: v for k, v in _oku(ELLE_YOL).items() if v in ("cop_kovasi", "cop_degil")}
    ana = _oku(kova_dogrula.SONUC_YOL)
    coklu = _oku(SONUC_YOL)
    eski = _oku(kova_dogrula.YEDEK_YOL) or _oku(kova_dogrula.KOVA_TURU_YOL)
    ikili = lambda d: "cop_kovasi" if d == "tamam" else "cop_degil"     # noqa: E731

    satirlar = {"bugünkü (AI v1, tek görüş)": {}, "SAM3+AI v3, tek görüş": {},
                "SAM3+AI v3, çok görüş": {}}
    otomatik = {}
    for k in elle:
        satirlar["bugünkü (AI v1, tek görüş)"][k] = ikili(eski[k]["durum"])
        if k in ana:
            satirlar["SAM3+AI v3, tek görüş"][k] = ikili(ana[k]["durum"])
            ek = [g.get("ai") for g in coklu.get(k, {}).get("gorusler", [])]
            karar, oto, _ = oyla(ana[k], ek)
            satirlar["SAM3+AI v3, çok görüş"][k] = ikili(karar)
            otomatik[k] = oto

    print(f"Hakem: elle etiket ({len(elle)} kare, kural A)")
    print(f"{'yöntem':<28}{'doğru %':>8}  {'yanlış kova yakalama':>21}  {'gerçek kova kaybı':>18}")
    for ad, karar in satirlar.items():
        m = Counter((elle[k], karar[k]) for k in karar)
        n = sum(m.values())
        dogru = m[("cop_kovasi", "cop_kovasi")] + m[("cop_degil", "cop_degil")]
        print(f"{ad:<28}{100 * dogru / n:>8.1f}  "
              f"{m[('cop_degil', 'cop_degil')]:>13}/{m[('cop_degil', 'cop_degil')] + m[('cop_degil', 'cop_kovasi')]:<7}  "
              f"{m[('cop_kovasi', 'cop_degil')]:>10}/{m[('cop_kovasi', 'cop_kovasi')] + m[('cop_kovasi', 'cop_degil')]}")
    oto = [k for k, v in otomatik.items() if v]
    cok = satirlar["SAM3+AI v3, çok görüş"]
    if oto:
        dogru = sum(cok[k] == elle[k] for k in oto)
        print(f"\nOtomatik karar (bütün görünen oylar aynı): {len(oto)}/{len(otomatik)} kare "
              f"(%{100 * len(oto) / len(otomatik):.0f}) · doğruluk %{100 * dogru / len(oto):.1f}")
        print(f"İnsan kontrolüne giden: {len(otomatik) - len(oto)} kare")
    print("görüş sayısı:", dict(Counter(1 + len(coklu.get(k, {}).get("gorusler", [])) for k in elle)))


def _bitisik_mi(kova_id, kare, sam3_ana):
    """Ana görüşte SAM 3'ün seçtiği kova kutusu karenin tam ortasını İÇERMİYORSA
    (kural A: ortadaki nesne başka, kova yanında) True. kutu, kare koordinatında."""
    s = sam3_ana.get(kova_id) or {}
    if not s.get("kutu") or not kare:
        return False
    with Image.open(os.path.join(_KOKIN, kare)) as im:
        W, H = im.size
    x0, y0, x1, y1 = s["kutu"]
    return not (x0 <= W / 2 <= x1 and y0 <= H / 2 <= y1)


def uygula():
    """Oylamayla son karar + çift sayma kontrolü -> kova_turu.json.
    Çift sayma (kural A): kova yalnız ortanın YANINDA bulunduysa ve TEKRAR_M içinde
    kendi ortasında kova olan başka bir kova noktası varsa, aynı fiziksel kovadır ->
    durum 'tekrar' (sayılmaz)."""
    kova = _oku(kova_dogrula.KOVA_TURU_YOL)
    ana = _oku(kova_dogrula.SONUC_YOL)
    coklu = _oku(SONUC_YOL)
    sam3_ana = _oku(os.path.join(_KOKIN, "_mly_onbellek", "kova_sam3.json"))
    hatali = [k for k, v in coklu.items() for g in v.get("gorusler", [])
              if g.get("ai", {}).get("durum") in (None, "hata")]
    if hatali:
        print(f"{len(hatali)} ek görüş sorulmamış/hatalı; önce: python kova_coklu.py sor --hepsi")
        return
    if not os.path.exists(kova_dogrula.YEDEK_YOL):
        shutil.copy2(kova_dogrula.KOVA_TURU_YOL, kova_dogrula.YEDEK_YOL)

    once = Counter(v["durum"] for v in kova.values())
    for k, v in kova.items():
        if k not in ana:
            continue
        ek = [g.get("ai") for g in coklu.get(k, {}).get("gorusler", [])]
        karar, oto, oylar = oyla(ana[k], ek)
        # öznitelikler: kararla aynı oyu veren ilk görüşten (önce ana görüş)
        kaynak = next((s for s in [ana[k]] + ek if s and s.get("durum") == karar), ana[k])
        v.update({
            "durum": karar, "kategori": kaynak.get("kategori") if karar == "tamam" else None,
            "tip": kaynak.get("tip") if karar == "tamam" else None,
            "nesne": kaynak.get("nesne"), "renk": kaynak.get("renk"), "yazi": kaynak.get("yazi"),
            "oylar": oylar, "inceleme": not oto, "dogrulama": SURUM,
            # kanıt karesi: kararı veren görüşün (çoğu SAM 3 sıkı) kırpıntısı
            "kanit_kare": kaynak.get("girdi") or v.get("kare"),
            "bitisik": karar == "tamam" and _bitisik_mi(k, v.get("kare"), sam3_ana),
        })
        v.pop("tekrar_of", None)

    db = sqlite3.connect(kova_turu.DB_YOL)
    konum = {r[0]: (r[1], r[2]) for r in db.execute("SELECT id, lon, lat FROM nesneler")}
    db.close()
    merkez = [k for k, v in kova.items() if v["durum"] == "tamam" and not v.get("bitisik") and k in konum]
    tekrar = 0
    for k, v in kova.items():
        if v["durum"] != "tamam" or not v.get("bitisik") or k not in konum:
            continue
        yakin = min(((sokak.mesafe_m(*konum[k], *konum[m]), m) for m in merkez if m != k),
                    default=None)
        if yakin and yakin[0] <= TEKRAR_M:
            v["durum"], v["tekrar_of"] = "tekrar", yakin[1]
            tekrar += 1
    kova_dogrula._yaz(kova_dogrula.KOVA_TURU_YOL, kova)

    sonra = Counter(v["durum"] for v in kova.values())
    print("önce:", dict(once.most_common()))
    print("sonra:", dict(sonra.most_common()))
    print(f"çift sayma nedeniyle düşülen: {tekrar} · insan kontrolü önerilen: "
          f"{sum(1 for v in kova.values() if v.get('inceleme'))}")
    print("kategori:", dict(Counter(v.get("kategori") for v in kova.values() if v["durum"] == "tamam").most_common()))
    print("biçim:", dict(Counter(v.get("tip") for v in kova.values() if v["durum"] == "tamam").most_common()))
    print("Şimdi: python mapillary_envanter.py")


if __name__ == "__main__":
    adim = sys.argv[1] if len(sys.argv) > 1 else "rapor"
    hepsi = "--hepsi" in sys.argv
    {"indir": lambda: indir(hepsi), "sor": lambda: sor(hepsi), "rapor": rapor,
     "uygula": uygula}[adim]()
