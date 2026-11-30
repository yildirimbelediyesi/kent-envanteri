# -*- coding: utf-8 -*-
#
# CANLI HAT çıktısını zenginleştir: ADRES + LİNK (+ kova TÜRÜ) -> Excel (sistem python)
# -------------------------------------------------------------------------------------
# canli_hat.py'nin bulduğu her nesneye:
#   * Yakın API adres_yakin: en yakın kapı -> tam adres, mahalle, sokak, kapı no, UAVT, ada/parsel
#   * linkler: Google Haritalar (nesnenin konumu), Mapillary (nesnenin en büyük göründüğü fotoğraf)
#   * kova: Yıldırım AI v3 (kova_dogrula.PROMPT_V3) ile kova mı + biçim + atık türü;
#           "kova değil" denenler ayrı işaretlenir, sayıma girmez
#   * tabela: canli_hat.py'nin ölçtüğü en × boy = m² (+ ölçüm güveni); envanterle eşleştiyse
#             envanterdeki eski ölçüm de yanında (kıyas için)
#
# Kullanım: python canli_zenginlestir.py --ad=eflak
# Çıktı   : _canli/<ad>/nesneler_zengin.geojson, _canli/<ad>/<ad>_nesneler.xlsx
# Önbellek: _canli/adres.json (konum -> adres), _canli/<ad>/kova_ai.json

import json
import os
import sqlite3
import sys
import time

import requests

import kova_dogrula
import kova_turu
import canli_yollari
import mapillary_envanter as me

_KOKIN = os.path.dirname(os.path.abspath(__file__))
CIKTI = canli_yollari.CANLI
ADRES_YOL = canli_yollari.ADRES_ONBELLEK             # _canli/adres.json: yerinde (taşınmadı; yeniden sorgu olmasın)


def _oku(yol):
    if os.path.exists(yol):
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _yaz(yol, veri):
    gecici = yol + ".tmp"
    with open(gecici, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=1)
    os.replace(gecici, yol)


def adres(lon, lat, onbellek):
    anahtar = f"{lon:.6f},{lat:.6f}"
    if anahtar not in onbellek:
        for deneme in range(4):                            # 2026-11-04: tek zaman aşımı işi düşürmüştü
            try:
                r = requests.get(f"{me.YAKIN_BASE_URL}/rpc/adres_yakin",
                                 params={"lon": lon, "lat": lat, "yaricap_m": me.ADRES_YARICAP_M, "adet": 1},
                                 headers={"X-API-Key": me.YAKIN_API_KEY, "Accept": "application/json"}, timeout=25)
                r.raise_for_status()
                break
            except requests.RequestException:
                if deneme == 3:
                    return None                            # önbelleğe yazılmaz, sonra yeniden denenir
                time.sleep(10 * (deneme + 1))
        s = r.json()
        onbellek[anahtar] = s[0] if s else None
        if len(onbellek) % 50 == 0:
            _yaz(ADRES_YOL, onbellek)                      # ara kayıt
        time.sleep(1.05)                                   # dakikada 60
    return onbellek[anahtar]


