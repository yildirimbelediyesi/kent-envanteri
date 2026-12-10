# Yıldırım Kent Envanteri

Bursa Yıldırım'daki **çöp kovası ve dükkân tabelasını** sokak fotoğraflarından (Mapillary; ileride ek veri kaynağı 360°) otomatik çıkaran ve haritada gösteren envanter sistemi. Çıktılar: Excel, GeoPackage, PostGIS ve web haritası.

![Web haritası](harita.png)

## Kullanılan teknolojiler
- **Görüntü:** SAM 3 (nesne bulma), Qwen3-VL via Ollama (tabela okuma / cephe sorusu)
- **Kural motoru:** Python + JSON (`isletme_hat.py`, `banka_markalari.json`, `akaryakit_markalari.json`)
- **Veri:** PostgreSQL/PostGIS, GeoPackage, Excel
- **Web:** FastAPI + Leaflet

## Mimari
```
Mapillary / ek veri kaynağı 360°
   → düz görüntülere ayırma → SAM 3 (tespit) → üçgenleme (konum)
   → Qwen3-VL (tabela okuma)
   → kural kararı  (+ kural yoksa "görüntü tahmini (düşük güven)")
   → PostGIS (tek kaynak) → web haritası / Excel / GPKG
```
Her dükkânın türü `tur_kaynak` ile etiketlenir: *kural kararı*, *görüntü tahmini (düşük güven)* ya da *belirsiz*. Riskli türleri (akaryakıt, banka/finans, tasarruf finansman, ATM) kural ya da Claude göz kararı (`claude_tur.json`) atayabilir. Göz kararı kural kanıtıyla desteklenmiyorsa kayıt silinmez; `envanter_kontrol` D11 onu `dukkan_supheli.json` → `tur_supheli` kuyruğuna koyar.

## Güvenli bakım (insan / yeni model olmadan)

Bütün komutlar `cyclomedia/` klasöründe, `PYTHONIOENCODING=utf-8` ile ve sistem python'uyla çalışır. İlçe verisi `_canli/<ilçe>/` klasöründedir.

### Hat nasıl çalışır
```
python envanter.py                 # sınır → SAM 3 → dükkân okuma → tekil → teyit+tür → kova → denetim → çıktı
python envanter.py --adim=denetim  # yalnız denetim + çıktı (PostGIS'i kendisi açar ve kapatır)
```
`envanter_cikti.py` bir şey yazmadan önce **çıktı kapısından** (`cikti_kapisi.py`) geçer. Kapı kapalıysa
çıkış kodu 2 olur ve önceki PostGIS, Excel ve GPKG dokunulmadan kalır. `postgis_aktar.py` da aynı kapıyı kullanır.

