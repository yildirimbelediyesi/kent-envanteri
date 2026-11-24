# -*- coding: utf-8 -*-
#
# Yapay yol hasarı ONAY sayfası — eğitime yalnız insan onaylı örnekler girer
# ------------------------------------------------------------------------
# comfy_yapay_hasar.py'nin ürettiği her örnek için hasarın YAKIN görüntüsü (etiket
# kutusu çizili) ve tüm kare gösterilir; kullanıcı "iyi / kötü / tür yanlış" der.
#   iyi        : gerçekçi ve türü doğru  -> eğitime girer
#   kotu       : gerçekçi değil (levha, silik, anlamsız) -> atılır
#   tur_yanlis : gerçekçi ama başka tür (ör. timsah sırtı yerine tek çatlak) -> atılır
#   onemsiz    : gerçekçi ama Yıldırım Belediyesi bunu HASAR SAYMAZ (ince yüzey çatlağı vb.)
#                -> eğitimde 'hasar değil' örneği (etiketsiz arka plan) olarak kullanılabilir
#
# Çıktı: _sentetik/yol_onay.json {örnek_adı: "iyi|kotu|tur_yanlis"}
# Çalıştırma: python sentetik_onay.py   -> http://127.0.0.1:8004

import io
import json
import os

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response
from PIL import Image, ImageDraw

_KOKIN = os.path.dirname(os.path.abspath(__file__))
KLASOR = os.path.join(_KOKIN, "_sentetik", "yol")
ONAY_YOL = os.path.join(_KOKIN, "_sentetik", "yol_onay.json")
SECIM_YOL = os.path.join(_KOKIN, "_sentetik", "yol_onay_secim.json")
KARARLAR = {"iyi", "kotu", "tur_yanlis", "onemsiz"}
TUR_AD = {"cukur": "Çukur", "timsah_sirti": "Timsah sırtı", "rogar_cokmesi": "Rögar çökmesi", "yama": "Yama"}

app = FastAPI()


def _ornekler():
    o = {}
    for ad in sorted(os.listdir(KLASOR)):
        if ad.endswith(".json"):
            with open(os.path.join(KLASOR, ad), encoding="utf-8") as f:
                j = json.load(f)
            if os.path.exists(os.path.join(KLASOR, ad[:-5] + ".png")):
                o[ad[:-5]] = j
    return o


def _oku():
    if os.path.exists(ONAY_YOL):
        with open(ONAY_YOL, encoding="utf-8") as f:
            return json.load(f)
    return {}


@app.get("/api/liste")
def liste():
    # yol_onay_secim.json varsa yalnız o örnekler (ör. eğitime onaysız girecek en riskli 20'si)
    secim = None
    if os.path.exists(SECIM_YOL):
        with open(SECIM_YOL, encoding="utf-8") as f:
            secim = set(json.load(f))
    return {"liste": [{"ad": k, "tur": TUR_AD.get(v["tur"], v["tur"])} for k, v in _ornekler().items()
                      if secim is None or k in secim],
            "onay": _oku()}


@app.get("/goruntu/{ad}/{tip}")
def goruntu(ad: str, tip: str):
    o = _ornekler().get(ad)
    if not o or tip not in ("yakin", "tum"):
        raise HTTPException(404)
    im = Image.open(os.path.join(KLASOR, ad + ".png")).convert("RGB")
    x0, y0, x1, y1 = o["kutu_xyxy"]
    if tip == "yakin":
        pad = max(40, (x1 - x0) // 2)
        im = im.crop((max(0, x0 - pad), max(0, y0 - pad), min(im.width, x1 + pad), min(im.height, y1 + pad)))
        im = im.resize((720, max(1, round(720 * im.height / im.width))), Image.LANCZOS)
    else:
        ImageDraw.Draw(im).rectangle((x0, y0, x1, y1), outline=(255, 40, 40), width=3)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=88)
    return Response(b.getvalue(), media_type="image/jpeg")


@app.post("/api/karar")
def karar(veri: dict = Body(...)):
    ad, d = str(veri.get("ad", "")), veri.get("karar")
    if ad not in _ornekler() or d not in KARARLAR:
        raise HTTPException(400)
    onay = _oku()
    onay[ad] = d
    gecici = ONAY_YOL + ".tmp"
    with open(gecici, "w", encoding="utf-8") as f:
        json.dump(onay, f, ensure_ascii=False, indent=1)
    os.replace(gecici, ONAY_YOL)
    return {"tamam": True}


@app.get("/", response_class=HTMLResponse)
def ana():
    return SAYFA


