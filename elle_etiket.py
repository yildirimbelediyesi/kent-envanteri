# -*- coding: utf-8 -*-
#
# Elle etiketleme — model karşılaştırması için HAKEM etiketi
# ----------------------------------------------------------
# kova_egitim.py'nin ayırdığı val karelerini (_egitim/kova_cls/val) KARIŞIK
# sırada ve model / Yıldırım AI kararı GÖSTERİLMEDEN gösterir; kullanıcı
# karenin ORTASINDAKİ nesne için "kova / kova değil / emin değilim" der.
# Her tıklama hemen dosyaya yazılır; sayfa kapanıp açılınca kaldığı yerden sürer.
#
# Çıktı : _egitim/elle_etiket.json  {kova_id: "cop_kovasi|cop_degil|emin_degil"}
#
# --kural-a: KURAL A ile yeniden bakış (kullanıcı, 2026-11-02: "bu noktada kova var
#   mı?" — ortaya bitişik kova da sayılır). İlk turda "kova" denenler aynen alınır;
#   yalnız "kova değil / emin değilim" denenler yeniden gösterilir, yanlarında
#   kova_coklu.py'nin ek görüşleriyle. Çıktı: _egitim/elle_etiket_a.json
#   (karşılaştırma betikleri varsa bunu hakem olarak kullanır).
#
# Çalıştırma:   python elle_etiket.py [--kural-a]   -> http://127.0.0.1:8001

import json
import os
import random
import sys

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse

_KOKIN = os.path.dirname(os.path.abspath(__file__))
VAL_KLASOR = os.path.join(_KOKIN, "_egitim", "kova_cls", "val")
ILK_ETIKET_YOL = os.path.join(_KOKIN, "_egitim", "elle_etiket.json")
KURAL_A = "--kural-a" in sys.argv
ETIKET_YOL = os.path.join(_KOKIN, "_egitim", "elle_etiket_a.json") if KURAL_A else ILK_ETIKET_YOL
COKLU_YOL = os.path.join(_KOKIN, "_mly_onbellek", "kova_coklu.json")
ETIKETLER = {"cop_kovasi", "cop_degil", "emin_degil"}

app = FastAPI()


def _ek_gorusler(kova_id):
    if not KURAL_A or not os.path.exists(COKLU_YOL):
        return []
    with open(COKLU_YOL, encoding="utf-8") as f:
        return [os.path.join(_KOKIN, g["kare"]) for g in json.load(f).get(kova_id, {}).get("gorusler", [])]


def _yeniden_bakilacak():
    with open(ILK_ETIKET_YOL, encoding="utf-8") as f:
        return {k for k, v in json.load(f).items() if v != "cop_kovasi"}


def _kareler():
    """kova_id -> dosya yolu (sınıf klasörü gizli kalır)."""
    return {ad[:-4]: os.path.join(VAL_KLASOR, sinif, ad)
            for sinif in os.listdir(VAL_KLASOR)
            for ad in os.listdir(os.path.join(VAL_KLASOR, sinif))}


def _oku():
    if os.path.exists(ETIKET_YOL):
        with open(ETIKET_YOL, encoding="utf-8") as f:
            return json.load(f)
    if KURAL_A:                             # ilk turun "kova" etiketleri aynen geçerli
        with open(ILK_ETIKET_YOL, encoding="utf-8") as f:
            return {k: v for k, v in json.load(f).items() if v == "cop_kovasi"}
    return {}


@app.get("/api/liste")
def liste():
    sira = sorted(_yeniden_bakilacak() if KURAL_A else _kareler())
    random.Random(7).shuffle(sira)          # sınıflar karışık, her açılışta aynı sıra
    et = _oku()
    return {"sira": sira, "etiketler": {k: et[k] for k in sira if k in et},
            "ek": {k: len(_ek_gorusler(k)) for k in sira}, "kural_a": KURAL_A}


