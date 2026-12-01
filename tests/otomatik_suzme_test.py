# -*- coding: utf-8 -*-
"""Otomatik süzme katmanı birim testleri (2026-11-30, Opus): python tests/otomatik_suzme_test.py
Sentetik kayıtlarla: mükerrer birleşir; zincir şubesi (150 m) ve bitişik farklı dükkân birleşmez; __ayri__ ve iki
farklı Claude adı korunur (köprü kaydı üzerinden de); Claude kararlı kayıt otomatik ret almaz; kapalıyken / model
yokken / model bozukken liste aynen döner. Canlı veriye ve sunucuya dokunmaz (yalnız geçici klasör)."""
import io
import json
import os
import sys
import tempfile

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KOK)
import otomatik_suzme as oto  # noqa: E402
from dukkan_ad import _norm  # noqa: E402

HATA = []


def bak(kosul, ad):
    print(("  ok   " if kosul else "  HATA ") + ad)
    if not kosul:
        HATA.append(ad)


LAT, LON = 40.9800, 28.8700
M_LAT = 1 / 111320.0


def kayit(ad, dy_m=0.0, kirp=None, **ek):
    k = kirp or f"kirp/DIZI{abs(hash(ad)) % 97}_{abs(hash((ad, dy_m))) % 9999}.jpg"
    b = {"ad": ad, "anahtar": " ".join(_norm(ad)), "lat": LAT + dy_m * M_LAT, "lon": LON, "kanit": [k],
         "kesik": False, "onay": False, "ayri": set(), "metin": ad}
    b.update(ek)
    return b


def ad_benzer(i, j, oz):          # sentetik puanlayıcı: ad benzerliği yüksekse 0.95, değilse 0.01
    return 0.95 if oz["r_bitisik"] >= 0.8 else 0.01


def hep_bir(i, j, oz):
    return 1.0


# 1) mükerrer birleşir
L = [kayit("ÖZGÜR KIRTASİYE", 0), kayit("OZGUR KIRTASIYE", 8)]
Y, g = oto.birlestir(L, None, 0.9, puanlayici=ad_benzer)
bak(len(Y) == 1 and Y[0]["oto_birlesen"] == 2 and len(Y[0]["kanit"]) == 2, "8 m'deki aynı ad okuması birleşir")

# 2) zincir şubesi: aynı ad 150 m -> aday bile değil
L = [kayit("A101", 0), kayit("A101", 150)]
Y, _ = oto.birlestir(L, None, 0.5, puanlayici=hep_bir)
bak(len(Y) == 2, "zincir şubesi (aynı ad, 150 m) birleşmez")

# 3) bitişik farklı dükkân (gerçek lojistik model: ayırt edici kelime benzerliği belirler)
MA = {"ozellik": ["r_ayirt", "jac_ayirt"], "ort": [0.5, 0.5], "olcek": [0.2, 0.3], "katsayi": [3.0, 2.0],
      "sabit": -2.0, "esik": 0.8}
L = [kayit("PRENS KUAFÖR", 0), kayit("PEKİN KUAFÖR", 6)]
p = oto.lojistik(MA, oto.cift_ozellik(L[0], L[1], 6.0))[0]
Y, _ = oto.birlestir(L, MA, MA["esik"])
bak(len(Y) == 2 and p < MA["esik"], f"bitişik farklı dükkân (PRENS/PEKİN KUAFÖR, p={p:.2f}) birleşmez")
L = [kayit("KARDELEN BAYAN KUAFÖRÜ", 0), kayit("KARDELEN BAYAN KUAFORU", 5)]
Y, _ = oto.birlestir(L, MA, MA["esik"])
bak(len(Y) == 1, "aynı dükkânın iki okuması gerçek modelle birleşir")

# 4) __ayri__ korunur (doğrudan ve köprü kaydı üzerinden)
L = [kayit("ŞEHİTOĞULLARI YAPI", 0, ayri={(0, 0)}), kayit("ŞEHİTOĞULLARI YAPI MALZEMELERİ", 7, ayri={(0, 1)})]
Y, _ = oto.birlestir(L, None, 0.5, puanlayici=hep_bir)
bak(len(Y) == 2, "__ayri__ kararlı iki kayıt (p=1.0) birleşmez")
L = [kayit("ŞEHİTOĞULLARI", 0, ayri={(0, 0)}), kayit("ŞEHİTOĞULLARI YAPI", 5),
     kayit("ŞEHİTOĞULLARI YAPI MLZ", 10, ayri={(0, 1)})]
Y, _ = oto.birlestir(L, None, 0.5, puanlayici=hep_bir)
bak(len(Y) == 2, f"__ayri__ köprü kaydı üzerinden de birleşmez ({len(Y)} küme)")

# 5) iki farklı Claude adı birleşmez
L = [kayit("METRO SÜ", 0, onay=True), kayit("METRO SÜT", 5, onay=True)]
Y, _ = oto.birlestir(L, None, 0.5, puanlayici=hep_bir)
bak(len(Y) == 2, "Claude onaylı iki farklı ad birleşmez")

# 6) uygula: Claude kararlı kayıt ret almaz; diğerleri bant alır; açıklama yazılır
MB = {"ozellik": ["ad_uzunluk"], "ort": [0.0], "olcek": [1.0], "katsayi": [-50.0], "sabit": 0.0,
      "esik": {"ret": 0.2, "kabul": 0.9}}
MODEL = {"surum": oto.SURUM, "birlestir": {**MA}, "dukkan_mi": {"tam": MB, "sunucusuz": MB}}
L = [kayit("REKLAM PANOSU", 0, kirp="k/D1_1.jpg"), kayit("ONAYLI DÜKKAN", 100, kirp="k/D1_2.jpg", onay=True),
     kayit("KARARLI DÜKKAN", 200, kirp="k/D1_3.jpg")]