### Hata sınıfları (bir kez düzeltilen geri gelmesin)
| sınıf | ne olur | koruma |
|---|---|---|
| `marka_logo` | Castrol, Shell, Continental gibi tabeladaki marka logosu bayinin yerine dükkân olur | `ad_duzeltme_testi.json` testleri 1, 12–14 |
| `ortak_kirpinti` | aynı kırpıntıdaki iki dükkândan birinin kararı ötekini ezer (#104/#132) | `karar_deposu.Toplu.kayitlardan` + testler 16–17 |
| `yan_dukkan_kaybi` | yan yana dükkânlardan birinin okuması "yanındakinin yanlış okuması / çöp kovası yazısı" sanılıp ya da toplu `goz_kontrol` ile silinir, gerçek dükkân düşer; kalan ad kesik kalır (BENAKS yanı: YUSUFOĞULLARI, YENER, SİMİTÇİ, 'AYLA DÖNER') | `yan_dukkan.py` → `envanter_kontrol` D14 (kayıp adayı) / D15 (kesik komşu ad), kuyruk `dukkan_supheli.json` `kayip_aday` / `kesik_komsu`; kapı son yayımlanan çalıştırmada olmayan YENİ adayda kapanır; `kapi_test` sentetik vaka + testler 41–43 |
| `tasarruf_banka` | tasarruf finansman şirketi banka sayılır (ya da tersi) | testler 15, 18–19 |
| `sigorta_banka_degil` | sigorta acentesi banka_finans sayılır | `isletme_hat.BANKA_DEGIL` + test 20 |
| mükerrer/birleştirme | aynı dükkân iki kez sayılır | `__birlestir__` + `envanter_kontrol` D2 |
| sessiz kayıp | bir değişiklik çok sayıda kaydı düşürür | çıktı kapısının sayı koruması |
| `konum_kaymasi` | yanlış bağlanmış uzak kırpıntı dükkânı başka mahalleye taşır (ZEYNEP KUYUMCULUK) | `envanter_kontrol` D12 + test 22 (`konum`) |
| `kopuk_tur` | `claude_karar` ad düzeltmesi `claude_tur` eşleşmesini koparır, kayıt `belirsiz` olur ya da yan kırpıntının dükkân-dışı türüyle silinir | `envanter_kontrol` D13 + testler 1, 24 |
| `mahalle_adi_gercek_dukkan` | "ERİKLİ", "ANADOLU" gibi adlı gerçek dükkân mahalle adı sanılıp elenir | testler 28–29 (`ad` kararı gerekir, `dogru` yetmez) |

Test `beklenen` öğesine `"konum": [lat, lon], "konum_tol_m": 12` eklenirse kaydın yeri de sınanır.

**Ad düzeltme kuralı:** `claude_karar` içinde bir okumanın adını değiştirdiğinizde (`{"ad": ...}`), aynı anahtarın
`claude_tur.json` kaydı varsa ona da aynı `ad` alanını yazın (`--dosya=claude_tur.json`). Yoksa tür eşleşmesi kopar
(D13 uyarır). `dogru` kararı `mahalle_adi`/`kisa`/`urun_marka` yumuşak kurallarını aşmaz; aşmak için `ad` kararı yazın.
Birleştirme bir kaydın ilk kanıt kırpıntısını değiştirebilir: o kırpıntının `claude_tur` türü dükkân-dışıysa
(reklam_panosu vb.) kayıt düşer. Birleştirmeden sonra `ad_duzeltme_test.py` ile sınayın.

Yeni bir hata sınıfı bulunduğunda düzeltmeden önce `_canli/<ilçe>/ad_duzeltme_testi.json` dosyasına bir test
ekleyin (`sinif`, `kirp`, `beklenen`/`yasak`). Testin düzeltmeden önce KALDIĞINI, düzeltmeden sonra GEÇTİĞİNİ görün:
```
python ad_duzeltme_test.py         # her test GEÇTİ olmalı; biri kalırsa çıkış 1 olur
```

### Bir karar nasıl yazılır
`claude_karar.json` ya da `claude_tur.json` dosyasını **elle düzenlemeyin**. Kararlar yalnız şu iki yoldan yazılır:
```
python kontrol_sayfa.py uygula dukkan karar.json       # gözle kontrol sayfası kararları
python karar_deposu.py yaz girdi.json --kaynak=ADIM [--dosya=claude_tur.json] [--kuru]
#   girdi.json: {"kirp/X.jpg|okunan ad": {"sil": true, "neden": "..."}, "__birlestir__": [["kirp/a.jpg","kirp/b.jpg"]]}
```
Yazıcı şunları yapar:
- biçimi denetler (her kayıtta tek karar ve bir neden),
- yazmadan önce yedek alır (`_karar_yedek/`; `YEDEK_KOK` ortam/.env değişkeni tanımlıysa `<YEDEK_KOK>/karar/...`
  altına — ikinci disk için; yedek projeyle aynı diskteyse uyarı basılır. Web yedeği de `<YEDEK_KOK>/web/`.
  Durum: `python yedek_kok.py`),
  - **Operasyon notu (2026-12-01, K4 ertelendi):** yedekler şu an C: üzerinde; makinede ikinci disk yok. İkinci disk
    takılınca `YEDEK_KOK=<yol>` ile taşınır. Eski yedekleri yeni diske kopyalama/taşıma kullanıcı adımıdır; kod
    hiçbir yedeği kendiliğinden taşımaz. `YEDEK_KOK` tanımlanınca YENİ yedekler oraya yazılır ve oradan okunur.
- her değişikliği eski değeriyle birlikte `karar_gunluk.jsonl` dosyasına kaydeder.

Eski bir kararla çelişen yeni bir karar **yazılmaz**, `korundu` olarak raporlanır. Bilerek değiştirmek için
`--ustune-yaz` ekleyin. Aynı yazımda aynı anahtara iki farklı karar gelirse hiçbir şey yazılmaz.
```
python karar_deposu.py denetle     # biçim hatası ya da yazıcı dışı değişiklik (D10)
python karar_deposu.py gunluk 20   # son 20 değişiklik
python karar_deposu.py geri _canli/<ilçe>/_karar_yedek/claude_karar.<zaman>.json   # yedeğe dön
python karar_deposu.py onayla [--dosya=claude_tur.json]   # elle yapılmış, incelenmiş değişikliği kabul et
python karar_deposu.py kurtar [--dosya=...]   # yarıda kalmış yazımı tamamla
```
Yazım aşamalıdır ve atomiktir (2026-12-01): yedek, sonra `karar_checkpoint.json` işareti "yaziliyor", sonra
geçici dosya + `os.replace` + sha256 doğrulaması, sonra özet ve günlük, en sonda işaret "tamam". Bir kesintiden
sonra bir sonraki yazım (ya da `kurtar`) işareti okur. Dosya hedef hâlindeyse eksik günlük satırlarını bir kez
ekler, eski hâlindeyse yalnız işareti kapatır. Başka bir hâlde durur ve elle bakılmasını ister. `geri` önce yedeğin
biçimini denetler (UTF-8 JSON sözlük, her giriş geçerli); bozuk yedek reddedilir. Sınama:
`python tests\karar_kurtar_test.py`.
Kova kararları da aynı yazıcıdan geçer: `--dosya=kova_karar.json` (`kontrol_sayfa.py uygula kova` bunu kullanır).
`denetle` üç dosyayı da (claude_karar, claude_tur, kova_karar) yazıcı dışı değişikliğe karşı denetler.

### Çıktı kapısı
```
python envanter_cikti.py --kuru            # kapıyı sına, hiçbir şey yazma (çıkış 0 = açık, 2 = kapalı)
python envanter_cikti.py                   # kapı açıksa PostGIS → Excel/GPKG (önce: pg baslat)
python envanter_cikti.py --kapi-gec="neden"   # yalnız sayı korumasını bilerek geç (neden geçmişe yazılır)
python kapi_test.py                        # kapıların kendisini bilerek tetikleyen sınama (22/22)
python postgis_migrate.py                  # PostGIS şemasını kur/güncelle (idempotent; --durum yalnız okur)
```
PostGIS şeması (2026-12-01, K6): tablo/sütun/tetikleyici komutları yalnız `postgis_migrate.py`'dedir.
`postgis_aktar` bağlanırken şemayı değiştirmez, yalnız okur. Gerekli sütun ya da `elle_duzeltme` tetikleyicisi
eksikse durur ve `python postgis_migrate.py` ister. Mevcut veritabanında bir kez çalıştırın: şema aynıdır, yalnız
`sema_surum` kaydı eklenir.
Önce kuru çalıştırma: `python postgis_migrate.py --kuru` salt okur oturumla göç hedefine göre eksik/fazla tablo,
sütun, tetikleyici ve sürüm kaydını listeler; hiçbir şey yazmaz. 2026-12-01 ölçümü: tek fark eksik `sema_surum` tablosu
(sürüm kaydı yok); sütun ve tetikleyici farkı 0. Gerçek göç 2026-12-01'de kullanıcı onayıyla uygulandı
(sha `ba82815a5bc0`): ardından `--kuru` fark 0, ikinci çağrı `guncel`. Veri satır sayıları, tetikleyiciler ve
`elle_kaydet` gövdesi önce/sonra aynı; yalnız `sema_surum` (1 satır) eklendi.
Kapı üç sırayla denetler:
1. `ad_duzeltme_test`: her test geçmeli.
2. `envanter_kontrol`: FAIL olmamalı.
3. Sayı koruması: son başarılı çalışmaya (`calisma_gecmisi.json`) göre toplam dükkân, kova ya da herhangi bir
   tür `max(3, min(20, %3))` sınırından fazla düşemez. Yeni sil, birleştirme ya da dükkân-değil kararlarının
   açıkladığı düşüş sayılmaz.

Neden ve sayılar `kapi_rapor.json` dosyasına yazılır. Her başarılı çıktı `calisma_gecmisi.json` dosyasına tür
sayılarıyla eklenir. `--kapi-gec` test ve FAIL kapılarını geçmez: onlar düzeltilmeden çıktı alınmaz.
Boş ya da belirsiz girdide kapı **kapalıdır** (2026-12-01): regresyon kümesi 0/0, yayımlanacak dükkân 0 ya da
`envanter_kontrol` sonucu PASS/WARN dışı. `--kapi-gec=` (boş neden) yok sayılır. Kodda `denetle(sayi=False)` yalnız
`sayi_kapali_neden="..."` ile çalışır ve gerekçe rapora yazılır. Sınama: `python tests\kapi_bos_test.py`.

### Bakım listesi
1. `python envanter_cikti.py --kuru` çalıştırın. Kapı kapalıysa `kapi_rapor.json` → `engel` alanına bakın.
2. Testlerden biri kaldıysa son karar ya da kural değişikliği bir hata sınıfını geri getirmiştir. Son yazımı
   `python karar_deposu.py gunluk` ile bulun; gerekirse `geri` ile yedeğe dönün.
3. Sayı kapısı kapandıysa `kapi_rapor.json` hangi türün düştüğünü gösterir. Düşüş gerçekse (örneğin dükkânlar
   kapanmışsa) `--kapi-gec="neden"` ile geçin. Değilse düşüşe yol açan değişikliği geri alın.
4. Kuyruklar (`dukkan_supheli.json`): `tur_supheli` (D11) içindekiler kural kanıtı olmayan riskli tür
   kararlarıdır. Silinmez; Mapillary fotoğrafına bakılıp `karar_deposu.py yaz --dosya=claude_tur.json` ile
   karara bağlanır.

### Tür kararı sistemi v2 (2026-11-27)
`isletme_kural.tur_karar(metin, ad)` her dükkân için `{tur, durum: kesin|belirsiz|yok, kural, adaylar, kanit, gerekce}`
döndürür. Bir kararın nedenini görmek için `python isletme_kural.py "AD" ["TABELA METNİ"]` çalıştırın.

Öncelik tablosu (ilk tutan kazanır):
1. B1 belediye, B2 akaryakıt, B3 banka (kesin marka), B4 pano numarası.
2. O1 öncelikli türler (O1e: emlakçı tabelasındaki "kiralık" emlak sayılır), O2 tasarruf finansman.
3. Sözcük katmanları: L1 adda güçlü sözcük > L2 adda zayıf > L3 metinde güçlü > L4 metinde zayıf.
   - Aynı katmanda iki tür varsa yalnız alt katmanlardan biri tek türü destekliyorsa o seçilir; yoksa **belirsiz** (X).
   - Metin katmanı yalnız tek dükkân türü gösteriyorsa karar verir; tabela metni komşu dükkânları da içerebilir.
4. C bağlam (kamu, marka_reklam), X belirsiz, Y kanıt yok.

Eşleşme kuralları:
- En uzun eşleşme kısayı yutar: "yapı market" > "market".
- ≤5 harfli sözcüklere yalnız Türkçe ekler ve firma ekleri (-san, -mar) eklenebilir; böylece CANTAV, BALON ve
  OTOMATİK yakalanmaz.
- Soyadı devamı (-oğlu, -soy, -kol) hiçbir sözcükte eşleşmez: DEMİRKOL, BERBEROĞLU.
- `YALNIZ_AD` (avm) yalnız adda sayılır. `TUR_ESLEME`: zuccaciye → mobilya_ev. `SINIR_VAKALARI`: "kahve" →
  belirsiz.

Zincir (`envanter_cikti.kayitlar`): kural kesin → kural kararı. Belirsiz ya da yok ise cephe/yerel model sorulur;
belirsizde modelin yanıtı **yalnız tabela kanıtındaki türlerden biriyse** kabul edilir. Göz kararı her şeyi geçer.
Kural(kesin) ile göz farklıysa `SON["tur_celiski"]` listesine düşer; bunlar kural bakımının girdisidir. Kayıttaki
`tur_gerekce` yalnız bellekte durur, Excel'e ve PostGIS'e yazılmaz.

**Kural ekleme ölçütü.** Bir kural ancak şu iki yoldan biriyle eklenir:
- kullanıcı kararıyla, ya da
- ≥3 bağımsız örnekle (göz kararı ya da altın set geliştirme yarısı).

Her iki yolda da şunlar zorunludur:
1. Nüfus farkı gözden geçirilir; eski ve yeni karar 1538 kayıtta karşılaştırılır.
2. Geliştirme yarısında gerileme olmaz.
3. `ad_duzeltme_testi.json` → `kural_testleri` içine gerekçeli bir test eklenir. Alanlar: `metin`, `durum`,
   `yasak_tur`.

**Altın setin test yarısı kural ayarında hiç kullanılmaz.** Tek kayıtlık bir örnek için kural eklenmez; o kayıt
göz kararıyla (`karar_deposu.py`) düzeltilir.

### Otomatik süzme katmanı (ek veri kaynağı, 2026-11-30; gölge, varsayılan KAPALI)
**Amaç.** Yeni çekim verisinde Claude göz kararından önce sahte okumaları ve mükerrerleri azaltmak. Göz kararını
kaldırmaz; ona daha kısa bir kuyruk bırakır. Model, Claude'un geçmiş sil/onay kararlarını **damıtan** bir lojistik
regresyondur, bağımsız bir doğruluk kaynağı değildir. Etiketler Claude'un kararlarıdır, altın set yalnız testte kullanılır.
- **(A) Mükerrer birleştirme:** ≤60 m komşu kayıt çiftleri. Özellikler: mesafe, ad benzerliği, ortak kanıt.
  `__ayri__` kararı ve iki farklı Claude onay adı hiç birleşmez.
- **(B) "Dükkân mı":** kayıt başına puan ve üç bant: `otomatik_kabul` / `supheli` / `otomatik_ret`. Her
  kararın gerekçesi `oto_neden` alanına yazılır. Claude'un sil/onay kararı olan kayda dokunulmaz.
  Alt modeller: DINOv2 gömmesi varsa görüntülü model, sunucu okuması yoksa sunucusuz model.

**Ne zaman devreye girer.** Yalnız `OTOMATIK_SUZME=1` ortam değişkeni ya da `--otomatik-suzme` ile açılır ve
yalnız `_modeller/otomatik_suzme/model.json` varsa çalışır. Kapalıyken `dukkan_tekil.tekil()` çıktısı bit bit
aynıdır. `tests\hepsi.py` değişkeni temizler. Açıkken ret alan kayıtlar `oto_suzme.json` günlüğüne yazılır.

**legacy_claude (K1, 2026-12-01).** `model.json` silinmedi. Model "Claude'dan damıtılmış"tır: etiketleri Claude'lu
son listeden gelir.
- İşaret:
  - Kodda `otomatik_suzme.LEGACY_CLAUDE=True` ve `ETIKET_KAYNAK="claude_offline"`.
  - `model_yukle` eski dosyaya bu alanları yalnız bellekte ekler; dosya baytları değişmez.
  - `egit` yeni dosyaya yazar.
  - Otomatik mod özetinin `model` alanı `legacy_claude` taşır.
- Varsayılan KAPALI kanıtı (`tests\otomatik_suzme_test.py` 20/20):
  - Bayraksız yeni süreçte `otomatik_suzme.acik()` ve `otomatik_mod.acik()` ikisi de False.
  - model.json varken bile `tekil_kancasi` listeyi aynen döndürür.
  - `model_yukle`'yi yalnız `tekil_kancasi` (OTOMATIK_SUZME) ve `otomatik_mod.model_al` (OTOMATIK_MOD) çağırır.
- **LEGACY-KARAR (kullanıcı kararı, 2026-12-01): legacy_claude canlı karardan çıkarıldı, dosya duruyor.**
  - Otomatik mod varsayılan olarak model YÜKLEMEZ; `varlik_guven` bandı `otomatik_suzme.basit_puan` yolundan gelir
    (`puan_kaynak = basit_puan`). Model tahmini E ve olası mükerrer çift bu yüzden üretilmez (`tahmin_E = null`).
  - `OTOMATIK_MOD_MODEL` ile açıkça verilen model `legacy_claude` işaretliyse reddedilir (özet `legacy_red`).
  - Yıldırım otomatik çıktısı (yalnız dağılım; doğruluk ölçülmedi): varlık bandı yüksek/orta/düşük
    1205/1722/365 -> 1799/1466/27, tam 3292 aynı, puan kaynağı model 3292 -> basit_puan 3292.
    Basit puan olasılık değildir; "yüksek" sayısının artması doğruluk artışı demek değildir.
  - Claude'lu canlı hat değişmedi (karakterizasyon fark 0, `_canli\yildirim_v2` SHA256 aynı).

**Komutlar.**
```
python otomatik_suzme_egit.py degerlendir   # iç içe dizi-GroupKFold; rapor _egitim/otomatik_suzme_rapor.md + denetim örneği
python otomatik_suzme_egit.py egit          # _modeller/otomatik_suzme/model.json (sürüm, veri sha256, tarih, metrikler)
python tests\otomatik_suzme_test.py
```
**Sınırlar.**
- Ölçümler Yıldırım verisinde, Claude'suz hattın benzetimiyle alınmıştır. Başka ilçede ya da başka kamerada
  yeniden doğrulanmalıdır.
- Kayıt düzeyinde ≤%2 gerçek dükkân kaybı hedefi tutulmadı; sayılar ve eşik seçenekleri raporda.
- (A) güvenli kesinliğe ulaşmadığı için fiilen kapalı (eşik 0,99). Mükerrerlerin çoğu ad varyantı değil,
  aynı cephedeki başka yazılardır.
- Altın set seçim yanlıdır: Claude'un daha önce baktığı kayıtlardan seçilmiştir.

### Otomatik mod (yeni veri: ek veri kaynağı, yeni ilçeler; 2026-12-01; varsayılan KAPALI)
> **Uyarı: bu mod doğruluğu ölçmez, güveni gösterir.** Claude göz kararı ve insan denetimi yoktur. Bantlar
> "ne kadar emin" sorusunu yanıtlar; "ne kadar doğru" sorusunu yalnız etiketli bir örnek yanıtlar.

**Amaç.** Kullanıcı kararıyla (2026-12-01) yeni veride hat Claude'suz ve insansız, tamamen otomatik çalışır.
**Hiçbir kayıt silinmez ya da birleştirilmez** (karar C, A üzerine kurulu):
- Tam liste: her tekil okuma bir satırdır. "Yüksek güven" sayfası/katmanı bu listenin yalnız süzgecidir.
- "Dükkân dışı" katmanı: kuralla kesin dükkân değil türü alanlar (belediye/kurum, ATM, ilan, kiralık). Kamu türü dışarı alınmaz.
- Her satırda üç güven bandı (`yuksek`/`orta`/`dusuk`) ve gerekçe vardır:
  - `varlik_guven`: dükkân mı? `otomatik_suzme` modelinin puanından gelir. Model yoksa açıklanabilir basit puan kullanılır.
  - `ad_guven`: ikinci okuyucu aynı mı, kesik ya da şüpheli okuma var mı?
  - `tur_guven`: tür kuraldan mı, görüntüden mi geldi, yoksa belirsiz mi?
- `olasi_mukerrer`: çift modeli p≥0,5 olan komşu kayıtlar. Yalnız işarettir, birleştirilmez.
- Sayı tek bir rakam olarak verilmez. N tam liste olup üst sınırdır; ayrıca bant dağılımı ve beklenen sayı
  `E = Σp − Σ(olası mükerrer düzeltmesi)` verilir.

**Kapı (yanlış alarm yok, gerçek alarm kalır).**
- Engeller (çıkış 2):
  - Bütünlük bozulursa. Korunum `tam + dışı = teyit` sağlanmalı. Ayrıca kimlik tekrarı, geçersiz bant/puan ya da ilçe dışı nokta olmamalı.
  - Aynı girdi imzasıyla sayı eşikten fazla değişirse (gerileme). `--kapi-gec="neden"` ile geçilir.
- Engellemez:
  - Girdi değiştiğinde (yeni veri) yalnız uyarı verir.
  - `envanter_kontrol` sonuçları ve Claude ad regresyon seti bilgi olarak yazılır.

**Nereye yazar.**
- Yalnız `_canli/<kaynak>_otomatik/` klasörüne yazar.
- Claude dosyaları kopyalanmaz: `claude_*`, `karar_*`, `kova_karar*` ve `dukkan_okuma.json` içindeki `claude_ek` okumaları.
- Kaynak klasör salt okunur. Kaynak değişirse çıkış 3 olur.
- karar_deposu, PostGIS ve Ollama kullanılmaz.
- Çıktılar:
  - `<ad>_envanter.xlsx`: Dükkânlar (tam), Yüksek güven, Dükkân dışı, Kovalar, Sayı özeti ve Denetim sayfaları.
  - `.gpkg`
  - `nesneler_zengin.geojson`
  - `otomatik_ozet.json`, `otomatik_kayit.json`, `otomatik_kapi.json`
- Önceki çıktılar `_onceki/<zaman>/` altına taşınır; son 10 tutulur.
- Kapalıyken Claude'lu hat bayt bayt aynıdır.

**Claude bağımlılığı: `dukkan_tur.json`, `dukkan_tur_cephe.json`, `okuma_v2.json` (K2 incelemesi, 2026-12-01).**
Bu bölüm yalnız rapordur; kod davranışı değişmedi. Karar kullanıcıdadır.
- **`dukkan_tur.json` / `dukkan_tur_cephe.json`: kapsam Claude seçimine bağlı, tür yolunda CANLI.**
  - Aday listesi: `dukkan_tur.adaylar()` (`dukkan_tur.py:40-53`) ve `tur_cephe.py:90`. İkisi de Claude'lu
    `dukkanlar_teyit.geojson` üzerinden kurulur. O dosyayı `dukkan_tekil.py:22,25` `claude_karar`/`claude_tur` ile
    süzer ve yeniden adlandırır.
  - Yanıtlar Claude etiketi değildir; Qwen3-VL 30B yanıtıdır (570/570 kayıt).
  - Bağımlılık, hangi kayda sorulduğundadır ve anahtar adındadır. 570 anahtarın 134'ü ham okumada yok; 69'u Claude
    ad düzeltmesiyle aynı.
  - Otomatik mod bu iki dosyayı kopyalar (`otomatik_mod.kopyalanir`, `otomatik_mod.py:189-194`; ikisi de dışlama
    listesinde değil).
  - `envanter_cikti.py:150-174` bunları tür kararında kullanır.
  - Mevcut `_canli/yildirim_v2_otomatik` çıktısında 3292 tabela kaydından 76'sının türü "görüntü tahmini"dir. Bu
    76'nın anahtarının 76'sı bu iki dosyadan gelir.
  - Claude'un görmediği kayıtlara bu kaynaktan tür hiç gelmez; tür bandı "düşük/belirsiz" kalır.
  - K7 (2026-12-01, kullanıcı kararı): otomatik çıktıda bu yoldan gelen türün kaynağı `claude_aday_kumesi` yazılır
    (`otomatik_mod.tur_kaynak_otomatik`). Yıldırım'da 76 kayıttır. Tür güveni bandı aynıdır (orta). Claude'lu hattın
    etiketi değişmez. Aday kümesini kuraldan ya da insan altın setinden kurmak ayrı bir iştir.
- **`okuma_v2.json`: kapsam Claude etiketli kümeye bağlı, ad/tür yolunda canlı DEĞİL.**
  - 749 kırpıntının 749'u `_modeller/siniflandirici/veri.json` kümesinde (Claude kararıyla etiketli), 572'si test
    dizilerinde. Üreten: `okuma_v2_test.py:30-45`.
  - `dukkan_okuma.json` içinde v2 modelli okuma 0. Yıldırım varsayılanı v1'dir (`dukkan_oku.py:97-100`).
  - Tek tüketici `dukkan_model._v2_ozellik` (`dukkan_model.py:121-138`). Bu, Claude etiketli ad sınıflandırıcısının
    özniteliğidir; çıktısı `dukkan_ad_puan.json` otomatik moda girmez (`CLAUDE_SIZAN_DOSYALAR`).
  - Otomatik moda kopyalanır, ama orada okuyan bir aşama yok.
- Ölçüm betiği salt okumadır: istek yok, yazma yok.

**Komutlar.**
```
python otomatik_mod.py [--kuru] [--kapi-gec="neden"]      # ya da: python envanter_cikti.py --otomatik / OTOMATIK_MOD=1
python tests\otomatik_mod_test.py
```
**Ölçüm (Yıldırım, altın set; kaynak `deneme\otomatik_mod_altin.py`).**
- Varlık bandı:
  - "Yüksek" banttaki gerçek dükkânlarda ad tam doğru oranı %48 [41-56]. Diğer bantlarda %26 [18-37].
  - Tür doğru oranı yüksek bantta %63, diğerlerinde %21.
  - Gerçek dükkânların %33'ü yüksek bandın dışında kalır. Yüksek bant tek başına envanter değildir.
- `ad_guven` kuralı altın setin geliştirme yarısında seçildi. Test yarısında ad tam doğru oranları:
  yüksek %68, orta %52, düşük %0.

**Kova (2026-12-01; kaynak `deneme\kova_otomatik_olcum.py`, rapor `_egitim\kova_otomatik_olcum_20261201.md`).**
- Otomatik kova listesi 804 kayıt, Claude'lu liste 495. Fark çoğunlukla Claude'un sildiği adaylardan gelir:
  311 kayıt, %39 [35-42]. Bu oran yanlı referansa göre ölçüldü.
- İnsan referansı yalnız `_egitim\elle_etiket_a.json` dosyasıdır: 120 Mapillary kova noktası.
  - Köken (K5, 2026-12-01, rapor `_egitim\kova_etiket_provenance_20261201.md`): **doğrulanamadı.** Etiketler
    `elle_etiket.py --kural-a` adlı yerel arayüzle (8001) tek tek yazılmış. Bu arayüz gizli sınıfı göstermez.
    Etiketler gizli sınıfın kopyası değildir: 106/117 uyum. Ama yazar ya da zaman kaydı yok, `_egitim/` git dışında.
    Bu yüzden "insan" bilgisi varsayımdır.
  - Hattın gördüğü gerçek kovaların tamamı otomatik çıktıda kalır: 75/75.
  - İnsanın "kova değil" dediği ve hattın gördüğü noktaların 12/17'si otomatik çıktıda kalır. Claude'lu listede bu sayı 4/17.
- Kova güveni varsayılan olarak ikilidir. Qwen "kova" dediyse yüksek, "göremiyorum" ya da sorulmadıysa düşük.
- `OTOMATIK_KOVA_BANT=uclu` ile üç bant açılır. Kural Qwen kararıyla Mapillary eşleşmesini birleştirir. Mapillary eşleşmesi, Mapillary'nin kendi kova tespitinin 8 m içinde olması demektir.
  - Qwen "kova" dedi ve Mapillary eşleşti: yüksek.
  - İkisinden yalnız biri var: orta.
  - İkisi de yok: düşük.
  - Kural sonradan seçildi. Yıldırım'da Claude-kova oranları: yüksek %96, orta %60, düşük %26.
  - İnsan noktalarında yüksek bantta kova oranı %96 [88-98], orta bantta %67 [42-85].
  - Mapillary kapsaması olmayan yerde (ör. ek veri kaynağı) kayıt hiçbir zaman yüksek banda girmez.
- Bant açık/kapalı ölçümü ve sahte kayıtların aşamaya atanması (2026-12-01, A6): yalnız ölçüm.
  Kaynak `deneme\kova_full_auto_olcum.py`, rapor `_egitim\kova_full_auto_olcum_20261201.md`. Sonuçlar:
  - Kapsama aynı kaldığında (75/91) sahte oranı ikilide 12/26, üçlüde (yüksek+orta) 8/26. GA'lar örtüşüyor,
    fark ayırt edilemiyor.
  - 487 yeni aday (Mapillary eşleşmesi yok) için bağımsız referans yok, ölçülemedi.
  - İnsan etiketine bağlı 3 sahte kaydın 2'si Qwen'in yanlış "kova" teyidinden geliyor, 1'i "göremiyorum" tutma
    kuralından. Hepsinin kaynağı SAM 3'tür. Örnek küçük, bu dağılım kanıt değildir.

**Sınırlar.**
- Sessiz hata riski: yanlış okuma yüksek banda girebilir, çünkü bunu yakalayacak bir göz yoktur.
- Sahte kayıt ayırma ölçülemedi: altın set Claude'lu listeden örneklendi ve yalnız 2 sahte kayıt içerir.
- Yeni ilçe ya da kamerada eşikler yeniden doğrulanmadı.
- `envanter_kontrol` mesajları hâlâ "Claude bakmalı" der. Bu modda bunlar yalnız bilgidir.
- İkinci okuyucu (sunucu) okuması yoksa `ad_guven` hiçbir zaman `yuksek` olmaz.

## Model seçimi ve ortak sunucu (OPERASYON, 2026-12-01)
**AD OKUMA 8B (yerel Ollama); tür / kova / yol / LLM 30B (ortak sunucu). Model seçimi `model_ayar.py`'den; ortak sunucu ≤2 eşzamanlı.**
- "Her şey 30B" hedefi VERİYLE ÇÜRÜTÜLDÜ: 50 kırpıntıda 30B ad okuma 8B'den iyi çıkmadı (boş dönmeyen 35 kayıtta tam
  %46 vs %54, p=0,25: ayırt edilemiyor); boş dönme %20-30 (`done_reason: length`), ~3x yavaş. Karar: ad okuma 8B'ye döndü
  (`_egitim\ad_okuma_8b_karar_*.md`). Eski "8B kullanılmıyor" iddiası artık geçersiz.
