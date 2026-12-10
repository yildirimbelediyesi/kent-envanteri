# -*- coding: utf-8 -*-
#
# NET KIRPINTI (2026-11-24, Opus mimari revizesi) — tabela kırpıntısını panoramanın KENDİ çözünürlüğünde yeniden keser.
# ------------------------------------------------------------------------------------------------------------------
# Ölçüm (2026-11-24): Yıldırım'daki Mapillary dizilerinin 21/22'si MAX2 kamera (7680x3840 = 21,3 px/derece), 1'i daha eski model
# (5376x2688 = 14,9 px/°). canli_ilce / kirp_kaynak görüşleri ise SABİT 960x640 / FOV 100 = 9,6 px/° ve en yakın
# komşu örneklemeyle üretiliyor -> kırpıntı panoramadaki bilginin ~%45'ini (doğrusal) taşıyor. "Uzak, okunamaz"
# kırpıntıların bir kısmı kameradan değil bu küçültmeden. Burada aynı görüş/kutu (kirp_kaynak.json) panoramanın
# doğal ölçeğinde (olcek = (W/360) / (960/100)) yeniden çizilir. Tespit/konum/kümeleme DEĞİŞMEZ; yalnız okuma ve
# gözle kontrol için daha net görüntü üretir.
#
#   python net_kirp.py kirp/X_tabela_1.jpg ...        -> <ilçe>/kirp_net/<ad>.jpg  (Mapillary'den panorama indirir, siler)
#   python net_kirp.py --liste=dosya.json             -> {"uzak": [[kirp, ...], ...]} ya da [kirp, ...]
#   python net_kirp.py --kucuk=80                     -> kısa kenarı < 80 px olan okunmuş tabela kırpıntılarının hepsi
#   python net_kirp.py ... --sayfa                    -> eski | net yan yana karşılaştırma sayfaları (kirp_net/_sayfa_*.jpg)
# Ağ: yalnız Mapillary (eşzamanlı en çok 2). Ortak sunucu / model / GPU KULLANMAZ.

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import ilce_ayar  # noqa: E402

KLASOR = ilce_ayar.KLASOR
NET_KLASOR = os.path.join(KLASOR, "kirp_net")
GW, GH, FOV = 960, 640, 100           # canli_ilce görüşü (kirp_kaynak kutuları bu karede)
ESZAMANLI = 2


def olcek(pano_genislik):
    """Panoramanın doğal açısal çözünürlüğünün görüş çözünürlüğüne oranı (MAX2 kamera 7680 -> 2,22)."""
    from pano_bakis import dogal_olcek
    return dogal_olcek(pano_genislik, FOV, GW)


def net_kes(pano, kay):
    """pano: PIL eşdikdörtgen; kay: kirp_kaynak kaydı {ofset, kutu}. -> (PIL kırpıntı, olcek).
    Pusula bakis içinde sadeleşir (hedef = pusula + ofset), bu yüzden yalnız ofset ve kutu gerekir.
    2026-11-24 düzeltme: önceki sürüm yatayda döndürülmüş alt pencere çiziyordu; bu, asıl perspektif karenin alt
    penceresine eşit DEĞİLDİR (dikey konum cos(yatay) kadar kayar, 40°'de ~%23). Artık aynı görüş doğal ölçekte çizilip
    yalnız kesim dikdörtgeni üretiliyor (pano_bakis.net_kirp; canli_ilce ile ortak)."""
    from pano_bakis import net_kirp
    return net_kirp(pano, 0.0, kay["ofset"] % 360, kay["kutu"], fov=FOV, genislik=GW, yukseklik=GH)


def _kirpintilar(args):
    if any(a.startswith("--liste=") for a in args):
        v = json.load(open(next(a.split("=", 1)[1] for a in args if a.startswith("--liste=")), encoding="utf-8"))
        v = v.get("uzak", v) if isinstance(v, dict) else v
        return [x[0] if isinstance(x, list) else x for x in v]
    if any(a.startswith("--kucuk=") for a in args):
        from PIL import Image
        esik = int(next(a.split("=", 1)[1] for a in args if a.startswith("--kucuk=")))
        ok = json.load(open(os.path.join(KLASOR, "dukkan_okuma.json"), encoding="utf-8"))
        out = []
        for k in ok:
            p = os.path.join(KLASOR, k)
            if os.path.exists(p):
                with Image.open(p) as im:
                    if min(im.size) < esik:
                        out.append(k)
        return out
    return [a for a in args if not a.startswith("--")]


def main(args):
    from PIL import Image
    import canli_ilce as ci
    kk = json.load(open(os.path.join(KLASOR, "kirp_kaynak.json"), encoding="utf-8"))
    hedef = [k for k in _kirpintilar(args) if k in kk]
    os.makedirs(NET_KLASOR, exist_ok=True)
    os.makedirs(ci.GECICI, exist_ok=True)
    isler = {}
    for k in hedef:
        if not os.path.exists(os.path.join(NET_KLASOR, os.path.basename(k))):
            isler.setdefault(str(kk[k]["foto"]), []).append(k)
    print(f"{len(hedef)} kırpıntı · yapılacak {sum(map(len, isler.values()))} · panorama {len(isler)}", flush=True)
    kayit_yol = os.path.join(NET_KLASOR, "_olcek.json")
    kayit = json.load(open(kayit_yol, encoding="utf-8")) if os.path.exists(kayit_yol) else {}

    def isle(foto, ks):
        k = ci._guvenli(ci._kare_bilgi, foto)
        if not k or not os.path.exists(k["yol"]):
            return [(x, None) for x in ks]
        try:
            with Image.open(k["yol"]) as pano:
                pano.load()
                out = []
                for x in ks:
                    im, s = net_kes(pano, kk[x])
                    im.save(os.path.join(NET_KLASOR, os.path.basename(x)), quality=92)
                    out.append((x, {"olcek": round(s, 2), "pano": list(pano.size), "boyut": list(im.size)}))
                return out
        finally:
            try:
                os.remove(k["yol"])
            except OSError:
                pass
    with ThreadPoolExecutor(ESZAMANLI) as ex:
        for sonuc in ex.map(lambda kv: isle(*kv), isler.items()):
            for x, v in sonuc:
                if v:
                    kayit[x] = v
    with open(kayit_yol, "w", encoding="utf-8") as f:
        json.dump(kayit, f, ensure_ascii=False, indent=0)
    print(f"bitti: net kırpıntı {sum(1 for k in hedef if k in kayit)} / {len(hedef)} -> {NET_KLASOR}")
    if "--sayfa" in args:
        sayfa(hedef)


