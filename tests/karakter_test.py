# -*- coding: utf-8 -*-
r"""Karakterizasyon / duman testi (2026-11-30): >=700 satırlık çok işli modüllerin (app, sokak,
mapillary_envanter, web_app) dış sözleşmesi değişmesin.

Çalıştır: python tests/karakter_test.py          (karşılaştır; fark = FAIL)
          python tests/karakter_test.py --yaz    (altın dosyayı bilerek yenile: tests/veri/karakter_altin.json)

Her modül ayrı alt süreçte (temiz sys.argv) içe aktarılır ve şunlar altın dosyayla karşılaştırılır:
1) Modül düzeyindeki adların tamamı (özel adlar dahil: app._yakin_get_h, sokak._kategori_norm ... başka modüller
   bunları içe aktarıyor) ve işlevlerin imzaları. Bir dosya ileride bölünürse eski ad aynı adları dışa vermeli.
2) Saf işlevlerin sabit girdilerdeki çıktıları (ağ, PostGIS, model yok).
3) ilce_ayar.me() sözleşmesi: mapillary_envanter'in modül GLOBALLERİNİ (ONBELLEK, _ILCE_SECICI) değiştirir ve
   modül işlevleri bunları okur. Yeniden dışa veren (re-export) bir cephe modülü bu yazımı alt modüle iletmez;
   bu madde o tür bir bölmenin davranışı bozacağını yakalar.
"""
import json
import os
import subprocess
import sys

TESTLER = os.path.dirname(os.path.abspath(__file__))
KOK = os.path.dirname(TESTLER)
ALTIN = os.path.join(TESTLER, "veri", "karakter_altin.json")
MODULLER = ["app", "sokak", "mapillary_envanter", "web_app"]

# Alt süreçte koşan kod: modülü içe aktar, ad/imza listesi + örnek çıktılar -> JSON (stdout son satır)
_KOD = r'''
import inspect, json, sys
sys.argv = ["x"]; sys.path.insert(0, KOK)
import importlib
m = importlib.import_module(AD)
adlar = {}
for a in sorted(vars(m)):
    if a.startswith("__"):
        continue
    v = getattr(m, a)
    if inspect.ismodule(v):
        adlar[a] = "modul"
    elif inspect.isfunction(v) or inspect.isclass(v):
        if getattr(v, "__module__", None) != m.__name__:
            adlar[a] = "dis:" + type(v).__name__
            continue
        try:
            adlar[a] = ("sinif" if inspect.isclass(v) else "islev") + str(inspect.signature(v))
        except (TypeError, ValueError):
            adlar[a] = "sinif" if inspect.isclass(v) else "islev"
    else:
        adlar[a] = "deger:" + type(v).__name__
cikti = {}
if AD == "sokak":
    cikti["mesafe_m"] = round(m.mesafe_m(29.06, 40.19, 29.07, 40.20), 3)
    cikti["yon_derece"] = round(m.yon_derece(29.06, 40.19, 29.07, 40.20), 3)
    cikti["_kategori_norm"] = [m._kategori_norm(x) for x in ("Kağıt", "geri dönüşüm", "METAL", "Cam", "giyim", "Genel atık", "", None)]
elif AD == "app":
    cikti["_veri_url_uret"] = [m._veri_url_uret("QUJD"), m._veri_url_uret("data:image/png;base64,QUJD")]
    cikti["_guvenli_json_ayristir"] = [m._guvenli_json_ayristir(s) for s in
                                       ('{"a": 1}', 'once {"b": [1, 2]} sonra', "json yok")]
    cikti["LLM_MODEL"] = type(m.LLM_MODEL).__name__
elif AD == "mapillary_envanter":
    cikti["harita_linkleri"] = [m.harita_linkleri(29.06, 40.19, "123"), m.harita_linkleri(29.06, 40.19, None)]
    cikti["_tam_adres"] = m._tam_adres({"mahalle": "Baruthane", "sokak": "Gül", "sokak_tipi": "SOKAK",
                                        "dis_kapi_no": "5"})
    cikti["_mahalle_adi"] = [m._mahalle_adi(x) for x in ("Baruthane Mahallesi", "Değirmenönü Mahellesi", "Ova")]
    import ilce_ayar
    onceki = (m.ONBELLEK, m._ILCE_SECICI)
    m2 = ilce_ayar.me()
    cikti["ilce_ayar.me"] = {"ayni_modul": m2 is m, "ONBELLEK_yazildi": m.ONBELLEK == ilce_ayar.ONBELLEK,
                             "SECICI_yazildi": m._ILCE_SECICI == ilce_ayar.SECICI,
                             "islev_globali_ayni": m.osm_mahalleler.__globals__ is vars(m)}
    m.ONBELLEK, m._ILCE_SECICI = onceki
elif AD == "web_app":
    cikti["_norm"] = [m._norm(x) for x in ("  Çiçek  BAHÇESİ ", None, "IĞDIR")]
    cikti["_mahalle_adi"] = [m._mahalle_adi(x) for x in ("Baruthane Mahallesi", "Ova Mah.", None)]
    cikti["_hucre"] = [m._hucre(x) for x in ("=1+1", "+90", "-x", "@a", "normal", 5, None)]
    cikti["AD_DESEN"] = [bool(m.AD_DESEN.match(x)) for x in ("yildirim_v2", "../x", "a b", "")]
    cikti["PG_CALISMA"] = m.PG_CALISMA
    cikti["rotalar"] = sorted(f"{','.join(sorted(r.methods or []))} {r.path}" for r in m.app.routes
                              if hasattr(r, "path"))
print(json.dumps({"adlar": adlar, "cikti": cikti}, ensure_ascii=False, sort_keys=True, default=str))
'''