- Ad okuma (`dukkan_oku`, `okuma_v2`): `model_ayar.MODEL_AD_OKUMA = qwen3-vl:8b-instruct`, adres `model_ayar.ADRES_AD_OKUMA`
  (yerel `http://127.0.0.1:11434`; eski ayar 4096/800, okuma_v2 6144/700). Kova (`kova_yerel`): `MODEL_KOVA` 30B, adres
  `ADRES_KOVA` (ortak sunucu); kova ad okumaya bağlı DEĞİL. Tür (`dukkan_tur`, `tur_cephe`), web/LLM, `arac\yolo_hakem_ai`: 30B.
  Model adı başka dosyaya yazılmaz; `tests\model_ayar_test.py` AST ile tarar.
- 30B düşünen modeldir: `model_ayar.secenek()` num_ctx ≥ 8192, num_predict ≥ 1800 gönderir (küçük bütçede içerik boş
  döner). `AD_OKUMA_NUM_PREDICT` (varsayılan 1800) yalnız ad okuma 30B'ye ayarlanırsa (deneme: `MODEL_AD_OKUMA` ortam
  değişkeni) geçerlidir; 2800 denemesi boşları gidermedi (2800'de 2/10, 3200'de 3/10 boş).
- Ortak sunucu kuralı (tür, kova): tek model, en fazla 2 eşzamanlı istek (`model_ayar.eszamanli`), `ollama pull` yok.
  Sunucu erişilemezse yerele düşülmez (açık hata). > 30 istek ya da sunucuda başka model yüklüyse `--sunucu-onay`. Yerel 8B ad
  okuma bu kontrole takılmaz.
