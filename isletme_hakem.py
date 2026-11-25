# -*- coding: utf-8 -*-
#
# İşletme HAKEM sayfası — "bu tabela hangi tür işletmenin?" (isletme_hat.py doğruluk ölçümü)
# --------------------------------------------------------------------------------------------
# Örnek (TOHUM sabit, ilk açılışta seçilir ve secim.json'a yazılır; sonra değişmez):
#   kural  : 40 işletme, türü anahtar kelimeyle bulunmuş
#   ai     : 40 işletme, türü Gemma (metinden) bulmuş
#   yeniden: 20 işletme, metni ilk okumada boş çıkıp Qwen3-VL ile YENİDEN okunmuş (uydurma var mı?)
# Gruplar kullanıcıya gösterilmez (karışık sıra). Kullanıcı: doğru tür + "metin doğru mu?".
#
# Çıktı : _egitim/isletme_hakem/secim.json, cevap.json
#   python isletme_hakem.py            -> http://127.0.0.1:8009
#   python isletme_hakem.py rapor      doğruluk (kaynağa göre)

import json
import os
import random
import sys
from collections import Counter

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse

import isletme_hat as h

_KOKIN = os.path.dirname(os.path.abspath(__file__))
KLASOR = os.path.join(_KOKIN, "_egitim", "isletme_hakem")
SECIM_YOL = os.path.join(KLASOR, "secim.json")
CEVAP_YOL = os.path.join(KLASOR, "cevap.json")
ADET = {"kural": 40, "ai": 40, "yeniden": 20}
TOHUM = 7

TURLER = [(k, v) for k, v in h.TURLER.items() if k != "bilinmiyor"]
# d/k/y = metin dogru/kismen/yanlış tuşları, türe verilmez (sayfadaki keydown işleyicisi onları ayırır).
# 2026-11-25: tür sayısı (39) eski 28 tuşu aştı -> tuş listesi genişletildi; denetim içe aktarmada değil main'de.
TUSLAR = "1234567890qwertauıopğüsfghjlşizxcvbnmöç"


def tus_kontrol():
    """Her türe bir tuş yoksa hakem sayfasını başlatma (içe aktarma çökmesin diye main'de çağrılır)."""
    if len(TUSLAR) < len(TURLER):
        raise SystemExit(f"her türe bir tuş gerekir: {len(TURLER)} tür, {len(TUSLAR)} tuş (TUSLAR'a ekle)")
    if len(set(TUSLAR)) != len(TUSLAR) or set(TUSLAR) & set("dky."):
        raise SystemExit("TUSLAR yinelenen veya ayrılmış (d k y .) tuş içeriyor")

app = FastAPI()


def _oku(yol, bos):
    if os.path.exists(yol):
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    return bos


def _yaz(yol, veri):
    os.makedirs(KLASOR, exist_ok=True)
    tmp = yol + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=1)
    os.replace(tmp, yol)


def _grup(p):
    if "yeniden" in p.get("metin_kaynak", ""):
        return "yeniden"
    return "ai" if "ai" in p.get("tur_kaynak", "") else "kural"


def secim():
    s = _oku(SECIM_YOL, None)
    if s:
        return s
    with open(h.GEOJSON_YOL, encoding="utf-8") as f:
        isl = [x["properties"] for x in json.load(f)["features"]]
    rnd = random.Random(TOHUM)
    s = []
    for g, n in ADET.items():
        aday = [p for p in isl if _grup(p) == g and p.get("kanit_kare")
                and os.path.exists(os.path.join(_KOKIN, p["kanit_kare"]))]
        for p in rnd.sample(aday, min(n, len(aday))):
            s.append({"no": str(len(s)), "grup": g, "ad": p["ad"], "tur": p["tur"], "alt_tur": p["alt_tur"],
                      "tur_guven": p["tur_guven"], "tabela_metni": p["tabela_metni"], "kare": p["kanit_kare"],
                      "adres": p["tam_adres"], "tabela_idler": p["tabela_idler"]})
    rnd.shuffle(s)
    _yaz(SECIM_YOL, s)
    return s


@app.get("/api/liste")
def liste():
    s = secim()
    return {"liste": [{k: v for k, v in x.items() if k not in ("grup",)} for x in s],
            "cevap": _oku(CEVAP_YOL, {}), "turler": [[t, k, ad] for t, (k, ad) in zip(TUSLAR, TURLER)]}


@app.get("/kare/{no}")
def kare(no: str):
    x = next((x for x in secim() if x["no"] == no), None)
    if not x:
        raise HTTPException(404)
    return FileResponse(os.path.join(_KOKIN, x["kare"]))


@app.post("/api/cevap")
def cevap_ver(v: dict = Body(...)):
    no, tur, metin = str(v.get("no")), v.get("tur"), v.get("metin")
    if not any(x["no"] == no for x in secim()) or (tur not in h.TURLER and tur != "okunamiyor"):
        raise HTTPException(400)
    c = _oku(CEVAP_YOL, {})
    c[no] = {"tur": tur, "metin": metin}
    _yaz(CEVAP_YOL, c)
    return {"tamam": len(c)}