SAYFA = """<!doctype html>
<html lang="tr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Yapay Hasar Onayı</title>
<style>
 :root{--z:#f6f6f4;--k:#fff;--y:#1d1d1b;--s:#6b6b66;--c:#d9d9d4;--yes:#2f7d4f;--no:#b23b3b;--q:#8a7a2a}
 @media (prefers-color-scheme:dark){:root{--z:#161615;--k:#1f1f1d;--y:#ececea;--s:#a3a39d;--c:#3a3a37;--yes:#4fae78;--no:#e06a6a;--q:#c9b45a}}
 *{box-sizing:border-box} body{margin:0;background:var(--z);color:var(--y);font:15px/1.45 system-ui,sans-serif}
 main{max-width:780px;margin:0 auto;padding:16px} h1{font-size:18px;margin:0 0 4px} p{margin:0 0 12px;color:var(--s)}
 .bar{height:6px;background:var(--c);border-radius:3px;overflow:hidden;margin:8px 0 14px}.bar i{display:block;height:100%;background:var(--yes);width:0}
 .kart{background:var(--k);border:1px solid var(--c);border-radius:10px;padding:12px;text-align:center}
 .tur{font-size:20px;font-weight:700;margin-bottom:8px}
 .kart img{display:block;margin:0 auto 8px;max-width:100%;border-radius:6px}
 img.tum{max-height:200px;opacity:.95}
 .dugmeler{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
 button{flex:1;min-width:140px;padding:12px;border-radius:8px;border:1px solid var(--c);background:var(--k);color:var(--y);font:inherit;font-weight:600;cursor:pointer}
 button.e{border-color:var(--yes);color:var(--yes)} button.h{border-color:var(--no);color:var(--no)} button.q{border-color:var(--q);color:var(--q)}
 button.sec{outline:3px solid currentColor}
 .alt{display:flex;justify-content:space-between;margin-top:10px;color:var(--s);font-size:13px}.alt a{color:inherit;cursor:pointer;text-decoration:underline}
 .bitti{padding:40px 12px;font-size:17px}
</style></head><body><main>
<h1>Yapay yol hasarı onayı</h1>
<p>Bu görüntüler <b>yapay</b>; yalnız model eğitimi için. Üstte yazan tür gerçekçi görünüyor mu? Klavye: <b>1</b> iyi · <b>2</b> kötü · <b>3</b> tür yanlış · <b>4</b> gerçekçi ama belediye için hasar sayılmaz · <b>←</b> geri</p>
<div class="bar"><i id="ilerleme"></i></div><div class="kart" id="kart"></div>
<div class="alt"><span id="sayac"></span><span><a id="geri">← önceki</a> · <a id="bos">sıradaki boş →</a></span></div>
</main><script>
let L=[],O={},i=0;const kart=document.getElementById('kart');
async function yukle(){const r=await (await fetch('/api/liste')).json();L=r.liste;O=r.onay;i=L.findIndex(x=>!O[x.ad]);if(i<0)i=L.length;goster();}
function goster(){const n=L.filter(x=>O[x.ad]).length;document.getElementById('ilerleme').style.width=(100*n/L.length)+'%';
 document.getElementById('sayac').textContent=n+' / '+L.length+' örnek';
 if(i>=L.length){kart.innerHTML='<div class="bitti">'+(n===L.length?'Hepsi bitti, teşekkürler. Claude\\'a “bitti” yazabilirsiniz.':'Boş kalanlar var → “sıradaki boş”.')+'</div>';return;}
 const x=L[i],s=O[x.ad]||'';
 kart.innerHTML='<div class="tur">'+x.tur+'</div><img src="/goruntu/'+x.ad+'/yakin" alt="yakın"><img class="tum" src="/goruntu/'+x.ad+'/tum" alt="tüm kare">'+
  '<div class="dugmeler">'+[['iyi','e','1 · İyi'],['kotu','h','2 · Kötü'],['tur_yanlis','q','3 · Tür yanlış'],['onemsiz','','4 · Hasar sayılmaz']].map(([d,c,a])=>
  '<button class="'+c+(s===d?' sec':'')+'" data-d="'+d+'">'+a+'</button>').join('')+'</div><div class="alt"><span>Örnek '+(i+1)+' / '+L.length+'</span></div>';
 kart.querySelectorAll('button').forEach(b=>b.onclick=()=>isaretle(b.dataset.d));}
async function isaretle(d){const x=L[i];const r=await fetch('/api/karar',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ad:x.ad,karar:d})});
 if(!r.ok){alert('Kaydedilemedi, sunucu açık mı?');return;}O[x.ad]=d;i++;goster();}
document.getElementById('geri').onclick=()=>{if(i>0){i--;goster();}};
document.getElementById('bos').onclick=()=>{const j=L.findIndex(x=>!O[x.ad]);i=j<0?L.length:j;goster();};
document.addEventListener('keydown',e=>{if(i<L.length&&{'1':'iyi','2':'kotu','3':'tur_yanlis','4':'onemsiz'}[e.key])isaretle({'1':'iyi','2':'kotu','3':'tur_yanlis','4':'onemsiz'}[e.key]);if(e.key==='ArrowLeft'&&i>0){i--;goster();}});
yukle();
</script></body></html>"""


if __name__ == "__main__":
    import uvicorn
    print("Yapay hasar onayı -> http://127.0.0.1:8004")
    uvicorn.run(app, host="127.0.0.1", port=8004)