- `.env`'deki eski 8B satırları (`OLLAMA_BASE_URL` :8003, `OLLAMA_MODEL`) yorum satırına alındı.
- Bilinçli istisnalar: `isletme_hat` yalnız metinden tür sorusu `gemma3:27b` (`model_ayar.MODEL_ISLETME_METIN`;
  önbellek model adına bağlı, değiştirmek kullanıcı kararı); ortak sunucudaki eski `envanter-tabela` modeli ve
  `tabela_sunucu_oku` (30B tabanlı, ayrı iş) yalnız `--model=envanter-tabela` / sunucu yolu ile; `dukkan_tur.ESKI_MODEL`
  model alanı olmayan eski kayıtların tarihsel etiketidir. Yol durumu katmanı 2026-12-08'de projeden kaldırıldı
  (yedek: `_canli/yildirim_v2/_arsiv_yedek/yol_kaldirma_20261208/`).
- Mevcut `dukkan_okuma.json` okumaları (5948) zaten 8B; veri yenileme (B) **ertelendi, önerilmiyor**. `okuma_yenile.py`
  ad okuma 8B iken çalışmayı reddeder (yalnız bilinçli 30B denemesi: `MODEL_AD_OKUMA=qwen3-vl:30b` + kullanıcı onayı).

## Çalıştırma
```
pip install fastapi uvicorn
python web_app.py        # http://127.0.0.1:8000  (Pillow varsa fotoğraflar WebP küçük resim olarak gelir)
```
PostGIS kapalıysa harita `nesneler_zengin.geojson` kayıtlı kopyasından açılır ve sarı "Eski veri" bandı çıkar.
İki kopya vardır, daha yenisi kullanılır: `_canli/<ad>/nesneler_zengin.geojson` (`envanter_cikti.py` yazar, kapılı) ve
web yedeği `_web_onbellek/yedek/<ad>/nesneler_zengin.geojson` (+ `.sha256`; PostGIS'ten her okumada veri değiştiyse
yenilenir, atomik). **Web uygulaması `_canli/` klasörüne yazmaz** (2026-12-01, A1-1; `tests\web_test.py`).
sha256'sı tutmayan web yedeği kullanılmaz.
Kopya üretilen dosyadır, git'te izlenmez: temiz klonda PostGIS kapalı ve kopya yoksa uç 503 + "envanter_cikti.py
çalıştırın" ipucu döner (ham `nesneler.geojson` envanter yerine gösterilmez).
Harita kütüphaneleri `web/vendor/`'dan yerel gelir (lisanslar yanında); internet yoksa uygulama ve işaretler
çalışır, yalnız harita zemini (OpenFreeMap karoları) boş/gri kalır.
Kapsama `kapsama.json`'dan gelir; tarama/OSM önbelleği değişince kendiliğinden yeniden hesaplanır.