@app.get("/ek/{kova_id}/{i}")
def ek_kare(kova_id: str, i: int):
    gorusler = _ek_gorusler(kova_id) if kova_id.isdigit() else []
    if not 0 <= i < len(gorusler) or not os.path.isfile(gorusler[i]):
        raise HTTPException(404)
    return FileResponse(gorusler[i], media_type="image/jpeg")


@app.get("/kare/{kova_id}")
def kare(kova_id: str):
    yol = _kareler().get(kova_id) if kova_id.isdigit() else None
    if not yol:
        raise HTTPException(404)
    return FileResponse(yol, media_type="image/jpeg")


@app.post("/api/etiket")
def etiket(veri: dict = Body(...)):
    kova_id, deger = str(veri.get("kova_id", "")), veri.get("etiket")
    if kova_id not in _kareler() or deger not in ETIKETLER:
        raise HTTPException(400)
    if KURAL_A and kova_id not in _yeniden_bakilacak():
        raise HTTPException(400)
    etiketler = _oku()
    etiketler[kova_id] = deger
    gecici = ETIKET_YOL + ".tmp"
    with open(gecici, "w", encoding="utf-8") as f:
        json.dump(etiketler, f, ensure_ascii=False, indent=1)
    os.replace(gecici, ETIKET_YOL)
    return {"tamam": len(etiketler)}


@app.get("/", response_class=HTMLResponse)
def arayuz():
    return SAYFA


