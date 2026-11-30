# -*- coding: utf-8 -*-
#
# Tabela OKUMA testi — bugünkü okuma / SAM 3 sıkı kırpma / çok açılı (hatta dokunmaz)
# --------------------------------------------------------------------------------
# Örnek: ORNEK_BOS bugün hiç okunamamış + ORNEK_DOLU okunmuş tabela (tohumlu seçim).
# Yöntemler (aynı Yıldırım AI sorusu, tabela_metin.LLM_PROMPT):
#   A  bugünkü     : tabela_metin.json'daki okuma
#   B  sam3        : aynı karede SAM 3'ün tabela sınırıyla sıkı kırpıntı
#   C  cok_gorus   : B + tabelayı gören EK_GORUS başka fotoğraf (SAM 3 sıkı); okumalar
#                    arasından ötekilere en çok benzeyen seçilir (boşlar oy değil)
# Hakem: kullanıcı (tabela_hakem.py), her FARKLI okuma için doğru / kısmen / yanlış.
#
# Adımlar:
#   python tabela_okuma_test.py hazirla          örnek + ek fotoğraflar (Mapillary)
#   C:\yv\Scripts\python.exe tabela_sam3_test.py SAM 3 sıkı kırpıntılar
#   python tabela_okuma_test.py oku              Yıldırım AI okumaları
#   python tabela_hakem.py                       -> http://127.0.0.1:8002
#   python tabela_okuma_test.py rapor
#
# Klasör: _egitim/tabela_test/  (ornek.json, kare/, siki/, hakem.json)

import difflib
import json
import os
import random

import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

from PIL import Image

import sokak
import tabela_boyut
import tabela_metin
from kova_turu import _aci_fark, _graph

_KOKIN = os.path.dirname(os.path.abspath(__file__))
KLASOR = os.path.join(_KOKIN, "_egitim", "tabela_test")
ORNEK_YOL = os.path.join(KLASOR, "ornek.json")
SAM3_YOL = os.path.join(KLASOR, "sam3.json")
HAKEM_YOL = os.path.join(KLASOR, "hakem.json")
KARE_KLASOR = os.path.join(KLASOR, "kare")
ORNEK_BOS, ORNEK_DOLU = 40, 40
EK_GORUS = 2
ESZAMANLI = 4
TOHUM = 11


def _oku_json(yol):
    if os.path.exists(yol):
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _yaz(yol, veri):
    gecici = yol + ".tmp"
    with open(gecici, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=1)
    os.replace(gecici, yol)


def _ek_gorusler(nid, lon, lat, deger, ana_foto):
    """tabela_boyut.tabela_olc ile aynı yön eşleşmesi; ana fotoğraf dışındaki en büyük görüşler."""
    ozellik = _graph(nid, fields="images")
    fotolar = (ozellik or {}).get("images", {}).get("data", [])
    fotolar.sort(key=lambda p: sokak.mesafe_m(*p["geometry"]["coordinates"], lon, lat))
    adaylar = []
    for p in fotolar[:tabela_boyut.ADAY_FOTO]:
        if p["id"] == ana_foto:
            continue
        f = tabela_boyut._foto_kutulari(p["id"])
        if not f:
            continue
        yon = sokak.yon_derece(f["g"][0], f["g"][1], lon, lat)
        uygun = [k for k in f["kutular"].get(deger, [])
                 if _aci_fark(((k[0] + k[2]) / 2 - 0.5) * 360 + f["pusula"], yon) <= tabela_boyut.YON_TOLERANS]
        if uygun:
            k = max(uygun, key=lambda k: k[2] - k[0])
            if (k[2] - k[0]) * f["w"] >= tabela_metin.MIN_KUTU_PX:
                adaylar.append((k[2] - k[0], p["id"], k))
    gorusler = []
    for _, foto_id, kutu in sorted(adaylar, reverse=True)[:EK_GORUS]:
        img = tabela_metin._foto_indir(foto_id)
        if img is None:
            continue
        yol = os.path.join(KARE_KLASOR, f"{nid}_{foto_id}.jpg")
        tabela_metin._kirp(img, kutu).save(yol, quality=85)
        gorusler.append({"foto_id": foto_id, "kare": os.path.relpath(yol, _KOKIN)})
    return gorusler