Uç noktalar: `/api/noktalar/{ad}[?bbox=b,g,k,d]` (harita, sıkıştırılmış satırlar), `/api/kayit/{ad}/{id}`
(popup: fotoğraf, Mapillary, Google Haritalar bağlantısı), `/api/ozet`,
`/api/mahalleler`, `/api/isletmeler.csv` (2026-11-30'dan beri Excel-TR: UTF-8 BOM + `;` ayırıcı; eski virgüllü biçim `?ayirici=virgul`), `/canli_kare/{ad}/{dosya}?w=240|400|800` (WebP önizleme,
`_web_onbellek/onizleme/` silinebilir). Eski `/api/canli/{ad}` (tam GeoJSON) ve `/api/isletmeler` geriye uyum
için duruyor. Yalnız 127.0.0.1/localhost Host başlığı kabul edilir; başka ad için `WEB_IZINLI_HOST=ad1,ad2`.

## Dosya haritası
Her kök `.py` dosyasının rolü (hat adımı / içe aktarılan modül / web / elle araç) ve her klasörün amacı + git
durumu: [`docs/DIZIN.md`](docs/DIZIN.md). Kök dosyalar yerinden oynatılmaz: düz `import` ve kökten yol varsayımı var.
- **Hat (kök):** `envanter.py` adımları (`canli_ilce`, `dukkan_oku`, `yer_ek`, `kirp_kaynak`, `dukkan_model`,
  `dukkan_teyit`, `dukkan_tur`, `tur_cephe`, `siniflandirici`, `kova_yerel`, `kova_son`, `envanter_kontrol`,
  `envanter_cikti`, `cikti_kapisi`, `postgis_aktar`) ve içe aktardıkları (`isletme_hat`, `isletme_kural`,
  `karar_deposu`, `ilce_ayar`, `sokak`, `kova_turu`, `app` …); web: `web_app.py` + `web/` (harita kütüphaneleri
  `web/vendor/` altında yerel). Testler: `python tests\hepsi.py`.