def olc(ad):
    kod = f"KOK = {KOK!r}; AD = {ad!r}\n" + _KOD
    r = subprocess.run([sys.executable, "-c", kod], cwd=KOK, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    if r.returncode:
        son = (r.stderr.strip().splitlines() or ["?"])[-1]
        yerel = {os.path.splitext(f)[0] for f in os.listdir(KOK) if f.endswith(".py")}
        if "ModuleNotFoundError" in son and not any(f"'{y}'" in son for y in yerel):
            return {"atla": son}                 # üçüncü taraf paket yok (ör. CI'da mapbox_vector_tile): SKIP
        return {"hata": son}
    return json.loads(r.stdout.strip().splitlines()[-1])


def main():
    simdi = {ad: olc(ad) for ad in MODULLER}
    if "--yaz" in sys.argv:
        if any("atla" in v or "hata" in v for v in simdi.values()):
            print("SONUÇ: altın yazılmadı: bir modül içe aktarılamadı", {k: v for k, v in simdi.items() if "adlar" not in v})
            return 1
        with open(ALTIN, "w", encoding="utf-8") as f:
            json.dump(simdi, f, ensure_ascii=False, indent=1, sort_keys=True)
        print(f"SONUÇ: altın yazıldı ({ALTIN})")
        return 0
    with open(ALTIN, encoding="utf-8") as f:
        altin = json.load(f)
    fark = 0
    for ad in MODULLER:
        a, s = altin.get(ad, {}), simdi[ad]
        if "atla" in s:
            print(f"  [SKIP] {ad}: {s['atla']}")
            continue
        if "hata" in s:
            print(f"  [FAIL] {ad}: içe aktarma: {s['hata']}")
            fark += 1
            continue
        for k in sorted(set(a.get("adlar", {})) | set(s["adlar"])):
            if a["adlar"].get(k) != s["adlar"].get(k):
                print(f"  [FAIL] {ad}.{k}: altın={a['adlar'].get(k)!r} şimdi={s['adlar'].get(k)!r}")
                fark += 1
        for k in sorted(set(a.get("cikti", {})) | set(s["cikti"])):
            if a["cikti"].get(k) != s["cikti"].get(k):
                print(f"  [FAIL] {ad} çıktı {k}: altın={a['cikti'].get(k)!r} şimdi={s['cikti'].get(k)!r}")
                fark += 1
    n = sum(len(simdi[a].get("adlar", {})) for a in MODULLER)
    print(f"SONUÇ: karakterizasyon {len(MODULLER)} modül, {n} ad + örnek çıktılar; fark {fark}")
    return 1 if fark else 0


if __name__ == "__main__":
    sys.exit(main())