@app.get("/", response_class=HTMLResponse)
def ana():
    return """<!doctype html><html lang="tr"><head><meta charset="utf-8"><title>İşletme hakemi</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{font:15px system-ui,sans-serif;margin:0;background:#f4f4f5;color:#18181b}
main{max-width:980px;margin:0 auto;padding:16px;display:grid;grid-template-columns:1fr 330px;gap:16px}
img{width:100%;max-height:520px;object-fit:contain;background:#000;border-radius:8px}
.kutu{background:#fff;border-radius:8px;padding:12px;margin-bottom:10px}
.metin{white-space:pre-wrap;font-family:ui-monospace,monospace;font-size:13px;background:#fafafa;padding:8px;border-radius:6px}
.tur{display:block;width:100%;text-align:left;margin:2px 0;padding:5px 8px;border:1px solid #d4d4d8;background:#fff;border-radius:6px;cursor:pointer;font-size:13px}
.tur.ai{border-color:#2563eb;background:#eff6ff}.tur.sec{background:#16a34a;color:#fff;border-color:#16a34a}
.tus{display:inline-block;width:18px;color:#71717a;font-family:monospace}
.ust{display:flex;justify-content:space-between;align-items:center}
button.nav{padding:6px 12px}
@media(max-width:760px){main{grid-template-columns:1fr}}
</style></head><body><main>
<section><div class="ust"><b id="sira"></b><span><button class="nav" id="geri">◀</button> <button class="nav" id="ileri">▶</button></span></div>
<img id="foto" alt="tabela">
<div class="kutu"><div style="font-size:12px;color:#71717a">Okunan metin</div><div class="metin" id="metin"></div>
<div style="margin-top:8px">Metin doğru mu?
 <label><input type="radio" name="m" value="dogru"> doğru (D)</label>
 <label><input type="radio" name="m" value="kismen"> kısmen (K)</label>
 <label><input type="radio" name="m" value="yanlis"> yanlış/uydurma (Y)</label></div>
<div style="font-size:12px;color:#71717a;margin-top:6px" id="adres"></div></div>
<div class="kutu" style="font-size:13px">Mavi = sistemin tahmini. Doğru türü seçin (tuş). Tabela okunamıyorsa <b>.</b> (nokta).
Metin işaretlenmeden tür seçilirse "doğru" sayılmaz, boş kalır.</div></section>
<aside class="kutu" id="turler"></aside>
</main><script>
let L=[],C={},T=[],i=0;
const $=id=>document.getElementById(id);
async function yukle(){const d=await (await fetch('/api/liste')).json();L=d.liste;C=d.cevap;T=d.turler;
 i=Math.max(0,L.findIndex(x=>!C[x.no]));if(i<0)i=0;goster();}
function goster(){const x=L[i],c=C[x.no]||{};
 $('sira').textContent=`${i+1} / ${L.length} · cevaplanan ${Object.keys(C).length}`;
 $('foto').src='/kare/'+x.no;$('metin').textContent=x.tabela_metni||'(boş)';$('adres').textContent=x.adres||'';
 document.querySelectorAll('input[name=m]').forEach(r=>r.checked=(r.value===c.metin));
 $('turler').innerHTML=T.map(([t,k,ad])=>`<button class="tur ${k===x.tur?'ai':''} ${k===c.tur?'sec':''}" data-k="${k}"><span class="tus">${t}</span>${ad}</button>`).join('')+
  `<button class="tur ${c.tur==='okunamiyor'?'sec':''}" data-k="okunamiyor"><span class="tus">.</span>Okunamıyor / karar verilemez</button>`;
 document.querySelectorAll('.tur').forEach(b=>b.onclick=()=>kaydet(b.dataset.k));}
async function kaydet(tur){const x=L[i];const m=document.querySelector('input[name=m]:checked')?.value||null;
 await fetch('/api/cevap',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({no:x.no,tur,metin:m})});
 C[x.no]={tur,metin:m};if(i<L.length-1)i++;goster();}
document.addEventListener('keydown',e=>{const k=e.key.toLocaleLowerCase('tr');
 if(k==='d'||k==='k'||k==='y'){const v={d:'dogru',k:'kismen',y:'yanlis'}[k];document.querySelector(`input[value=${v}]`).checked=true;return;}
 if(k==='.'){kaydet('okunamiyor');return;}
 if(e.key==='ArrowRight'){i=Math.min(L.length-1,i+1);goster();return;} if(e.key==='ArrowLeft'){i=Math.max(0,i-1);goster();return;}
 const t=T.find(([tt])=>tt===k);if(t)kaydet(t[1]);});
$('geri').onclick=()=>{i=Math.max(0,i-1);goster();};$('ileri').onclick=()=>{i=Math.min(L.length-1,i+1);goster();};
yukle();
</script></body></html>"""


def rapor():
    s, c = secim(), _oku(CEVAP_YOL, {})
    print(f"Cevaplanan: {len(c)}/{len(s)}")
    for g in ADET:
        xs = [x for x in s if x["grup"] == g and x["no"] in c]
        if not xs:
            continue
        karar = [x for x in xs if c[x["no"]]["tur"] != "okunamiyor"]
        dogru = sum(1 for x in karar if c[x["no"]]["tur"] == x["tur"])
        m = Counter(c[x["no"]].get("metin") for x in xs)
        print(f"  {g:<8} tür doğru {dogru}/{len(karar)}"
              f"{f' (%{100 * dogru / len(karar):.0f})' if karar else ''} · okunamıyor {len(xs) - len(karar)}"
              f" · metin: doğru {m['dogru']} kısmen {m['kismen']} yanlış {m['yanlis']}")
    hatalar = Counter((x["tur"], c[x["no"]]["tur"]) for x in s
                      if x["no"] in c and c[x["no"]]["tur"] not in (x["tur"], "okunamiyor"))
    if hatalar:
        print("En sık karışan (sistem -> doğru):")
        for (a, b), n in hatalar.most_common(8):
            print(f"  {h.TURLER[a]} -> {h.TURLER.get(b, b)}: {n}")


if __name__ == "__main__":
    tus_kontrol()
    if len(sys.argv) > 1 and sys.argv[1] == "rapor":
        rapor()
    else:
        import uvicorn
        print("İşletme hakemi -> http://127.0.0.1:8009")
        uvicorn.run(app, host="127.0.0.1", port=8009)
