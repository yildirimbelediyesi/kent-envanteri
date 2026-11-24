# Yıldırım Kent Envanteri

Bursa Yıldırım'daki **çöp kovası, dükkân tabelası ve yol hasarını** sokak fotoğraflarından (Mapillary; ileride GoPro 360°) otomatik çıkaran ve haritada gösteren envanter sistemi. Çıktılar: Excel, GeoPackage, PostGIS ve web haritası.

![Web haritası](docs/harita.png)

## Kullanılan teknolojiler
- **Görüntü:** SAM 3 (nesne bulma), Qwen3-VL via Ollama (tabela okuma / cephe sorusu)
- **Kural motoru:** Python + JSON (`isletme_hat.py`, `banka_markalari.json`, `akaryakit_markalari.json`)
- **Veri:** PostgreSQL/PostGIS, GeoPackage, Excel
- **Web:** FastAPI + Leaflet

## Mimari
```
Mapillary / GoPro 360°
   → düz görüntülere ayırma → SAM 3 (tespit) → üçgenleme (konum)
   → Qwen3-VL (tabela okuma)
   → kural kararı  (+ kural yoksa "görüntü tahmini (düşük güven)")
   → PostGIS (tek kaynak) → web haritası / Excel / GPKG
```
Her dükkânın türü `tur_kaynak` ile etiketlenir: *kural kararı*, *görüntü tahmini (düşük güven)* ya da *belirsiz*. Riskli türler (akaryakıt, banka, ATM) yalnız kuralla atanır.

## Çalıştırma
```
pip install fastapi uvicorn
python web_app.py        # http://127.0.0.1:8000  ("Canlı çekim" kutusunu işaretleyin)
```
PostGIS yoksa harita `nesneler_zengin.geojson` dosyasından açılır.
