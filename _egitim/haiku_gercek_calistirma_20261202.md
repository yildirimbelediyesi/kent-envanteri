# Haiku gerçek çalıştırma — yalnız dükkân (2026-12-02)

Komut: `python haiku_sinyal.py dukkan --haiku --gercek --haiku-onay`. Kova ÇALIŞTIRILMADI. Anahtar yazdırılmadı. Sağlayıcı: kullanıcının LiteLLM sunucusu (`.env` → `HAIKU_BASE_URL`, `HAIKU_MODEL=haiku-5-5`; anahtarın erişebildiği tek model).

## Özet
| Ölçü | Değer |
|---|---|
| Hedef küme | 81 / 1547 dükkân (%5,2); 162 istek planlıydı |
| Gerçek istek | **170** (sayaç; hepsi dükkân) |
| Gerçek jeton | **496.455** (girdi 468.299 + çıktı 28.156) — 500K sınırının %99,3'ü |
| Maliyet (varsayılan fiyatla, DOĞRULA) | **≈ $0,061** (girdi $0,10 + çıktı $0,50 / MTok varsayımı; sağlayıcı faturası ölçülmedi) |
| Tahmin | 308.610 jeton ≈ $0,056 (162 istek, 1.905 jeton/istek) |
| Sapma | gerçek **≈2.920 jeton/istek**, tahminden **≈%53 yüksek** (resim + istem girdisi hafife alınmış). Maliyet sapması (+%9) küçük; ama fiyat varsayımı hâlâ doğrulanmadı |
| İş bitti mi | **HAYIR: 500K tavanında DURDU** (çıkış kodu 3, "KULLANICIYA HABER VER"). 81 kayıttan **64'ü tamamlandı, 17'si bekliyor** |
| Kalan jeton | 3.545 (kullanılamaz: istek payı 4.512) |

