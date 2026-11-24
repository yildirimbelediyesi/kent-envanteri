# -*- coding: utf-8 -*-
#
# Tabela okuma testi — HAKEM sayfası (kullanıcı)
# ----------------------------------------------
# tabela_okuma_test.py örneğindeki her tabela için fotoğrafları (ana kare + ek
# görüşler) ve yöntemlerin FARKLI okumalarını karışık sırada, yöntem adı
# GÖSTERİLMEDEN listeler; kullanıcı her okuma için doğru / kısmen / yanlış der.
# Her tıklama hemen yazılır; sayfa kapanıp açılınca kaldığı yerden sürer.
#
# Çıktı : _egitim/tabela_test/hakem.json  {tabela_id: {okuma: "dogru|kismen|yanlis"}}
# Çalıştırma: python tabela_hakem.py   -> http://127.0.0.1:8002

import json
import os
import random

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse

import tabela_okuma_test as t

app = FastAPI()
KARARLAR = {"dogru", "kismen", "yanlis"}


def _kayit():
    ornek = t._oku_json(t.ORNEK_YOL)
    liste = []
    for k in sorted(ornek):
        v = ornek[k]
        okumalar = sorted({m.strip() for m in t.adaylar(v).values() if (m or "").strip()})
        random.Random(k).shuffle(okumalar)
        kareler = [v["ana_kare"]] + [g["kare"] for g in v["gorusler"]]
        liste.append({"id": k, "okumalar": okumalar, "kare_sayisi": len(kareler)})
    random.Random(5).shuffle(liste)
    return ornek, [x for x in liste if x["okumalar"]]


@app.get("/api/liste")
def api_liste():
    _, liste = _kayit()
    return {"liste": liste, "hakem": t._oku_json(t.HAKEM_YOL)}


@app.get("/kare/{tabela_id}/{i}")
def kare(tabela_id: str, i: int):
    ornek = t._oku_json(t.ORNEK_YOL)
    v = ornek.get(tabela_id) if tabela_id.isdigit() else None
    if not v:
        raise HTTPException(404)
    kareler = [v["ana_kare"]] + [g["kare"] for g in v["gorusler"]]
    if not 0 <= i < len(kareler):
        raise HTTPException(404)
    return FileResponse(os.path.join(t._KOKIN, kareler[i]), media_type="image/jpeg")


@app.post("/api/karar")
def karar(veri: dict = Body(...)):
    k, okuma, d = str(veri.get("id", "")), veri.get("okuma"), veri.get("karar")
    _, liste = _kayit()
    gecerli = {x["id"]: x["okumalar"] for x in liste}
    if k not in gecerli or okuma not in gecerli[k] or d not in KARARLAR:
        raise HTTPException(400)
    hakem = t._oku_json(t.HAKEM_YOL)
    hakem.setdefault(k, {})[okuma] = d
    t._yaz(t.HAKEM_YOL, hakem)
    return {"tamam": True}


@app.get("/", response_class=HTMLResponse)
def arayuz():
    return SAYFA


