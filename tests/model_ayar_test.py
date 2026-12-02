# -*- coding: utf-8 -*-
"""Tek model ayar noktası (2026-12-01; AD OKUMA 8B'YE DÖNDÜ, tür/kova/yol 30B): ağ YOK, sahte bağlantı.
  - ad okuma (dukkan_oku._sor) ve okuma v2 (okuma_v2.sor) isteği 8B'ye ve YEREL Ollama'ya gider (eski 800/700 jeton)
  - kova (kova_yerel._sor) ve sunucu okuma (tabela_sunucu_model.oku, ham 30B) isteği 30B'ye ve ORTAK SUNUCUYA gider;
    kova ad okumanın yerele dönmesinden ETKİLENMEZ
  - düşünen 30B için jeton ayarı (num_ctx 8192, num_predict >= 1800) gönderilir: sahte sunucu küçük bütçede
    gerçek 30B gibi BOŞ içerik döndürür -> ayar yoksa test kırılır ("boş dönmüyor")
  - ortak sunucu koruması: erişilemezse yerele düşülmez (çıkış), başka model yüklüyse / >30 istek onaysız çıkış
  - C3: model adları yalnız model_ayar.py'de (8B adı da); çağrı yerlerinde sabit model adı yok (AST taraması)
"""
import ast
import io
import json
import os
import re
import sys
import tempfile

