# -*- coding: utf-8 -*-
import os as _os, sys as _sys  # arac/ altına taşındı (2026-11-30): proje kökü yola eklenir, yollar kökten
_ARAC_KOK = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _ARAC_KOK)
#
# KOVA + TABELA dedektörü (YOLO) — veri birleştirme ve eğitim (C:\yv, GPU)
# ----------------------------------------------------------------------
# Sınıflar: 0 kova, 1 tabela. Biçim (metal konteyner, direk…) ayrı bir sınıflandırıcıda
# (nadir biçimler — yeraltı, park, çan — için yeterli örnek yok; o kararı şimdilik Yıldırım AI verir).
#
# Kaynaklar:
#   Yıldırım (canli_ilce.py, SAM 3 öğretmen + takip):  C:\yolveri\canli
#       kova kutuları yolo_kova_temizle.py ile Yıldırım AI'dan geçti: "kova değil" -> kutu silinir,
#       "göremiyorum"/hata -> görüntü atılır (belirsiz). Tabela kutuları olduğu gibi.
#   B esera trash-bin (CC BY 4.0) -> kova           D cse428 signboard v8 (CC BY 4.0) -> tabela
#   E mayank signboard (CC BY 4.0) -> tabela, YALNIZ D'de olmayan görüntüler (dHash)
#   C litter-bin: özgün etiketler bozuk -> yalnız SAM 3 etiketleri (sam3_etiketle.py, kova + tabela)
#   Dış setlerde öteki sınıf SAM 3 ile tamamlanır (B: tabela; D, E: kova)
# Doğrulama YALNIZ Yıldırım: her dizinin güzergâh sırasındaki son VAL_ORAN'ı (eğitimden mekânca ayrık).
# Sınır: SAM 3 ek etiketleri doğrulanmadı (eşik 0.5, karıştırıcı bastırma); yanlış/eksik olabilir.
#
# Kullanım: C:\yv\Scripts\python.exe yolo_egit.py veri
#           C:\yv\Scripts\python.exe yolo_egit.py egit [--epochs=80] [--model=yolo11s.pt] [--ad=ilk]

import json
import os
import shutil
import sys
from collections import Counter

from PIL import Image

import canli_yollari

KOK = r"C:\yolveri"
CANLI = os.path.join(KOK, "canli")
DIS = os.path.join(KOK, "dis")
BIRLESIK = os.path.join(KOK, "birlesik")
SECIM_YOL = os.path.join(canli_yollari.calisma("yildirim"), "kare_secimi.json")   # _arsiv/canli_eski/yildirim
VAL_ORAN = 0.2
SINIFLAR = ["kova", "tabela"]


def _bagla(kaynak, hedef):
    try:
        os.link(kaynak, hedef)                    # aynı diskte kopya yerine sabit bağlantı
    except OSError:
        shutil.copy2(kaynak, hedef)