SAYFA = """<!doctype html>
<html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Kova Etiketleme</title>
<style>
 :root{--z:#f6f6f4;--k:#fff;--y:#1d1d1b;--s:#6b6b66;--c:#d9d9d4;--yes:#2f7d4f;--no:#b23b3b;--q:#8a7a2a}
 @media (prefers-color-scheme:dark){:root{--z:#161615;--k:#1f1f1d;--y:#ececea;--s:#a3a39d;--c:#3a3a37;--yes:#4fae78;--no:#e06a6a;--q:#c9b45a}}
 *{box-sizing:border-box} body{margin:0;background:var(--z);color:var(--y);font:15px/1.45 system-ui,sans-serif}
 main{max-width:760px;margin:0 auto;padding:16px}
 h1{font-size:18px;margin:0 0 4px} p{margin:0 0 12px;color:var(--s)}
 .bar{height:6px;background:var(--c);border-radius:3px;overflow:hidden;margin:8px 0 14px}
 .bar i{display:block;height:100%;background:var(--yes);width:0}
 .kart{background:var(--k);border:1px solid var(--c);border-radius:10px;padding:12px;text-align:center}
 .resim{position:relative;display:inline-block;max-width:100%}
 .resim img{display:block;max-width:100%;max-height:60vh;border-radius:6px}
 .resim::after{content:"";position:absolute;left:50%;top:50%;width:22px;height:22px;margin:-11px 0 0 -11px;
   border:2px solid #fff;border-radius:50%;box-shadow:0 0 0 2px rgba(0,0,0,.6);pointer-events:none}
 .ekler{display:flex;gap:8px;justify-content:center;margin-top:8px;flex-wrap:wrap}
 .ekler img{height:150px;max-width:48%;object-fit:contain;border-radius:6px;border:1px solid var(--c)}
 .dugmeler{display:flex;gap:8px;margin-top:12px;flex-wrap:wrap}
 button{flex:1;min-width:140px;padding:12px;border-radius:8px;border:1px solid var(--c);background:var(--k);
   color:var(--y);font:inherit;font-weight:600;cursor:pointer}
 button.e{border-color:var(--yes);color:var(--yes)} button.h{border-color:var(--no);color:var(--no)}
 button.q{border-color:var(--q);color:var(--q)} button.sec{outline:3px solid currentColor}
 .alt{display:flex;justify-content:space-between;margin-top:10px;color:var(--s);font-size:13px}
 .alt a{color:inherit;cursor:pointer;text-decoration:underline}
 .bitti{padding:40px 12px;font-size:17px}
</style></head><body><main>
<h1>Kova etiketleme</h1>
<p id="kural">Karenin <b>ortasındaki</b> nesneye bakın (beyaz halka). Klavye: <b>1</b> kova · <b>2</b> kova değil · <b>3</b> emin değilim · <b>←</b> geri</p>
<div class="bar"><i id="ilerleme"></i></div>
<div class="kart" id="kart"></div>
<div class="alt"><span id="sayac"></span><span><a id="geri">← önceki</a> · <a id="atla">sıradaki boş →</a></span></div>
</main><script>
let sira=[],et={},i=0,ek={};
const kart=document.getElementById('kart');
async function yukle(){const r=await (await fetch('/api/liste')).json();sira=r.sira;et=r.etiketler;ek=r.ek||{};
 if(r.kural_a)document.getElementById('kural').innerHTML='<b>Kural A:</b> bu noktada çöp kovası var mı? Halkanın üstündeki nesne kova olmasa bile <b>hemen yanında</b> kova varsa “kova” deyin. Alttaki küçük kareler aynı yerin başka fotoğrafları. Klavye: <b>1</b> kova · <b>2</b> kova değil · <b>3</b> emin değilim · <b>←</b> geri';
 i=sira.findIndex(k=>!et[k]);if(i<0)i=sira.length;goster();}
function goster(){const n=Object.keys(et).length;
 document.getElementById('ilerleme').style.width=(100*n/sira.length)+'%';
 document.getElementById('sayac').textContent=n+' / '+sira.length+' etiketlendi';
 if(i>=sira.length){kart.innerHTML='<div class="bitti">'+(n===sira.length?'Hepsi bitti, teşekkürler. Bu sekmeyi kapatabilirsiniz.':'Sona geldiniz; boş kalan kareler var → "sıradaki boş".')+'</div>';return;}
 const k=sira[i],s=et[k]||'';
 let ekler='';for(let j=0;j<(ek[k]||0);j++)ekler+='<img src="/ek/'+k+'/'+j+'" alt="başka açı '+(j+1)+'">';
 kart.innerHTML='<div class="resim"><img src="/kare/'+k+'" alt="kare '+(i+1)+'"></div>'+
  (ekler?'<div class="ekler">'+ekler+'</div>':'')+
  '<div class="dugmeler"><button class="e'+(s==='cop_kovasi'?' sec':'')+'" data-e="cop_kovasi">1 · Çöp kovası</button>'+
  '<button class="h'+(s==='cop_degil'?' sec':'')+'" data-e="cop_degil">2 · Kova değil</button>'+
  '<button class="q'+(s==='emin_degil'?' sec':'')+'" data-e="emin_degil">3 · Emin değilim</button></div>'+
  '<div class="alt"><span>Kare '+(i+1)+' / '+sira.length+'</span></div>';
 kart.querySelectorAll('button').forEach(b=>b.onclick=()=>isaretle(b.dataset.e));}
async function isaretle(e){const k=sira[i];
 const r=await fetch('/api/etiket',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kova_id:k,etiket:e})});
 if(!r.ok){alert('Kaydedilemedi, sunucu açık mı?');return;}
 et[k]=e;i++;goster();}
document.getElementById('geri').onclick=()=>{if(i>0){i--;goster();}};
document.getElementById('atla').onclick=()=>{const j=sira.findIndex(k=>!et[k]);i=j<0?sira.length:j;goster();};
document.addEventListener('keydown',ev=>{if(i<sira.length&&{'1':1,'2':1,'3':1}[ev.key])
 isaretle({'1':'cop_kovasi','2':'cop_degil','3':'emin_degil'}[ev.key]);
 if(ev.key==='ArrowLeft'&&i>0){i--;goster();}});
yukle();
</script></body></html>"""


if __name__ == "__main__":
    import uvicorn
    print("Kova etiketleme -> http://127.0.0.1:8001")
    uvicorn.run(app, host="127.0.0.1", port=8001)