def main():
    ad = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--ad="))
    klasor = canli_yollari.calisma(ad)                     # eski çalışmalar _arsiv/canli_eski/<ad>
    gj = _oku(os.path.join(klasor, "nesneler.geojson"))
    adres_ob = _oku(ADRES_YOL)
    kova_ai = _oku(os.path.join(klasor, "kova_ai.json"))
    db = sqlite3.connect(os.path.join(_KOKIN, "mapillary_envanter.sqlite"))
    db.row_factory = sqlite3.Row
    # --sinif=kova: yalnız o sınıf (Yakın API günlük hakkı / hız için; diğerleri sonra)
    sinif = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--sinif=")), None)
    diger = []
    if sinif:
        diger = [f for f in gj["features"] if f["properties"]["sinif"] != sinif]
        gj["features"] = [f for f in gj["features"] if f["properties"]["sinif"] == sinif]
    # kova AI sorguları paralel (önbellekte olmayanlar)
    from concurrent.futures import ThreadPoolExecutor

    def ai(p):
        try:
            c = kova_dogrula._sor(os.path.join(klasor, p["kirp"]))
            s = kova_turu._sonuc(c)
            b = str(c.get("bicim", "")).strip().lower()
            s["bicim"] = b if s["durum"] == "tamam" and b in kova_dogrula.BICIM_AD else None
        except Exception as e:
            s = {"durum": "hata", "hata": str(e)[:200]}
        return str(p["no"]), s
    eksik = [f["properties"] for f in gj["features"] if f["properties"]["sinif"] == "kova"
             and kova_ai.get(str(f["properties"]["no"]), {}).get("durum") in (None, "hata")]
    if eksik:
        print(f"Yıldırım AI: {len(eksik)} kova")
        with ThreadPoolExecutor(4) as ex:
            for n, (k, s) in enumerate(ex.map(ai, eksik), 1):
                kova_ai[k] = s
                if n % 50 == 0:
                    _yaz(os.path.join(klasor, "kova_ai.json"), kova_ai)
                    print(f"  {n}/{len(eksik)}", flush=True)
        _yaz(os.path.join(klasor, "kova_ai.json"), kova_ai)

    for ft in gj["features"]:
        p = ft["properties"]
        lon, lat = ft["geometry"]["coordinates"]
        a = adres(lon, lat, adres_ob)
        if a:
            p.update({"tam_adres": me._tam_adres(a), "mahalle": a.get("mahalle"), "sokak": a.get("sokak"),
                      "kapi_no": a.get("dis_kapi_no"), "uavt_kodu": a.get("uavt_adres_kodu"),
                      "ada": a.get("ada"), "parsel": a.get("parsel"), "kapi_mesafe_m": a.get("mesafe_m")})
        p.update({k: v for k, v in me.harita_linkleri(lon, lat, p.get("foto_id")).items()
                  if k in ("google_url", "mapillary_url")})
        p["enlem"], p["boylam"] = lat, lon
        if p["sinif"] == "kova":
            anahtar = str(p["no"])
            if anahtar not in kova_ai or kova_ai[anahtar].get("durum") == "hata":
                try:
                    c = kova_dogrula._sor(os.path.join(klasor, p["kirp"]))
                    s = kova_turu._sonuc(c)
                    b = str(c.get("bicim", "")).strip().lower()
                    s["bicim"] = b if s["durum"] == "tamam" and b in kova_dogrula.BICIM_AD else None
                except Exception as e:
                    s = {"durum": "hata", "hata": str(e)[:200]}
                kova_ai[anahtar] = s
            s = kova_ai[anahtar]
            p.update({"kova_mi": {"tamam": "evet", "cop_degil": "hayır", "gorunmuyor": "belirsiz"}.get(s["durum"], s["durum"]),
                      "kova_bicim": kova_dogrula.BICIM_AD.get(s.get("bicim")), "kova_atik_turu": s.get("kategori"),
                      "kova_nesne": s.get("nesne")})
        elif p.get("envanter_id"):
            r = db.execute("SELECT tabela_alan_m2, tabela_isletme_adi FROM nesneler WHERE id=?",
                           (p["envanter_id"],)).fetchone()
            if r:
                p["envanter_alan_m2"], p["envanter_isletme_adi"] = r["tabela_alan_m2"], r["tabela_isletme_adi"]
    db.close()
    _yaz(ADRES_YOL, adres_ob)
    _yaz(os.path.join(klasor, "kova_ai.json"), kova_ai)
    _yaz(os.path.join(klasor, "nesneler_zengin.geojson"), {**gj, "features": gj["features"] + diger})

    from openpyxl import Workbook
    from openpyxl.styles import Font
    sayfalar = {
        "Kovalar": ("kova", [("no", "no"), ("kova mı (AI)", "kova_mi"), ("biçim", "kova_bicim"),
                             ("tam adres", "tam_adres"), ("mahalle", "mahalle"),
                             ("sokak", "sokak"), ("kapı no", "kapi_no"), ("UAVT", "uavt_kodu"), ("ada", "ada"),
                             ("parsel", "parsel"), ("enlem", "enlem"), ("boylam", "boylam"), ("gözlem", "gozlem"),
                             ("envanterde", "envanter"), ("Google Haritalar", "google_url"),
                             ("fotoğraf (Mapillary)", "mapillary_url")]),
        "Tabelalar": ("tabela", [("no", "no"), ("en m", "en_m"), ("boy m", "boy_m"), ("alan m²", "alan_m2"),
                                 ("ölçüm sayısı", "olcum_sayisi"), ("ölçüm güveni", "olcum_guven"),
                                 ("envanterdeki eski alan m²", "envanter_alan_m2"),
                                 ("envanterdeki işletme adı", "envanter_isletme_adi"),
                                 ("tam adres", "tam_adres"), ("mahalle", "mahalle"), ("sokak", "sokak"),
                                 ("kapı no", "kapi_no"), ("UAVT", "uavt_kodu"), ("ada", "ada"), ("parsel", "parsel"),
                                 ("enlem", "enlem"), ("boylam", "boylam"), ("gözlem", "gozlem"),
                                 ("envanterde", "envanter"), ("Google Haritalar", "google_url"),
                                 ("fotoğraf (Mapillary)", "mapillary_url")]),
    }
    wb = Workbook()
    wb.remove(wb.active)
    for baslik, (sinif, sutun) in sayfalar.items():
        ws = wb.create_sheet(baslik)
        ws.append([s for s, _ in sutun])
        for h in ws[1]:
            h.font = Font(bold=True)
        satir = [f["properties"] for f in gj["features"] if f["properties"]["sinif"] == sinif]
        for i, p in enumerate(sorted(satir, key=lambda p: (p.get("sokak") or "", p.get("kapi_no") or "")), start=2):
            ws.append([p.get(k) for _, k in sutun])
            for c, (s, _) in enumerate(sutun, start=1):
                if s in ("Google Haritalar", "fotoğraf (Mapillary)"):
                    h = ws.cell(row=i, column=c)
                    if h.value:
                        h.hyperlink, h.value, h.style = h.value, "aç", "Hyperlink"
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
    xlsx = os.path.join(klasor, f"{ad}_nesneler.xlsx")
    wb.save(xlsx)

    from collections import Counter
    kova = [f["properties"] for f in gj["features"] if f["properties"]["sinif"] == "kova"]
    tabela = [f["properties"] for f in gj["features"] if f["properties"]["sinif"] == "tabela"]
    print("kova:", dict(Counter(p.get("kova_mi") for p in kova)),
          "· yeni adaylardan AI 'kova' diyen:", sum(1 for p in kova if p.get("envanter") == "yeni_aday" and p.get("kova_mi") == "evet"))
    print("tabela:", len(tabela), "· boyutu ölçülen:", sum(1 for p in tabela if p.get("alan_m2")),
          "· adresi bulunan:", sum(1 for p in gj["features"] if p["properties"].get("tam_adres")), "/", len(gj["features"]))
    print("->", xlsx)


if __name__ == "__main__":
    main()