def _dhash(p, n=8):
    im = Image.open(p).convert("L").resize((n + 1, n))
    px = list(im.getdata())
    return sum(1 << i for i in range(n * n) if px[(i // n) * (n + 1) + i % n] > px[(i // n) * (n + 1) + i % n + 1])


def _ekle(bolum, gorsel, satirlar, onek, sayac, ortu=None):
    """ortu: [x0,y0,x1,y1] oran kutuları — belirsiz bölge griyle örtülür (model ne nesne ne arka plan öğrenir).
    2026-11-11 görsel kontrol: tek modelli silinen kovaların ~%20-25'i gerçek kova; silmek yerine örtülür."""
    ad = f"{onek}_{os.path.splitext(os.path.basename(gorsel))[0]}"
    uz = os.path.splitext(gorsel)[1].lower()
    if ortu:
        from PIL import ImageDraw
        im = Image.open(gorsel).convert("RGB")
        W, H = im.size
        d = ImageDraw.Draw(im)
        for b in ortu:
            px, py = 0.08 * (b[2] - b[0]), 0.08 * (b[3] - b[1])
            d.rectangle([(b[0] - px) * W, (b[1] - py) * H, (b[2] + px) * W, (b[3] + py) * H], fill=(114, 114, 114))
        im.save(os.path.join(BIRLESIK, bolum, "images", ad + ".jpg"), quality=92)
        sayac[(bolum, onek, "ortulen_bolge")] += len(ortu)
    else:
        _bagla(gorsel, os.path.join(BIRLESIK, bolum, "images", ad + uz))
    with open(os.path.join(BIRLESIK, bolum, "labels", ad + ".txt"), "w") as f:
        f.write("".join(s + "\n" for s in satirlar))
    for s in satirlar:
        sayac[(bolum, onek, SINIFLAR[int(s.split()[0])])] += 1
    sayac[(bolum, onek, "görüntü")] += 1


def _dis_set(ad):
    """-> (görüntü, özgün etiketler, SAM 3 ek etiketleri (sam3_etiketle.py; yoksa None))"""
    for d, _, fs in os.walk(os.path.join(DIS, ad)):
        if os.path.basename(d) == "images":
            for f in fs:
                g = os.path.join(d, f)
                e = os.path.join(os.path.dirname(d), "labels", os.path.splitext(f)[0] + ".txt")
                ek = os.path.join(DIS, ad, "sam3_ek", os.path.splitext(f)[0] + ".txt")
                yield (g, [s.split() for s in open(e).read().split("\n") if s.strip()] if os.path.exists(e) else [],
                       [s.strip() for s in open(ek).read().split("\n") if s.strip()] if os.path.exists(ek) else None)


def _iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    i = ix * iy
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i + 1e-9)


def _xyxy(p):
    x, y, w, h = map(float, p[1:5])
    return [x - w / 2, y - h / 2, x + w / 2, y + h / 2]


def _hakem_uygula(gorsel, satirlar, kararlar, sayac):
    """yolo_uzlasma.py karar: kullanıcı + Claude uzlaşmasıyla kutu sil / ekle / sınıf değiştir.
    Dönüş None -> görüntü atılır (çelişki ya da ikisi de emin değil)."""
    if any(k["islem"] == "goruntu_at" for k in kararlar):
        sayac["hakem_goruntu_atildi"] += 1
        return None
    W, H = Image.open(gorsel).size
    satirlar = [s.split() for s in satirlar]
    for k in kararlar:
        b = k["kutu_px"]
        kb = [b[0] / W, b[1] / H, b[2] / W, b[3] / H]
        en = max(((i, _iou(kb, _xyxy(p))) for i, p in enumerate(satirlar)), key=lambda t: t[1], default=(None, 0))
        if k["islem"] == "sil" and en[1] >= 0.3:
            satirlar.pop(en[0])
            sayac["hakem_sil"] += 1
        elif k["islem"] == "sinif" and en[1] >= 0.3:
            satirlar[en[0]][0] = str(SINIFLAR.index(k["nihai"]))
            sayac["hakem_sinif"] += 1
        elif k["islem"] in ("ekle", "kalsin") and en[1] < 0.3:   # kalsin: uzlaşma sildiyse geri koy
            satirlar.append([str(SINIFLAR.index(k["nihai"])), f"{(kb[0] + kb[2]) / 2:.6f}", f"{(kb[1] + kb[3]) / 2:.6f}",
                             f"{kb[2] - kb[0]:.6f}", f"{kb[3] - kb[1]:.6f}"])
            sayac["hakem_ekle"] += 1
    return [" ".join(p) for p in satirlar]


def veri():
    shutil.rmtree(BIRLESIK, ignore_errors=True)
    for b in ("train", "val"):
        os.makedirs(os.path.join(BIRLESIK, b, "images")), os.makedirs(os.path.join(BIRLESIK, b, "labels"))
    sayac = Counter()

    # 1) Yıldırım: güzergâh sırası -> son %20 doğrulama
    secim = json.load(open(SECIM_YOL, encoding="utf-8"))
    sira = {g: (d, i / max(1, len(k) - 1)) for d, k in secim.items() for i, g in enumerate(k)}
    ai = json.load(open(os.path.join(CANLI, "kova_ai.json"), encoding="utf-8"))
    # 2026-11-11 uzlaşma (yolo_uzlasma.py): hakem kararları + eski YOLO tahmini. kova_ai'de olmayan (ilçe
    # taraması) görüntülerde SAM kova etiketi YALNIZ eski YOLO da orada kova bulduysa kalır (hakem: SAM-yalnız
    # kovaların ~%70'i yanlış).
    kok = _ARAC_KOK
    hakem = json.load(open(os.path.join(kok, "_egitim", "hakem_karar.json"), encoding="utf-8"))         if os.path.exists(os.path.join(kok, "_egitim", "hakem_karar.json")) else {}
    tahmin_yol = os.path.join(CANLI, "yolo_ilk_tahmin.json")
    tahmin = json.load(open(tahmin_yol)) if os.path.exists(tahmin_yol) else {}
    atilan = Counter()
    for f in sorted(os.listdir(os.path.join(CANLI, "images"))):
        ad = f[:-4]
        fid = ad.rsplit("_", 1)[0]
        satirlar, belirsiz, ortu = [], False, []
        for i, s in enumerate(open(os.path.join(CANLI, "labels", ad + ".txt")).read().split("\n")):
            p = s.split()
            if len(p) != 5:
                continue
            if p[0] == "0":
                d = ai.get(f"{ad}#{i}", {}).get("durum")
                if d == "cop_degil":
                    atilan["kova_degil_silindi"] += 1
                    continue
                if d is None and f in tahmin:     # ilçe taraması: YOLO+SAM uzlaşması
                    if any(t[0] == 0 and _iou(t[2:6], _xyxy(p)) >= 0.3 for t in tahmin[f]):
                        atilan["kova_uzlasma_kaldi"] += 1
                    else:
                        atilan["kova_tek_model_ortuldu"] += 1
                        ortu.append(_xyxy(p))
                        continue
                elif d != "tamam" and f not in hakem:
                    belirsiz = True
            satirlar.append(s.strip())
        if f in hakem:
            satirlar = _hakem_uygula(os.path.join(CANLI, "images", f), satirlar, hakem[f], atilan)
            if satirlar is None:
                continue
            belirsiz = False
        if belirsiz:
            atilan["belirsiz_goruntu_atildi"] += 1
            continue
        if any(k.get("tur") == 4 for k in hakem.get(f, [])):   # tur 4 = TARAFSIZ SINAV (yolo_uzlasma.py sinav)
            atilan["tur4_sinav_ayrildi"] += 1
            continue
        if ortu:   # hakemin "kova" dediği kutu örtülmez; yarısından çoğu örtü altında kalan etiket atılır
            kova = [_xyxy(x.split()) for x in satirlar if x.split()[0] == "0"]
            ortu = [o for o in ortu if not any(_iou(o, k) >= 0.3 for k in kova)]

            def _ortulu(e, o):
                ix = max(0, min(e[2], o[2]) - max(e[0], o[0]))
                iy = max(0, min(e[3], o[3]) - max(e[1], o[1]))
                return ix * iy > 0.5 * (e[2] - e[0]) * (e[3] - e[1])
            satirlar = [x for x in satirlar if not any(_ortulu(_xyxy(x.split()), o) for o in ortu)]
        bolum = "val" if sira.get(fid, ("", 0))[1] >= 1 - VAL_ORAN else "train"
        _ekle(bolum, os.path.join(CANLI, "images", f), satirlar, "yildirim", sayac, ortu)

    # Dış setlerde öteki sınıf SAM 3 ile eklenir (sam3_etiketle.py); ek etiketi olmayan görüntü
    # alınmaz (öteki sınıf etiketsiz kalır -> "arka plan" diye yanlış öğrenilir).
    def ek_sinif(ek, sinif):
        return [s for s in ek if s.split()[0] == sinif]

    # 2) B kova (+ SAM 3 tabela)
    for g, et, ek in _dis_set("B_trashbin_esera"):
        if ek is None:
            atilan["B_ek_yok"] += 1
            continue
        _ekle("train", g, [" ".join(["0"] + p[1:5]) for p in et if len(p) >= 5] + ek_sinif(ek, "1"), "B", sayac)
    # 3) D tabela, 4) E tabela (D'de olmayanlar) (+ SAM 3 kova)
    d_hash = set()
    for g, et, ek in _dis_set("D_signboard_cse428"):
        d_hash.add(_dhash(g))
        if ek is None:
            atilan["D_ek_yok"] += 1
            continue
        _ekle("train", g, [" ".join(["1"] + p[1:5]) for p in et if len(p) >= 5] + ek_sinif(ek, "0"), "D", sayac)
    for g, et, ek in _dis_set("E_signboard_mayank"):
        if _dhash(g) in d_hash:
            atilan["E_D_ile_ayni"] += 1
            continue
        if ek is None:
            atilan["E_ek_yok"] += 1
            continue
        _ekle("train", g, [" ".join(["1"] + p[1:5]) for p in et if len(p) >= 5 and p[0] == "0"]
              + ek_sinif(ek, "0"), "E", sayac)
    # 5) C Singapur araç kamerası: özgün etiketler bozuk -> yalnız SAM 3 (kova + tabela)
    for g, _et, ek in _dis_set("C_litterbin"):
        if ek is None:
            atilan["C_ek_yok"] += 1
            continue
        _ekle("train", g, ek, "C", sayac)

    with open(os.path.join(BIRLESIK, "veri.yaml"), "w", encoding="utf-8") as f:
        f.write(f"path: {BIRLESIK}\ntrain: train/images\nval: val/images\nnames:\n  0: kova\n  1: tabela\n")
    for k in sorted(sayac):
        print(k, sayac[k])
    print("atılan:", dict(atilan))


def egit():
    from ultralytics import YOLO
    a = dict(x.split("=", 1) for x in sys.argv[2:] if x.startswith("--") and "=" in x)
    ad = a.get("--ad", "ilk")
    model = YOLO(a.get("--model", "yolo11s.pt"))
    model.train(data=os.path.join(BIRLESIK, "veri.yaml"), epochs=int(a.get("--epochs", 80)), imgsz=640, batch=16,
                device=0, workers=4, patience=20, seed=0, project=os.path.join(KOK, "kosular"), name=ad,
                exist_ok=True, plots=False, verbose=False)
    hedef = os.path.join(_ARAC_KOK, "_modeller", "kova_tabela_yolo")
    os.makedirs(hedef, exist_ok=True)
    shutil.copy2(os.path.join(KOK, "kosular", ad, "weights", "best.pt"), os.path.join(hedef, ad + ".pt"))
    m = YOLO(os.path.join(hedef, ad + ".pt")).val(data=os.path.join(BIRLESIK, "veri.yaml"), device=0, plots=False,
                                                    verbose=False)
    print(f"{ad}: Yıldırım doğrulama mAP50 {m.box.map50:.3f} · mAP50-95 {m.box.map:.3f} · "
          + " · ".join(f"{SINIFLAR[i]} P {m.box.p[i]:.2f} R {m.box.r[i]:.2f} mAP50 {m.box.ap50[i]:.3f}"
                       for i in range(len(SINIFLAR))))


def devam():
    """Yarıda kalan eğitimi kaldığı turdan sürdür (ör. şarj aleti çıkarılınca durdurulduysa)."""
    from ultralytics import YOLO
    a = dict(x.split("=", 1) for x in sys.argv[2:] if x.startswith("--") and "=" in x)
    ad = a.get("--ad", "ilk")
    YOLO(os.path.join(KOK, "kosular", ad, "weights", "last.pt")).train(resume=True)
    sonuc_yaz(ad)


def sonuc_yaz(ad):
    from ultralytics import YOLO
    hedef = os.path.join(_ARAC_KOK, "_modeller", "kova_tabela_yolo")
    os.makedirs(hedef, exist_ok=True)
    shutil.copy2(os.path.join(KOK, "kosular", ad, "weights", "best.pt"), os.path.join(hedef, ad + ".pt"))
    m = YOLO(os.path.join(hedef, ad + ".pt")).val(data=os.path.join(BIRLESIK, "veri.yaml"), device=0, plots=False,
                                                    verbose=False)
    print(f"{ad}: Yıldırım doğrulama mAP50 {m.box.map50:.3f} · mAP50-95 {m.box.map:.3f} · "
          + " · ".join(f"{SINIFLAR[i]} P {m.box.p[i]:.2f} R {m.box.r[i]:.2f} mAP50 {m.box.ap50[i]:.3f}"
                       for i in range(len(SINIFLAR))))


if __name__ == "__main__":
    {"veri": veri, "egit": egit, "devam": devam}[sys.argv[1]]()