SAYFA = """<!doctype html>
<html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tabela Hakem</title>
<style>
 :root{--z:#f6f6f4;--k:#fff;--y:#1d1d1b;--s:#6b6b66;--c:#d9d9d4;--yes:#2f7d4f;--no:#b23b3b;--q:#8a7a2a}
 @media (prefers-color-scheme:dark){:root{--z:#161615;--k:#1f1f1d;--y:#ececea;--s:#a3a39d;--c:#3a3a37;--yes:#4fae78;--no:#e06a6a;--q:#c9b45a}}
 *{box-sizing:border-box} body{margin:0;background:var(--z);color:var(--y);font:15px/1.45 system-ui,sans-serif}
 main{max-width:860px;margin:0 auto;padding:16px}
 h1{font-size:18px;margin:0 0 4px} p{margin:0 0 12px;color:var(--s)}
 .bar{height:6px;background:var(--c);border-radius:3px;overflow:hidden;margin:8px 0 14px}
 .bar i{display:block;height:100%;background:var(--yes);width:0}
 .kart{background:var(--k);border:1px solid var(--c);border-radius:10px;padding:12px}
 .fotolar{display:flex;gap:8px;flex-wrap:wrap;justify-content:center}
 .fotolar img{max-height:230px;max-width:100%;border-radius:6px;border:1px solid var(--c)}
 .okuma{border-top:1px solid var(--c);margin-top:12px;padding-top:10px}
 .metin{font-size:16px;font-weight:600;white-space:pre-wrap;word-break:break-word;margin-bottom:8px}
 .dugmeler{display:flex;gap:8px;flex-wrap:wrap}
 button{flex:1;min-width:110px;padding:10px;border-radius:8px;border:1px solid var(--c);background:var(--k);
   color:var(--y);font:inherit;font-weight:600;cursor:pointer}
 button.e{border-color:var(--yes);color:var(--yes)} button.h{border-color:var(--no);color:var(--no)}
 button.q{border-color:var(--q);color:var(--q)} button.sec{outline:3px solid currentColor}
 .alt{display:flex;justify-content:space-between;margin-top:12px;color:var(--s);font-size:13px;gap:8px;flex-wrap:wrap}
 .alt a{color:inherit;cursor:pointer;text-decoration:underline}
 .bitti{padding:40px 12px;font-size:17px;text-align:center}
</style></head><body><main>
<h1>Tabela okuma hakemi</h1>
<p>Fotoğraflardaki tabelaya bakın; her okuma için seçin. <b>Doğru</b>: yazı (küçük yazım farkları hariç) doğru. <b>Kısmen</b>: önemli kısmı doğru, eksik/yanlış harf var. <b>Yanlış</b>: tabelada bu yazmıyor. Okuyamıyorsanız kendi tahmininizi değil, gördüğünüzü esas alın.</p>
<div class="bar"><i id="ilerleme"></i></div>
<div class="kart" id="kart"></div>
<div class="alt"><span id="sayac"></span><span><a id="geri">← önceki</a> · <a id="ileri">sonraki →</a> · <a id="bos">sıradaki eksik →</a></span></div>
</main><script>
let L=[],H={},i=0;
const kart=document.getElementById('kart'), kac=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const tamam=x=>x.okumalar.every(o=>(H[x.id]||{})[o]);
async function yukle(){const r=await (await fetch('/api/liste')).json();L=r.liste;H=r.hakem;i=L.findIndex(x=>!tamam(x));if(i<0)i=L.length;goster();}
function goster(){const n=L.filter(tamam).length;
 document.getElementById('ilerleme').style.width=(100*n/L.length)+'%';
 document.getElementById('sayac').textContent=n+' / '+L.length+' tabela tamam';
 if(i>=L.length){kart.innerHTML='<div class="bitti">'+(n===L.length?'Hepsi bitti, teşekkürler.':'Eksik kalanlar var → “sıradaki eksik”.')+'</div>';return;}
 const x=L[i];let h='<div class="fotolar">';for(let j=0;j<x.kare_sayisi;j++)h+='<img src="/kare/'+x.id+'/'+j+'" alt="fotoğraf '+(j+1)+'">';h+='</div>';
 x.okumalar.forEach((o,j)=>{const s=(H[x.id]||{})[o]||'';
  h+='<div class="okuma"><div class="metin">'+kac(o)+'</div><div class="dugmeler">'+
   [['dogru','e','Doğru'],['kismen','q','Kısmen'],['yanlis','h','Yanlış']].map(([d,c,a])=>
    '<button class="'+c+(s===d?' sec':'')+'" data-j="'+j+'" data-d="'+d+'">'+a+'</button>').join('')+'</div></div>';});
 h+='<div class="alt"><span>Tabela '+(i+1)+' / '+L.length+'</span></div>';kart.innerHTML=h;
 kart.querySelectorAll('button').forEach(b=>b.onclick=()=>isaretle(x,x.okumalar[+b.dataset.j],b.dataset.d));}
async function isaretle(x,o,d){const r=await fetch('/api/karar',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:x.id,okuma:o,karar:d})});
 if(!r.ok){alert('Kaydedilemedi, sunucu açık mı?');return;}
 (H[x.id]=H[x.id]||{})[o]=d;if(tamam(x))i++;goster();}
document.getElementById('geri').onclick=()=>{if(i>0){i--;goster();}};
document.getElementById('ileri').onclick=()=>{if(i<L.length){i++;goster();}};
document.getElementById('bos').onclick=()=>{const j=L.findIndex(x=>!tamam(x));i=j<0?L.length:j;goster();};
yukle();
</script></body></html>"""


if __name__ == "__main__":
    import uvicorn
    print("Tabela hakem -> http://127.0.0.1:8002")
    uvicorn.run(app, host="127.0.0.1", port=8002)