## Sonuçlar (64 tamamlanan dükkân)
- **Kabul (sıkı kural: iki istemde güven ≥0,6, aynı tür, 30B uyumlu): 14** → "haiku tahmini" alabilecek. Dağılım: ayakkabı_çanta 3, giyim 2, yeme_içme 2, telefon_elektronik, diğer_dükkân, emlak, oto_servis, mobilya_ev, fırın_pastane, hırdavat_yapı (1'er).
- **Belirsiz kalan: 50** (tür dolu değil; Haiku "bilinmiyor" dedi ya da güven <0,6 / iki istem uyuşmadı). Ortalama güven 0,16: Haiku bu zor kümede çoğunlukla emin değil.
- **Nihai kayıtlarda hata / ret / kesildi: 0** (64'ünün tamamı `durum=tamam`). Doğruluk ÖLÇÜLMEDİ; kabul sayısı doğruluk değildir.
- **Bekleyen: 17 dükkân** (yeniden çalıştırmada sorulur, ama bütçe yetmez, aşağıya bak).

## Yol boyunca yaşananlar (maliyet nedeni)
1. 404 → `HAIKU_BASE_URL` yolu; 403 → model takma adı (`haiku-5-5`); ikisi de istek işlenmeden döndü, jeton harcamadı.
2. **"bozuk yanıt" (≈42 boşa istek):** LiteLLM `output_config.format` (yapılandırılmış çıktı) uygulamıyor; model JSON'u bazen ```` ```json ```` çiti içinde, bazen çevre metinle döndürdü. Ayrıştırma çit soyma + ilk `{`…son `}` alma ile düzeltildi; hata kaydına 100 karakterlik ham örnek eklendi (maskelenir). Bu boşa giden ≈116K girdi jetonu bütçeyi tükenttiren ana neden: **tavan, hatalar olmasaydı 81 kaydın tamamına yetmeyecekti de** (162 × ≈2.920 ≈ 473K + çıktı payı ≈ sınırda).
3. 5 ardışık hata kuralı iki kez devreye girdi (düzgün çalıştı); 500K kuralı çalıştı (sessiz aşım yok).
4. Teşhis için 2 tek-kayıt isteği daha atıldı (sayaçta dahil).

## 500K sayacı
Kullanılan 496.455, kalan 3.545 (fiilen 0). `haiku_sayac.json`: istek 170, uyarı=true, durdu=true.

## "Sıfır Claude" durumu
**HAYIR.** Haiku bir Claude modelidir ve sinyal dosyası (`dukkan_tur_haiku.json`) oluştu; **çıktıya KATILMADI** (`HAIKU_ACIK` açılmadı, `claude_tur.json`/karar_deposu değişmedi, canlı çıktı yeniden üretilmedi). Canlı `_canli` SHA256: 927 dosya aynı; yalnız 2 yeni Haiku dosyası eklendi (`dukkan_tur_haiku.json`, `haiku_sayac.json`). `tests\hepsi.py` 16/16, haiku_sinyal 66/66.

## Kullanıcı kararı bekleyenler
(a) **Çıktıya katma** (`HAIKU_ACIK=1`): 14 kabul, hepsi düşük güven bandında, doğruluğu ölçülmedi. Önerim: önce (d).
(b) **Kalan 17 dükkân:** tavan 500K doldu. Tamamlamak ≈34 istek ≈100K jeton ister; ek bütçe kararı sizindir (sayaç tavanı değiştirilmedi).
(c) **Fiyat sapması:** jeton/istek tahmini ≈%53 düşük çıktı; gerçek fiyat LiteLLM/sağlayıcı faturasından doğrulanmalı (fiyat varsayımı kontrol edilmedi). Gelecek tahminlerde 1.905 yerine ≈2.920 jeton/istek kullanılmalı.
(d) **Doğruluk ölçümü** (altın set, `haiku_olcum.py`): yapılmadı; n küçük (altın set eşlemesi eksik), Wilson GA ile raporlanmalı.
(e) Claude'suz kova: kapsam dışı kaldı (≈615K jeton, 500K'yı aşar; ayrı onay).

## Bilinen sınırlar
Yapılandırılmış çıktı proxy'de uygulanmıyor (ayrıştırma metin tabanlı; şema doğrulaması bizde). `anthropic` paketi Windows uzun yol sorunu nedeniyle `C:\hl` altında (çalıştırma için `PYTHONPATH=C:\hl`). 14 kabulün doğruluğu bilinmiyor; 64 kayıtlık örnek küçük. Maliyet varsayılan fiyatlarla, sağlayıcı faturası ölçülmedi.

---
## EK — tamamlama turu (tavan 800K, kalan 17 dükkân)
Kullanıcı kararı: `HAIKU_TOKEN_TAVAN` 500.000 → **800.000** (uyarı 720.000). Eski `durdu` bayrağı yeni tavanda otomatik sıfırlanır (kod düzeltildi). Önce yanıt ayrıştırma çevrimdışı 8 yanıt biçimiyle (düz, çitli, çitsiz, öncesi/sonrası metinli, boşluklu) sınandı: hepsi doğru okundu; kesik/boş/JSON'suz yanıt hata olarak ayrıldı. Sonra yalnız bekleyen 17 dükkân (34 istek) soruldu.

| Ölçü | Değer |
|---|---|
| Bu tur | 34 istek, **0 hata**, 100.282 jeton (≈2.950/istek) |
| Toplam (tüm turlar) | 204 istek, **596.737 jeton** (girdi 563.285 + çıktı 33.452), tavan 800.000; kalan ≈203K |
| Maliyet (varsayılan fiyat, DOĞRULA) | ≈ **$0,073** (tahmin 162 istek için ≈$0,056) |
| Sonuç | **81/81 dükkân tamam**; kabul **16**, belirsiz **65**; ret/kesildi/hata 0 |
| Kabul dağılımı | telefon_elektronik 3, ayakkabı_çanta 3, giyim 2, yeme_içme 2, diğer_dükkân 1, emlak 1, oto_servis 1, mobilya_ev 1, fırın_pastane 1, hırdavat_yapı 1 |

Sapma: 81 dükkân (162 istek) hatasız ≈ 478K jeton tutardı (tahmin 308K'nın ≈%55 üstü); ayrıştırma hataları ve 2 teşhis isteği ≈ 119K boşa jeton ekledi (toplam 596.737). Kabul edilenlerin doğruluğu hâlâ ÖLÇÜLMEDİ; ortalama güven düşük.

Kanıt: testler `tests\hepsi.py` 16/16, haiku_sinyal 66/66 (500K sabitleri tavan sabitine bağlandı); `_canli` SHA256 927 dosya aynı, yalnız 2 yeni Haiku dosyası; **sıfır Claude: HAYIR** (sinyal var, çıktıya katılmadı, `HAIKU_ACIK` açılmadı).