TESTLER = os.path.dirname(os.path.abspath(__file__))
KOK = os.path.dirname(TESTLER)
sys.path.insert(0, KOK)
sys.argv = [sys.argv[0]]
for _k in ("MODEL_AD_OKUMA", "MODEL_TUR", "MODEL_KOVA", "MODEL_YOL", "MODEL_SUNUCU", "OKUMA_SUNUCU", "OLLAMA_SUNUCU",
           "TUR_SUNUCU", "TUR_MODEL", "TUR_CEPHE_MODEL", "TUR_SUNUCU_ONAY", "AD_OKUMA_NUM_PREDICT",
           "HAIKU_API_KEY", "HAIKU_ACIK", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL"):
    os.environ.pop(_k, None)

import requests  # noqa: E402

import model_ayar as ma  # noqa: E402

HATA, GEC = [], [0]


def bak(kosul, ad):
    if kosul:
        GEC[0] += 1
        print("  ok  ", ad)
    else:
        HATA.append(ad)
        print("  FAIL", ad)


class Cevap:
    def __init__(self, j):
        self._j = j

    def raise_for_status(self):
        pass

    def json(self):
        return self._j


ISTEK = []


def sahte_post(url, json=None, timeout=None, **_):          # noqa: A002
    """Gerçek 30B gibi: düşünen modelde num_predict < 1800 ya da num_ctx < 8192 ise içerik BOŞ."""
    ISTEK.append({"url": url, "govde": json})
    o = (json or {}).get("options") or {}
    if ma.dusunen_model(json.get("model")) and (o.get("num_predict", 0) < 1800 or o.get("num_ctx", 0) < 8192):
        return Cevap({"message": {"content": ""}})
    icerik = {"dukkanlar": [{"ad": "YILMAZ MARKET", "metin": "YILMAZ MARKET", "kesik": False}],
              "sonuc": "kova", "bicim": "yuvarlak", "category": "x", "nesne": "dukkan_cephesi",
              "yazilar": [{"metin": "YILMAZ MARKET", "rol": "dukkan_adi", "kesik": False}]}
    return Cevap({"message": {"content": __import__("json").dumps(icerik, ensure_ascii=False)}})


def gorsel(klasor, ad):
    from PIL import Image
    y = os.path.join(klasor, ad)
    os.makedirs(os.path.dirname(y), exist_ok=True)
    Image.new("RGB", (120, 60), (200, 50, 50)).save(y, "JPEG")
    return y


def cagrilar():
    print("== çağrı yerleri: ad okuma 8B @ yerel; tür/kova/yol/LLM 30B @ ortak sunucu")
    bak(ma.MODEL_AD_OKUMA == "qwen3-vl:8b-instruct" and ma.MODEL_KOVA == ma.MODEL_TUR == ma.MODEL_YOL == ma.MODEL_LLM == "qwen3-vl:30b",
        "model_ayar: ad okuma 8B; kova / tür / yol / LLM = qwen3-vl:30b")
    bak(ma.ADRES_AD_OKUMA == ma.OLLAMA_YEREL and ma.ADRES_KOVA == ma.SUNUCU, "adresler: ad okuma yerel, kova ortak sunucu")
    import dukkan_oku as d
    import kova_yerel
    import okuma_v2
    import tabela_sunucu_model as tm
    bak(d.MODEL == ma.MODEL_AD_OKUMA and d.OLLAMA == ma.OLLAMA_YEREL and not d.SUNUCU,
        f"dukkan_oku.MODEL {d.MODEL} @ {d.OLLAMA} (yerel Ollama)")
    bak(kova_yerel.MODEL == ma.MODEL_KOVA and kova_yerel.MODEL == "qwen3-vl:30b", f"kova_yerel.MODEL {kova_yerel.MODEL}")
    eski_post, eski_k = requests.post, d.KLASOR
    requests.post = sahte_post
    try:
        with tempfile.TemporaryDirectory() as tmp:
            d.KLASOR = tmp
            gorsel(tmp, "kirp/a_tabela.jpg")
            ISTEK.clear()
            r = d._sor("kirp/a_tabela.jpg")
            g = ISTEK[-1]
            bak(g["url"] == ma.OLLAMA_YEREL + "/api/chat" and g["govde"]["model"] == "qwen3-vl:8b-instruct",
                f"ad okuma isteği 8B @ yerel Ollama ({g['govde']['model']} @ {g['url']})")
            o = g["govde"]["options"]
            bak(o["num_ctx"] == 4096 and o["num_predict"] == 800 and o["temperature"] == 0,
                f"ad okuma 8B eski ayar (4096/800) gidiyor {o}")
            bak(len(r) == 1 and r[0]["ad"] == "YILMAZ MARKET", "ad okuma BOŞ dönmüyor (sahte 8B)")
            ISTEK.clear()
            c = kova_yerel._sor(gorsel(tmp, "kirp/b_kova.jpg"), "istem")
            g = ISTEK[-1]
            bak(g["govde"]["model"] == "qwen3-vl:30b" and g["url"].startswith(ma.SUNUCU)
                and g["govde"]["options"]["num_predict"] >= 1800, f"kova isteği 30B @ ortak sunucu, ayar {g['govde']['options']}")
            bak(c.get("sonuc") == "kova", "kova BOŞ dönmüyor (sahte 30B)")
            bak(g["govde"]["options"]["num_predict"] == 1800, "kova bütçesi 1800 tabanında")
            ISTEK.clear()
            v = okuma_v2.sor("kirp/a_tabela.jpg")
            g = ISTEK[-1]
            bak(g["govde"]["model"] == "qwen3-vl:8b-instruct" and g["url"] == ma.OLLAMA_YEREL + "/api/chat"
                and g["govde"]["options"]["num_predict"] == 700 and g["govde"]["options"]["num_ctx"] == 6144
                and v["yazilar"] and v.get("model") == "qwen3-vl:8b-instruct",
                "okuma_v2 8B @ yerel, eski ayar (6144/700), boş değil, kayıtta model alanı")
            ISTEK.clear()
            metin, _ = tm.oku("AAAA", ma.MODEL_30B)
            g = ISTEK[-1]["govde"]
            bak(g["messages"][0]["role"] == "system" and g["options"]["num_predict"] >= 1800 and json.loads(metin)["dukkanlar"],
                "sunucu okuma (tabela_sunucu_oku) ham 30B: sistem istemi + jeton ayarı istekte, boş değil")
            ISTEK.clear()
            tm.oku("AAAA", tm.AD)
            bak("options" not in ISTEK[-1]["govde"], "envanter-tabela (eski önbellekli) yolu ayar göndermez (aynı)")
            # negatif kontrol: eski ayar (num_predict 800) 30B'de boş döner -> ölçü duyarlı
            r0 = sahte_post("x", {"model": "qwen3-vl:30b", "options": {"num_ctx": 4096, "num_predict": 800}})
            bak(r0.json()["message"]["content"] == "", "negatif kontrol: eski 4096/800 ayarı sahte 30B'de BOŞ")
    finally:
        requests.post, d.KLASOR = eski_post, eski_k


def koruma():
    print("== ortak sunucu koruması (yerele düşme yok)")
    import dukkan_oku as d
    eski = requests.get

    def ulasilamaz(*a, **k):
        raise requests.ConnectionError("kapalı")

    def baska(*a, **k):
        return Cevap({"models": [{"name": "gemma3:27b"}]})

    def bos(*a, **k):
        return Cevap({"models": []})
    try:
        for ad, f, n, bek in (("erişilemez", ulasilamaz, 5, "ERİŞİLEMİYOR"), ("başka model yüklü", baska, 5, "BAŞKA MODEL"),
                              ("> 30 istek onaysız", bos, 31, "onayı gerekir")):
            requests.get = f
            try:
                d.tur_sunucu_kontrol(ma.SUNUCU, ma.MODEL_30B, n)
                bak(False, f"{ad}: çıkmalıydı")
            except SystemExit as e:
                bak(bek in str(e), f"{ad}: açık hata ile durur, yerele düşmez")
        requests.get = bos
        d.tur_sunucu_kontrol(ma.SUNUCU, ma.MODEL_30B, 20)
        d.tur_sunucu_kontrol(ma.OLLAMA_YEREL, ma.MODEL_AD_OKUMA, 5000)
        bak(True, "yerel 8B ad okuma: ortak sunucu kontrolüne takılmaz (toplu istek onayı gerekmez)")
        bak(True, "≤ 30 istek, sunucu boş: geçer")
    finally:
        requests.get = eski
    bak(ma.eszamanli(4) == 2 and ma.eszamanli(1) == 1, "eşzamanlılık üst sınırı 2")


def yenileme():
    print("== okuma_yenile (Adım B): boş içerik kayda geçmez; takas yalnız 8B kayıtları değiştirir, eskiyi _onceki'ye koyar")
    import dukkan_oku as d
    import okuma_yenile as oy
    eski = (requests.get, oy._asil_post, d.KLASOR, oy.ARA, oy.SECIM, oy.LIMIT, d.MODEL, d.OLLAMA)
    try:
        d.MODEL, d.OLLAMA = ma.MODEL_AD_OKUMA, ma.OLLAMA_YEREL           # varsayılan 8B: yenileme (B) reddedilir
        try:
            oy.oku()
            bak(False, "8B ad okumada yenileme (B) çıkmalıydı")
        except SystemExit as e:
            bak("30B ile" in str(e), "ad okuma 8B iken okuma_yenile (B) reddedilir (yalnız bilinçli 30B denemesi)")
        d.MODEL, d.OLLAMA = ma.MODEL_30B, ma.SUNUCU                      # bilinçli deneme ayarı
        with tempfile.TemporaryDirectory() as tmp:
            d.KLASOR, oy.ARA, oy.SECIM, oy.LIMIT = tmp, os.path.join(tmp, "_yenileme_30b"), "dukkan", None
            gorsel(tmp, "kirp/a_tabela.jpg")
            gorsel(tmp, "kirp/c_tabela.jpg")
            canli = {"kirp/a_tabela.jpg": {"yer": "Y1", "model": oy.ESKI_8B, "dukkanlar": [{"ad": "ESKI"}]},
                     "kirp/b_tabela.jpg": {"yer": "Y2", "model": "claude_goz", "dukkanlar": [{"ad": "CLAUDE"}]},
                     "kirp/c_tabela.jpg": {"yer": "Y3", "model": oy.ESKI_8B, "dukkanlar": []}}
            d._yaz_json(os.path.join(tmp, "dukkan_okuma.json"), canli)
            requests.get = lambda *a, **k: Cevap({"models": []})
            oy._asil_post = lambda url, json=None, **k: Cevap({"message": {"content": ""}, "done_reason": "length"})  # noqa
            oy.oku()
            bak(d._oku_json(os.path.join(oy.ARA, "dukkan_okuma.json")) == {}, "BOŞ içerik ara dosyaya yazılmadı (eski okuma ezilmez)")
            oy._asil_post = sahte_post
            oy.oku()
            ara = d._oku_json(os.path.join(oy.ARA, "dukkan_okuma.json"))
            bak(set(ara) == {"kirp/a_tabela.jpg", "kirp/c_tabela.jpg"} and all(v["model"] == ma.MODEL_30B for v in ara.values())
                and ara["kirp/a_tabela.jpg"]["yer"] == "Y1", "yalnız 8B kayıtlar 30B ile okundu (claude_goz sorulmadı), yer korunur")
            oy.takas()
            yeni = d._oku_json(os.path.join(tmp, "dukkan_okuma.json"))
            onceki = [os.path.join(r, f) for r, _, fs in os.walk(os.path.join(tmp, "_onceki")) for f in fs]
            bak(yeni["kirp/b_tabela.jpg"] == canli["kirp/b_tabela.jpg"] and yeni["kirp/a_tabela.jpg"]["model"] == ma.MODEL_30B
                and len(onceki) == 1 and d._oku_json(onceki[0]) == canli, "takas: claude_goz aynen, 8B -> 30B, eski dosya _onceki'de")
    finally:
        requests.get, oy._asil_post, d.KLASOR, oy.ARA, oy.SECIM, oy.LIMIT, d.MODEL, d.OLLAMA = eski


SEKIZ_B = re.compile(r"8b(\b|-|_)|qwen3\.8", re.I)
MODEL_AD = re.compile(r"^((qwen[\w.\-]*|gemma[\w.\-]*|llama[\w.\-]*|llava[\w.\-]*|mistral[\w.\-]*)(:[\w.\-]+)|claude-[\w.\-]+)$", re.I)
# tarihsel ETİKET (çağrı değil): model alanı olmayan eski kayıtların hangi modelle yazıldığını gösterir
IZINLI_8B = {("dukkan_tur.py", "qwen3-vl:8b-instruct")}


def _sabitler(yol):
    agac = ast.parse(open(yol, encoding="utf-8").read())
    belge = set()
    for n in ast.walk(agac):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and n.body \
                and isinstance(n.body[0], ast.Expr) and isinstance(getattr(n.body[0], "value", None), ast.Constant):
            belge.add(id(n.body[0].value))
    return [n.value for n in ast.walk(agac) if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and id(n) not in belge]


def tarama():
    print("== C3: model adları yalnız model_ayar.py'de; 8B yalnız ad okuma sabiti")
    dosyalar = [os.path.join(KOK, a) for a in os.listdir(KOK) if a.endswith(".py")] + \
        [os.path.join(KOK, "arac", a) for a in os.listdir(os.path.join(KOK, "arac")) if a.endswith(".py")]
    sabit_ad, sekiz = [], []
    for y in dosyalar:
        ad = os.path.relpath(y, KOK)
        if ad == "model_ayar.py":
            continue
        for s in _sabitler(y):
            if MODEL_AD.match(s.strip()):
                sabit_ad.append(f"{ad}: {s}")
            if SEKIZ_B.search(s) and (ad, s) not in IZINLI_8B and ("qwen" in s.lower() or "vl" in s.lower()):
                sekiz.append(f"{ad}: {s[:60]}")
    tarihsel = [f"{a}: {s}" for a, s in IZINLI_8B]
    bak(not [x for x in sabit_ad if not any(x == t for t in tarihsel)],
        f"model_ayar dışında sabit model adı yok (izinli tarihsel etiket: {tarihsel}); bulunan {sabit_ad}")
    bak(not sekiz, f"8B model adı model_ayar dışında .py çağrı yerinde yok ({sekiz})")
    cfg = [s for s in _sabitler(os.path.join(KOK, "model_ayar.py")) if SEKIZ_B.search(s) and MODEL_AD.match(s.strip())]
    bak(cfg == ["qwen3-vl:8b-instruct"], f"model_ayar.py'de tek 8B model adı: ad okuma ({cfg})")
    env = os.path.join(KOK, ".env")
    if os.path.exists(env):
        etkin = [s.split("=", 1)[0] for s in open(env, encoding="utf-8").read().splitlines()
                 if s.strip() and not s.lstrip().startswith("#") and "=" in s and SEKIZ_B.search(s.split("=", 1)[1])]
        bak(not etkin, f".env'de etkin 8B değer yok (anahtar adları: {etkin})")


if __name__ == "__main__":
    cagrilar()
    koruma()
    yenileme()
    tarama()
    print(f"SONUÇ: model ayar {GEC[0]}/{GEC[0] + len(HATA)} geçti" + (f"; KALDI: {HATA}" if HATA else ""))
    sys.exit(1 if HATA else 0)