def hazirla():
    os.makedirs(KARE_KLASOR, exist_ok=True)
    metin = _oku_json(tabela_metin.SONUC_YOL)
    boyut = _oku_json(tabela_boyut.SONUC_YOL)
    tabela_boyut._foto.update(_oku_json(tabela_boyut.FOTO_YOL))     # tespit kutuları önbellekte
    tamam = sorted(k for k, v in metin.items() if v.get("durum") == "tamam" and boyut.get(k, {}).get("foto_id"))
    bos = [k for k in tamam if not (metin[k].get("metin") or "").strip()]
    dolu = [k for k in tamam if (metin[k].get("metin") or "").strip()]
    rnd = random.Random(TOHUM)
    secim = rnd.sample(bos, ORNEK_BOS) + rnd.sample(dolu, ORNEK_DOLU)

    db = sqlite3.connect(tabela_boyut.DB_YOL)
    yer = {r[0]: r[1:] for r in db.execute("SELECT id, lon, lat, tur FROM nesneler")}
    db.close()
    ornek = _oku_json(ORNEK_YOL)

    def tek(k):
        lon, lat, tur = yer[k]
        ek = _ek_gorusler(k, lon, lat, tabela_boyut.TABELA_DEGERLERI[tur], boyut[k]["foto_id"])
        return k, {"grup": "bos" if k in bos else "dolu", "tur": tur,
                   "ana_kare": metin[k]["kare"], "A": metin[k].get("metin") or "",
                   "gorusler": ek}

    eksik = [k for k in secim if k not in ornek]
    with ThreadPoolExecutor(ESZAMANLI) as ex:
        for n, f in enumerate(as_completed([ex.submit(tek, k) for k in eksik]), 1):
            try:
                k, v = f.result()
                ornek[k] = v
            except Exception as e:
                print("  hata:", e)
            if n % 10 == 0 or n == len(eksik):
                _yaz(ORNEK_YOL, ornek)
                print(f"  {n}/{len(eksik)}")
    from collections import Counter
    print("ek görüş sayısı:", dict(Counter(len(v["gorusler"]) for v in ornek.values())))


def _llm(yol):
    with Image.open(os.path.join(_KOKIN, yol)) as im:
        r = tabela_metin._oku(im.convert("RGB"), easy=False)
    return {"metin": r["metin"], "isletme_adi": r.get("isletme_adi", ""), "girdi": yol}


def oku():
    ornek = _oku_json(ORNEK_YOL)
    sam3 = _oku_json(SAM3_YOL)
    isler = []                                   # (hedef sözlük, anahtar, girdi)
    for k, v in ornek.items():
        anah = [("B", k, v["ana_kare"])] + [(f"C{i}", f"{k}_{g['foto_id']}", g["kare"])
                                              for i, g in enumerate(v["gorusler"])]
        for alan, s3_anahtar, kare in anah:
            girdi = (sam3.get(s3_anahtar) or {}).get("kirp") or kare
            if (v.get(alan) or {}).get("girdi") != girdi:
                isler.append((v, alan, girdi))
    print(f"Yıldırım AI: {len(isler)} okuma")

    def tek(v, alan, girdi):
        try:
            v[alan] = _llm(girdi)
        except Exception as e:
            v[alan] = {"metin": "", "hata": str(e)[:200], "girdi": None}

    with ThreadPoolExecutor(ESZAMANLI) as ex:
        for n, _ in enumerate(as_completed([ex.submit(tek, *i) for i in isler]), 1):
            if n % 20 == 0 or n == len(isler):
                _yaz(ORNEK_YOL, ornek)
                print(f"  {n}/{len(isler)}")
    print("hata:", sum(1 for v in ornek.values() for a in v if a[:1] in "BC" and isinstance(v[a], dict) and v[a].get("hata")))


