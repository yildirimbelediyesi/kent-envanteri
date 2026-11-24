# -*- coding: utf-8 -*-
#
# EĞİTİM ETİKETİ UZLAŞMASI (2026-11-11, kullanıcı: "cevaplarımı kendi içinde analiz et, en doğru sonucu
# verecek işlemi yaptır").
# ---------------------------------------------------------------------------------------------------
# Bulgu (hakem tur 3, 170 soru, kullanıcı + Claude gözle): SAM 3'ün tek başına verdiği kova etiketlerinin
# ~%70'i yanlış (elektrik kutusu, çalı, araç, nadir bulanık yol); YOLO+SAM birlikte bulduğunda 10'da 7 doğru.
# Tabela: SAM-yalnız ve YOLO-yalnız kutuların ~yarısı gerçek.
#
# 1) tahmin : eski YOLO (ilk.pt) C:\yolveri\canli görüntülerinde -> canli\yolo_ilk_tahmin.json  (GPU, ~10 dk)
# 2) karar  : hakem turları (3, 4) -> kullanıcı + Claude UZLAŞMASI -> _egitim/hakem_karar.json
#             aynı fikir -> kesin; biri "emin değilim" -> diğeri; çelişki -> o görüntü eğitime girmez
# yolo_egit.py veri bu iki dosyayı kullanır (kova: kova_ai yoksa YOLO+SAM uzlaşması; hakem kararı üstündür).
#   C:\yv\Scripts\python.exe yolo_uzlasma.py tahmin
#   python yolo_uzlasma.py karar

import json
import os
import sys
from collections import Counter

_KOKIN = os.path.dirname(os.path.abspath(__file__))
CANLI = r"C:\yolveri\canli"
TAHMIN_YOL = os.path.join(CANLI, "yolo_ilk_tahmin.json")
KARAR_YOL = os.path.join(_KOKIN, "_egitim", "hakem_karar.json")
SINIF = {"kova": 0, "tabela": 1}


def _oku(yol):
    if os.path.exists(yol):
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    return {}