KY = [{"kirp": b["kanit"][0], "anahtar": b["anahtar"], "ad": b["ad"], "metin": b["ad"]} for b in L]
KARAR = {"k/D1_3.jpg|KARARLI DÜKKAN": {"ad": "KARARLI DÜKKAN"}}
with tempfile.TemporaryDirectory() as td:
    Y = oto.uygula(L, KY, KARAR, None, MODEL, td, adimlar=("B",))
adlar = {b["ad"] for b in Y}
bak("ONAYLI DÜKKAN" in adlar and "KARARLI DÜKKAN" in adlar, "Claude onaylı / claude_karar'lı kayıt ret almaz")
bak("REKLAM PANOSU" not in adlar and len(oto.SON["ret"]) == 1 and oto.SON["ret"][0]["oto_neden"],
    "kararsız düşük puanlı kayıt otomatik ret alır, nedeni yazılır")
bak(oto.SON["bant"]["claude"] == 2, "Claude kararlı kayıtlar 'claude' bandında sayılır")

# 7) kapalıyken / model yokken / model bozukken liste aynen döner
os.environ.pop("OTOMATIK_SUZME", None)
L = [kayit("X", 0)]
bak(oto.tekil_kancasi(L, [], {}, None) is L, "kapalıyken (varsayılan) aynı nesne döner")
os.environ["OTOMATIK_SUZME"] = "1"
eski = oto.MODEL_YOL
with tempfile.TemporaryDirectory() as td:
    oto.MODEL_YOL = os.path.join(td, "yok.json")
    oto.model_yukle.__defaults__ = (oto.MODEL_YOL,)
    bak(oto.tekil_kancasi(L, [], {}, None) is L, "açık ama model yok -> aynı nesne döner (hat kırılmaz)")
    with open(oto.MODEL_YOL, "w", encoding="utf-8") as f:
        f.write("{bozuk")
    bak(oto.model_yukle(oto.MODEL_YOL) is None, "bozuk model -> None")
    with open(oto.MODEL_YOL, "w", encoding="utf-8") as f:
        json.dump({"surum": 999, "dukkan_mi": {}, "birlestir": {}}, f)
    bak(oto.model_yukle(oto.MODEL_YOL) is None, "sürüm uyumsuz model -> None")
oto.MODEL_YOL = eski
oto.model_yukle.__defaults__ = (eski,)
os.environ.pop("OTOMATIK_SUZME", None)

# 8) K1 (2026-12-01): model.json legacy_claude işaretli, SİLİNMEDİ, Claude'lu canlı hatta varsayılan KAPALI
import ast  # noqa: E402
import hashlib  # noqa: E402
import subprocess  # noqa: E402
bak(oto.LEGACY_CLAUDE is True and oto.ETIKET_KAYNAK == "claude_offline", "kod: LEGACY_CLAUDE=True, etiket claude_offline")
if os.path.exists(oto.MODEL_YOL):
    sha0 = hashlib.sha256(open(oto.MODEL_YOL, "rb").read()).hexdigest()
    m = oto.model_yukle(oto.MODEL_YOL)
    bak(m is not None and m.get("legacy_claude") is True and m.get("etiket_kaynak") == "claude_offline",
        "gerçek model.json yüklenince legacy_claude/etiket_kaynak meta'sı taşır")
    bak(hashlib.sha256(open(oto.MODEL_YOL, "rb").read()).hexdigest() == sha0, "model_yukle model.json baytlarını değiştirmez")
else:
    bak(True, "model.json yok (temiz klon): meta testi atlandı")
    bak(True, "model.json yok: bayt testi atlandı")
temiz = {k: v for k, v in os.environ.items() if k not in ("OTOMATIK_SUZME", "OTOMATIK_MOD")}
r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import otomatik_suzme as o, "
                    "otomatik_mod as m; print(o.acik(), m.acik())", KOK], capture_output=True, text=True, env=temiz,
                   cwd=KOK)
bak(r.stdout.strip() == "False False", f"ortam/argv bayraksız yeni süreçte acik() ikisi de False ({r.stdout.strip()!r})")
L = [kayit("Y", 0)]
bak(os.path.exists(oto.MODEL_YOL) is False or oto.tekil_kancasi(L, [], {}, None) is L,
    "model.json VARKEN de kapalıyken tekil_kancasi listeyi aynen döndürür")
# model_yukle yalnız iki yerden çağrılır, ikisi de açık istek bayrağının arkasında
cagiran = []
for ad in ("otomatik_suzme.py", "otomatik_mod.py", "dukkan_tekil.py", "envanter_cikti.py", "dukkan_oku.py"):
    for d in ast.walk(ast.parse(open(os.path.join(KOK, ad), encoding="utf-8").read())):
        if isinstance(d, ast.FunctionDef) and any(isinstance(c, ast.Call) and getattr(c.func, "attr", getattr(
                c.func, "id", "")) == "model_yukle" for c in ast.walk(d)):
            cagiran.append(f"{ad}:{d.name}")
bak(sorted(cagiran) == ["otomatik_mod.py:model_al", "otomatik_suzme.py:tekil_kancasi"],
    f"model_yukle çağıranları yalnız tekil_kancasi (OTOMATIK_SUZME) ve otomatik_mod.model_al (legacy reddi): {cagiran}")

if HATA:
    print("FAIL:", len(HATA), "test:", HATA)
    sys.exit(1)
print("SONUÇ: otomatik süzme 20/20 birim testi geçti")