def sayfa(hedef, sira=8):
    """eski (doğal ölçeğe büyütülmüş) | net yan yana; sayfa başına `sira` satır."""
    from PIL import Image, ImageDraw
    satir = []
    for k in hedef:
        n = os.path.join(NET_KLASOR, os.path.basename(k))
        if not os.path.exists(n):
            continue
        net = Image.open(n).convert("RGB")
        eski = Image.open(os.path.join(KLASOR, k)).convert("RGB").resize(net.size, Image.BICUBIC)
        h = 150
        r = h / net.height
        a, b = eski.resize((max(1, round(eski.width * r)), h)), net.resize((max(1, round(net.width * r)), h))
        im = Image.new("RGB", (a.width + b.width + 10, h + 16), "white")
        im.paste(a, (0, 16))
        im.paste(b, (a.width + 10, 16))
        ImageDraw.Draw(im).text((2, 2), f"{len(satir) + 1}. {os.path.basename(k)}  (sol eski | sag net)", fill="black")
        satir.append(im)
    for p in range(0, len(satir), sira):
        grup = satir[p:p + sira]
        W = min(1400, max(g.width for g in grup))
        S = Image.new("RGB", (W, sum(g.height + 6 for g in grup)), "white")
        y = 0
        for g in grup:
            S.paste(g.crop((0, 0, min(W, g.width), g.height)), (0, y))
            y += g.height + 6
        S.save(os.path.join(NET_KLASOR, f"_sayfa_{p // sira + 1:02d}.jpg"), quality=85)
    print(f"karşılaştırma sayfası: {(len(satir) + sira - 1) // sira}")


def test(n=6):
    """Çevrimdışı geometri testi (ağ yok): önbellekteki panoramalarla (_canli/mly_kareler)
    (1) bakis(bolge=...) == tam kare çizip kesmek (piksel piksel), (2) net kırpıntı küçültülünce eski kırpıntıyla
    hizalı (en iyi kayma 0 px) ve benzer (korelasyon >= 0,9). -> geçti mi"""
    import numpy as np
    from PIL import Image
    from pano_bakis import bakis
    onb = os.path.join(os.path.dirname(KLASOR), "mly_kareler")
    var = {f[:-4] for f in os.listdir(onb)} if os.path.isdir(onb) else set()
    kk = json.load(open(os.path.join(KLASOR, "kirp_kaynak.json"), encoding="utf-8"))
    sec = [(k, v) for k, v in kk.items() if "tabela" in k and str(v["foto"]) in var
           and os.path.exists(os.path.join(KLASOR, k))][:n]
    if not sec:
        print("test: önbellekte panorama yok, atlandı")
        return True
    iyi = True
    for k, v in sec:
        with Image.open(os.path.join(onb, f"{v['foto']}.jpg")) as pano:
            pano.load()
            tam = bakis(pano, v["pusula"], (v["pusula"] + v["ofset"]) % 360, pitch=0, fov=FOV, genislik=GW, yukseklik=GH)
            b = v["kutu"]
            pay = 0.3 * max(b[2] - b[0], b[3] - b[1]) + 10
            bi = tuple(int(round(x)) for x in (max(0, b[0] - pay), max(0, b[1] - pay), min(GW, b[2] + pay), min(GH, b[3] + pay)))
            alt = bakis(pano, v["pusula"], (v["pusula"] + v["ofset"]) % 360, 0, FOV, GW, GH, bolge=bi)
            esit = np.array_equal(np.asarray(tam.crop(bi)), np.asarray(alt))
            net, s = net_kes(pano, v)
        d = np.asarray(Image.open(os.path.join(KLASOR, k)).convert("L")).astype(float)
        nk = np.asarray(net.convert("L").resize((d.shape[1], d.shape[0]), Image.BILINEAR)).astype(float)

        def kor(dx, dy):
            return float(np.corrcoef(np.roll(np.roll(nk, dy, 0), dx, 1)[3:-3, 3:-3].ravel(), d[3:-3, 3:-3].ravel())[0, 1])
        k0 = kor(0, 0)
        kayma = max(((dx, dy) for dx in (-2, 0, 2) for dy in (-2, 0, 2)), key=lambda q: kor(*q))
        ok = esit and k0 >= 0.9 and kayma == (0, 0)
        iyi &= ok
        print(f"  [{'GEÇTİ' if ok else 'KALDI'}] {os.path.basename(k)} bolge_esit={esit} kor={k0:.3f} kayma={kayma} olcek={s:.2f}")
    print(f"net_kirp geometri testi: {'GEÇTİ' if iyi else 'KALDI'} ({len(sec)} örnek)")
    return iyi


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "test":
        sys.exit(0 if test(int(a[1]) if len(a) > 1 else 6) else 1)
    if a and a[0] == "sayfa":
        sayfa(_kirpintilar(a[1:]))
    else:
        main(a)