def cok_gorus_sec(metinler):
    """Boş olmayan okumalardan ötekilere en çok benzeyeni (eşitlikte uzun olanı)."""
    dolu = [m for m in metinler if (m or "").strip()]
    if not dolu:
        return ""
    if len(dolu) == 1:
        return dolu[0]
    def puan(m):
        return sum(difflib.SequenceMatcher(None, m.lower(), o.lower()).ratio() for o in dolu if o is not m)
    return max(dolu, key=lambda m: (puan(m), len(m)))


def adaylar(v):
    """Yöntem -> okunan metin."""
    c = [v[a]["metin"] for a in sorted(v) if a.startswith("C") and isinstance(v[a], dict)]
    sonuc = {"A": v["A"], "B": (v.get("B") or {}).get("metin", ""),
             "C": cok_gorus_sec([(v.get("B") or {}).get("metin", "")] + c)}
    for anahtar, sik, cok in (("Q", "D", "E"), ("G", "F", "H")):   # Qwen / Gemma (tabela_model_karsilastir.py)
        q = v.get(anahtar)
        if q:
            qb = (q.get("B") or {}).get("metin", "")
            qc = [q[a].get("metin", "") for a in sorted(q) if a.startswith("C")]
            sonuc.update({sik: qb, cok: cok_gorus_sec([qb] + qc)})
    return sonuc


def rapor():
    from collections import Counter
    ornek = _oku_json(ORNEK_YOL)
    hakem = _oku_json(HAKEM_YOL)            # {tabela_id: {normalize_metin: "dogru|kismen|yanlis"}}
    sonuc = {y: Counter() for y in "ABCDEFH"}
    grup_sonuc = {(y, g): Counter() for y in "ABCDEFH" for g in ("bos", "dolu")}
    eksik = 0
    for k, v in ornek.items():
        for y, m in adaylar(v).items():
            if not (m or "").strip():
                karar = "okunamadi"
            else:
                karar = hakem.get(k, {}).get(m.strip())
                if karar is None:
                    eksik += 1
                    continue
            sonuc[y][karar] += 1
            grup_sonuc[(y, v["grup"])][karar] += 1
    ad = {"A": "bugünkü", "B": "SAM 3 sıkı kırpma", "C": "çok açılı",
          "D": "Qwen sıkı", "E": "Qwen çok açılı", "F": "Gemma sıkı", "H": "Gemma çok açılı"}
    yontemler = [y for y in "ABCDEFH" if sum(sonuc[y].values())]
    print(f"Hakem: kullanıcı · {len(ornek)} tabela · değerlendirilmemiş okuma: {eksik}")
    print(f"{'yöntem':<20}{'doğru':>7}{'kısmen':>8}{'yanlış':>8}{'okunamadı':>11}")
    for y in yontemler:
        s = sonuc[y]
        print(f"{ad[y]:<20}{s['dogru']:>7}{s['kismen']:>8}{s['yanlis']:>8}{s['okunamadi']:>11}")
    for g, baslik in (("bos", "bugün OKUNAMAYAN 40"), ("dolu", "bugün OKUNMUŞ 40")):
        print(f"\n{baslik}:")
        for y in yontemler:
            s = grup_sonuc[(y, g)]
            print(f"  {ad[y]:<18} doğru {s['dogru']:>3} · kısmen {s['kismen']:>3} · "
                  f"yanlış {s['yanlis']:>3} · okunamadı {s['okunamadi']:>3}")


if __name__ == "__main__":
    {"hazirla": hazirla, "oku": oku, "rapor": rapor}[sys.argv[1] if len(sys.argv) > 1 else "rapor"]()