def tahmin():
    from ultralytics import YOLO
    model = YOLO(os.path.join(_KOKIN, "_modeller", "kova_tabela_yolo", "ilk.pt"))
    sonuc = _oku(TAHMIN_YOL)
    gorseller = [f for f in sorted(os.listdir(os.path.join(CANLI, "images"))) if f not in sonuc]
    print(len(gorseller), "görüntü", flush=True)
    for n in range(0, len(gorseller), 32):
        parti = gorseller[n:n + 32]
        for f, r in zip(parti, model.predict([os.path.join(CANLI, "images", f) for f in parti],
                                             conf=0.25, device=0, verbose=False)):
            h, w = r.orig_shape
            sonuc[f] = [[int(c), round(s, 3), *[round(v, 5) for v in (b[0] / w, b[1] / h, b[2] / w, b[3] / h)]]
                        for c, s, b in zip(r.boxes.cls.tolist(), r.boxes.conf.tolist(), r.boxes.xyxy.tolist())]
        if (n // 32) % 50 == 0:
            print(f"  {n + len(parti)}/{len(gorseller)}", flush=True)
            with open(TAHMIN_YOL + ".tmp", "w") as fo:
                json.dump(sonuc, fo)
            os.replace(TAHMIN_YOL + ".tmp", TAHMIN_YOL)
    with open(TAHMIN_YOL + ".tmp", "w") as fo:
        json.dump(sonuc, fo)
    os.replace(TAHMIN_YOL + ".tmp", TAHMIN_YOL)
    print("bitti", len(sonuc))


def _nihai(kullanici, claude):
    """(nihai kod | None=çelişki, kaynak)"""
    ck = (claude or {}).get("kod", "emin_degil")
    kabul = (claude or {}).get("kabul", [ck])
    if kullanici in (None, "emin_degil"):
        return (ck, "claude") if ck != "emin_degil" else ("emin_degil", "ikisi_emin_degil")
    if ck == "emin_degil" or kullanici in kabul:
        return kullanici, "uzlasma" if kullanici in kabul else "kullanici"
    if {kullanici, ck} <= {"degil", "kayik"}:        # ikisi de "bu kutu nesne değil" -> sil
        return "degil", "uzlasma"
    return None, "celiski"


def karar():
    out, say = {}, Counter()
    for tur in (3, 4):
        k = os.path.join(_KOKIN, "_egitim", f"yolo_hakem_tur{tur}")
        secim, cevap, ai = (_oku(os.path.join(k, f)) for f in ("secim.json", "cevap.json", "ai_gorus.json"))
        for no, x in secim.items():
            if no not in cevap and no not in ai:
                continue
            kod, kaynak = _nihai(cevap.get(no), ai.get(no))
            say[(tur, kaynak)] += 1
            g = out.setdefault(x["gorsel"], [])
            if kod is None or kod == "emin_degil":
                g.append({"islem": "goruntu_at", "neden": kaynak, "tur": tur, "no": no})
                continue
            # kutu piksel -> oran (soru kutusu görüntünün piksel koordinatında)
            g.append({"tur": tur, "no": no, "grup": x["grup"], "sinif": x["sinif"], "kutu_px": x["kutu"],
                      "nihai": kod, "kaynak": kaynak,
                      "islem": ("sil" if kod in ("degil", "kayik") else
                                "ekle" if kod in SINIF and x["grup"] == "fazla" else
                                "sinif" if kod in SINIF and kod != x["sinif"] else
                                "kalsin" if kod in SINIF else "dokunma")})   # cam: dokunma
    with open(KARAR_YOL, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("görüntü:", len(out), "| kaynak:", dict(say))
    print("işlem:", dict(Counter(k["islem"] for v in out.values() for k in v)))


def _iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    i = ix * iy
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i + 1e-9)


def sinav(adlar):
    """Tur 4 (eğitime girmedi) kararlarıyla modelleri karşılaştır. Her soru kutusu için:
    nesne (kova/tabela) -> model o sınıfı orada bulmalı (IoU>=0.3); değil/kayık -> bulmamalı."""
    from ultralytics import YOLO
    k = os.path.join(_KOKIN, "_egitim", "yolo_hakem_tur4")
    secim, ai = _oku(os.path.join(k, "secim.json")), _oku(os.path.join(k, "ai_gorus.json"))
    cevap = _oku(os.path.join(k, "cevap.json"))
    sorular = []
    for no, x in secim.items():
        kod, _ = _nihai(cevap.get(no), ai.get(no))
        if kod in ("kova", "tabela", "degil", "kayik"):
            sorular.append((x, kod))
    print(len(sorular), "sınav sorusu")
    for ad in adlar:
        m = YOLO(os.path.join(_KOKIN, "_modeller", "kova_tabela_yolo", ad + ".pt"))
        say = Counter()
        for x, kod in sorular:
            r = m.predict(os.path.join(CANLI, "images", x["gorsel"]), conf=0.25, device=0, verbose=False)[0]
            sinif = SINIF[x["sinif"]] if kod in ("degil", "kayik") else SINIF[kod]
            bulundu = any(int(c) == sinif and _iou(b, x["kutu"]) >= 0.3
                          for c, b in zip(r.boxes.cls.tolist(), r.boxes.xyxy.tolist()))
            hedef = kod in SINIF
            say[(x["sinif"] if not hedef else kod, "dogru" if bulundu == hedef else "yanlis",
                 "nesne" if hedef else "nesne_degil")] += 1
        print(f"== {ad}")
        for s_ in ("kova", "tabela"):
            for t in ("nesne", "nesne_degil"):
                d, y = say[(s_, "dogru", t)], say[(s_, "yanlis", t)]
                if d + y:
                    ne = "buldu" if t == "nesne" else "yanlış alarm vermedi"
                    print(f"   {s_:<7} {t:<12} {ne}: {d}/{d + y} (%{100 * d / (d + y):.0f})")
        top = sum(v for (a_, b_, c_), v in say.items() if b_ == "dogru")
        print(f"   TOPLAM doğru: {top}/{len(sorular)} (%{100 * top / len(sorular):.0f})")


if __name__ == "__main__":
    if sys.argv[1:2] == ["tahmin"]:
        tahmin()
    elif sys.argv[1:2] == ["sinav"]:
        sinav(sys.argv[2:] or ["ilk"])
    else:
        karar()
