# -*- coding: utf-8 -*-
#
# GÖZLE KONTROL ARACI (2026-11-13) — Claude'un (ya da bir insanın) Mapillary kırpıntılarına sayfa sayfa bakıp
# karar vermesi için. Kararlar kalıcıdır: claude_karar.json (dükkân) / kova_karar.json (kova); hat her yeniden
# çalıştığında uygulanır.
#   python kontrol_sayfa.py liste dukkan [supheli|hepsi|tek|yeni]   -> _kontrol/dukkan_NN.jpg + _kontrol/dukkan.json
#   python kontrol_sayfa.py liste kova   [supheli|hepsi]
#   python kontrol_sayfa.py uygula dukkan karar.json            -> {"sil":[no..], "ad":{"no":"YENİ AD"}, "dogru":[no..]}
#   python kontrol_sayfa.py uygula kova   karar.json            -> {"sil":[no..], "dogru":[no..]}
# Numara = sayfadaki kırmızı sıra no. "dogru" verilmeyen ve silinmeyenler de doğru sayılır (sayfanın tamamı bakıldıysa).

import json
import os
import sys

_KOKIN = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _KOKIN)
import dukkan_oku as d  # noqa: E402

KL = os.path.join(d.KLASOR, "_kontrol")
N, W, H = 42, 190, 165


def _sayfalar(tur, L):
    from PIL import Image, ImageDraw, ImageFont
    os.makedirs(KL, exist_ok=True)
    for f in os.listdir(KL):
        if f.startswith(tur + "_") and f.endswith(".jpg"):
            os.remove(os.path.join(KL, f))
    try:
        font = ImageFont.truetype("arial.ttf", 13)
    except OSError:
        font = ImageFont.load_default()
    yollar = []
    for s in range(0, len(L), N):
        grp = L[s:s + N]
        sh = Image.new("RGB", (W * 7, H * 6), "white")
        dr = ImageDraw.Draw(sh)
        for i, r in enumerate(grp):
            g = os.path.join(d.KLASOR, "genis", os.path.basename(r["kirp"]))
            im = Image.open(os.path.join(d.KLASOR, r["kirp"])).convert("RGB")
            im.thumbnail((W - 6, H - 24))
            x, y = (i % 7) * W, (i // 7) * H
            sh.paste(im, (x + 3, y + 3))
            dr.text((x + 3, y + H - 21), f"{s + i + 1}) {r['ad'][:21]}", fill="red", font=font)
        yol = os.path.join(KL, f"{tur}_{s // N + 1:02d}.jpg")
        sh.save(yol, quality=80)
        yollar.append(yol)
    with open(os.path.join(KL, f"{tur}.json"), "w", encoding="utf-8") as f:
        json.dump(L, f, ensure_ascii=False)
    print(f"{len(L)} kayıt · {len(yollar)} sayfa:")
    for y in yollar:
        print("  ", y)


def liste(tur, kapsam="supheli"):
    if tur == "dukkan":
        g = d._oku_json(os.path.join(d.KLASOR, "dukkanlar_teyit.geojson"))["features"]
        ok = d._oku_json(d.OKUMA_YOL)
        L = []
        for f in g:
            p = f["properties"]
            if kapsam == "supheli" and p["teyit"] not in ("supheli", "tek_goruntu"):
                continue
            if kapsam == "yeni" and p["teyit"] == "claude_gozle":
                continue
            if kapsam == "tek" and p["teyit"] != "tek_goruntu":
                continue
            a = " ".join(d._norm(p["ad"]))
            kk = next((k for k in p["kanit"] for x in ok.get(k, {}).get("dukkanlar", [])
                       if " ".join(d._norm(x["ad"] or x["metin"])) == a), p["kanit"][0])
            L.append({"ad": p["ad"], "kirp": kk, "kanit": p["kanit"], "puan": p.get("model_puan")})
    else:
        g = d._oku_json(os.path.join(d.KLASOR, "kovalar.geojson"))["features"]
        L = [{"ad": str(f["properties"]["bicim"]), "kirp": f["properties"]["kanit"][0], "kanit": f["properties"]["kanit"]}
             for f in g if kapsam == "hepsi" or f["properties"]["teyit"] in ("supheli", "sorulmadi")]
    # en şüpheli (model puanı en düşük) önce: kontrol zamanı kısıtlıysa en riskliler bakılmış olur
    L.sort(key=lambda r: (r.get("puan") if r.get("puan") is not None else 0.5, r["kirp"]))
    _sayfalar(tur, L)


def uygula(tur, karar_yol):
    L = d._oku_json(os.path.join(KL, f"{tur}.json"))
    k = d._oku_json(karar_yol)
    sil, ad, dogru = set(k.get("sil", [])), {int(a): b for a, b in (k.get("ad") or {}).items()}, set(k.get("dogru", []))
    if tur == "dukkan":
        ok = d._oku_json(d.OKUMA_YOL)
        yol = os.path.join(d.KLASOR, "claude_karar.json")
        K = d._oku_json(yol)
        for no, r in enumerate(L, 1):
            a = " ".join(d._norm(r["ad"]))
            deger = ({"sil": True} if no in sil else {"ad": ad[no]} if no in ad else {"dogru": True})
            deger["neden"] = "goz_kontrol"
            for kk in r["kanit"]:
                for x in ok.get(kk, {}).get("dukkanlar", []):
                    if d._ayni(a, " ".join(d._norm(x["ad"] or x["metin"]))):
                        K[kk + "|" + (x["ad"] or x["metin"])] = deger
    else:
        yol = os.path.join(d.KLASOR, "kova_karar.json")
        K = d._oku_json(yol)
        for no, r in enumerate(L, 1):
            for kk in r["kanit"]:
                v = K.get(kk, {})
                v.pop("sil", None)
                v.pop("dogru", None)
                v.update({"sil": True} if no in sil else {"dogru": True})
                v["neden"] = "goz_kontrol"
                K[kk] = v
    d._yaz_json(yol, K)
    print(f"uygulandı: sil {len(sil)} · ad {len(ad)} · doğru {len(L) - len(sil) - len(ad)}  -> "
          f"şimdi: python dukkan_oku.py tekil && python dukkan_teyit.py (dükkân) / python kova_son.py (kova)")


if __name__ == "__main__":
    if sys.argv[1] == "liste":
        liste(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "supheli")
    else:
        uygula(sys.argv[2], sys.argv[3])
