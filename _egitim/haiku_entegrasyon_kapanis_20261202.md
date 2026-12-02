# Haiku entegrasyonu — kapanış (2026-12-02)

## Yapılan
`HAIKU_ACIK=1 python envanter_cikti.py --dosya --kapi-gec="…"` ile türev çıktılar yeniden üretildi (PostGIS açılmadı; `--dosya` yolu). Kaynak: `dukkan_tur_haiku.json` (81/81 dükkân, 16 sıkı kabul).

- **Çıktıda "haiku tahmini (düşük güven, harici API)" etiketli dükkân: 13** (16 kabulün 3'ünde kayıtta zaten başka kaynaktan tür vardı; Haiku mevcut türü ezmez). Tür kayması: ayakkabı_çanta 16→19, telefon_elektronik 76→79, giyim 77→79, diğer_dükkân 33→34, emlak 15→16, hırdavat_yapı 88→89, mobilya_ev 112→113, oto_servis 90→91, Belirsiz 143→130.
- Dükkân 1361 · kova 495 (değişmedi). Çıktı kapısı AÇIK.
- gpkg/Excel'de `guven` sütunu dükkân kaydının doğrulanma güvenidir ("fotoğraftan doğrulandı"), tür güveni değil; türün düşük güvenli Haiku tahmini olduğu `tur_kaynak` metninde yazılıdır.

## Doğruluk (ayrı rapor: `haiku_dogruluk_olcum_20261202.md`)
Altın setle eşleşen kabul yalnız **3** (3/3 doğru, Wilson %95 GA 0,44–1,00). 13 kabul insan etiketsiz. Bu, doğruluğun **kanıtı değildir**; kullanıcı kuralı (küçük n → "koşullu kabul edilebilir") gereği entegrasyona geçildi.

## Kapı
Sayı koruma kapısı "tür belirsiz 143→130 (düşüş 13, açıklanan 0, eşik 5)" ile kapandı; beklenen ve bilinçli değişiklik olduğu için kapının kendi mekanizmasıyla `--kapi-gec="neden"` kullanıldı (neden `kapi_rapor.json` ve `calisma_gecmisi.json`'a yazıldı). Regresyon seti ve öz denetim kapısı geçilmedi, hepsi geçti.

## "Sıfır Claude" politikası — RESMEN BOZULDU
Haiku bir Claude modelidir. HAIKU_ACIK=1 ile üretilen çıktıda 13 dükkânın türü harici bir Claude API'sinden (LiteLLM üzerinden `haiku-5-5`) gelir; çıktı artık "sıfır Claude" değildir. Çıktılarda bu kayıtlar etiketle ayırt edilebilir.

## Kapanış kontrolleri
- `tests\hepsi.py`: **16/16** GEÇTİ.
- Canlı SHA256 (929 dosya) önce/sonra: değişenler yalnız türev çıktılar — `nesneler_zengin.geojson`, `yildirim_v2_envanter.xlsx`, `yildirim_v2_envanter.gpkg` — ve kapı kayıtları `kapi_rapor.json`, `calisma_gecmisi.json`. **`claude_tur.json`, karar_deposu, kova_karar ve diğer kaynak dosyalar değişmedi.**
- PostGIS/web açılmadı; PostGIS'teki envanter tablosu bu turda GÜNCELLENMEDİ (varsayılan yolda `--dosya` kullanılmadı; PostGIS'i de güncellemek ayrı karar).
- Harcama: toplam 204 istek, 596.737 jeton (800K tavanı), ≈$0,073 (fiyat doğrulanmadı). Bu turda yeni Haiku isteği yok.

## Kullanıcı kararı bekleyenler
(a) PostGIS'in de güncellenmesi (şu an PostGIS ile Excel/GPKG arasında 13 dükkânlık fark olabilir). (b) 13 etiketsiz kabulün insan doğrulaması (≥30 örnekle gerçek precision). (c) Geri alma gerekirse HAIKU_ACIK'sız yeniden üretim. (d) Fiyat doğrulama. (e) Claude'suz kova ayrı iş.