- **Kökte kalan elle çalıştırılan araçlar:** `kontrol_sayfa`, `altin_set`, `kacan_denetim`, `gopro_oncelik`,
  `tabela_sunucu_oku`, `tabela_cikti` / `tabela_eslestir` (beyan kıyası), `dukkan_kontrol`, `sam3_ayar`, `yolo_uzlasma` vb.
- **`arac/`** (git'te; kullanılmayan eski hat/eğitim araçları, 2026-11-30 taşındı): YOLO eğitim/hakem hattı
  (`yolo_egit`, `yolo_hakem`, `yolo_hakem_ai`, `yolo_ornek`, `yolo_kova_temizle`, `sam3_etiketle`, `dis_veri_incele`),
  `kova_hakem` (v1 hakemi), `sam3_qwen` (yerini `kova_yerel` aldı), `tabela_kesik` (yerini `isletme_hat.kesik_supheli`
  aldı). Kökten çalıştırılır: `python arac\yolo_egit.py …` (dosya başı kökü `sys.path`'e ekler, yollar kökten).
- **`deneme/`** (git dışı): tek seferlik ölçüm/deneme betikleri; aynı biçimde kökten `python deneme\x.py`.
- `mahalle_ozet.csv` artık izlenmez (`mapillary_envanter.py` türevi); güncel kapsama `kapsama.py` → `kapsama.json`.
