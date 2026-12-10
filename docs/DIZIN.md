# Dizin haritası

Bu dosya yalnız belgedir; hiçbir kod okumaz. Bütün betikler kökten çalışır (`python <ad>.py`, CWD = depo kökü),
birbirini düz `import <ad>` ile içe aktarır ve yolları `os.path.dirname(__file__)` ile kökten kurar. Bu yüzden
kök `.py` dosyaları yerinden oynatılmaz; taşınırsa içe aktaranlar ve elle çalıştırma komutları kırılır
(2026-11-30 incelemesi: aşağıdaki "eski görünen" dosyaların hepsi hâlâ içe aktarılıyor).

**Paket yapısı kararı (2026-11-30): taşıma yapılmadı.** Kanıt: 63 kök `.py`'nin 47'si hafıza notlarında
`python <ad>.py` komutuyla geçiyor; `envanter.py` adımları dosya adıyla (16 `"<ad>.py"` dizesi) alt süreç olarak
çalıştırıyor; `ilce_ayar.me()` `mapillary_envanter`'in modül globallerini yazıyor; `app` ↔ `sokak` döngüsel olarak
özel adları (`_yakin_get_h` ...) içe aktarıyor. Yönlendirici (eski yolda `from paket.x import *`) dosyalar kökteki
dosya sayısını azaltmaz, özel adları ve modül global yazımını taşımaz; yani getirisi yok, kırma riski var.
İçe aktarma + hafıza `<ad>.py` taramasında hiç anılmayan kök betik yalnız `altin_set` ve `dukkan_kontrol`
(+ `tests\hepsi.py`'nin yolla çalıştırdığı `kapi_test`, `okuma_v2_test`); bunlar için ayrı paket açmak değmez.
**Büyük dosya bölme kararı (2026-11-30): bölünmedi, yalnız `tests\karakter_test.py` eklendi.** `mapillary_envanter`
yeniden dışa veren bir cepheye bölünürse `ilce_ayar.me()`'nin `m.ONBELLEK = ...` yazımı alt modüle ulaşmaz (test
bunu `islev_globali_ayni` ile yakalar); `app`/`sokak` birbirinden işlev içinde özel ad alıyor; `web_app` tek `app`
nesnesine bağlı rotalar + modül önbellekleri taşıyor ve uçların tamamı PostGIS verisiyle sınanmadan davranış eşitliği
kanıtlanamaz.

Rol kaynağı: `envanter.py` adım listesi, kök modüllerin `import` ağacı (ast ile çıkarıldı) ve dosya başı açıklamaları.

## Kök `.py` dosyaları

### Hat adımları (`python envanter.py` sırasıyla çağırır)
| Dosya | Adım | Rol |
|---|---|---|
| `envanter.py` | — | Tek komut: adımları sırayla, kaldığı yerden çalıştırır (`--adim=`, `--ilce=`) |
| `canli_ilce.py` | tarama (C:\yv) | İlçedeki Mapillary 360° karelerinde SAM 3 tespiti → `nesneler.geojson` |
| `dukkan_oku.py` | dukkan (`yerler`, `oku`, `tekil`) | Tabela tespitlerinden dükkân yerleri → yerel Qwen3-VL ile ad okuma |
| `yer_ek.py` | dukkan | Okunmamış tabela kümelerini ayrı yer olarak ekler |
| `kirp_kaynak.py` | dukkan (`genis`, C:\yv) | Kırpıntının kaynak karesi + geniş kırpıntı |
| `dukkan_model.py` | teyit (`puanla`, C:\yv) | Ad sınıflandırıcısı: kontrol sırası + şüpheli |
| `dukkan_teyit.py` | teyit | Dükkânın gerçekten orada olduğunun teyidi |
| `dukkan_tur.py` | teyit | Kuralın bulamadığı dükkân türü (yerel model) |
| `tur_cephe.py` | teyit | Tür için cephe sorusu (ek kaynak) |
| `siniflandirici.py` | kova (`puanla`, C:\yv) | DINOv2 sınıflandırıcı puanı (dükkân + kova) |
| `kova_yerel.py` | kova | Kova doğrulama (yerel, ilçe sınırı içi) |
| `kova_son.py` | kova | Kova son listesi (içinde `kova_test.birlesik` kullanır) |
| `envanter_kontrol.py` | denetim | Öz denetim → `denetim.json` |
| `envanter_cikti.py` | denetim | Çıktı kapısı + Excel/GPKG/PostGIS/geojson (`--kuru`: yalnız kapı) |

### Hattın içe aktardığı modüller
| Dosya | Rol |
|---|---|
| `model_ayar.py` | **Tek model ayar noktası** (2026-12-01; "her şey 30B" veriyle çürütüldü, ad okuma 8B'ye döndü): `MODEL_AD_OKUMA` (`qwen3-vl:8b-instruct`, yerel, `ADRES_AD_OKUMA`), `MODEL_TUR`, `MODEL_KOVA` (`ADRES_KOVA`), `MODEL_YOL` (hepsi `qwen3-vl:30b`), ortak sunucu adresi `SUNUCU`, `ESZAMANLI_UST=2`, `ONAY_ESIK=30`, düşünen model jeton ayarı `secenek()`. Model adı başka dosyada sabit yazılmaz (`tests/model_ayar_test.py` AST taraması). **Bilinçli istisnalar:** `MODEL_ISLETME_METIN="gemma3:27b"` (`isletme_hat` yalnız metinden tür; önbellek model adına bağlı, değiştirmek kullanıcı kararı); `dukkan_tur.ESKI_MODEL` (model alanı olmayan eski kayıtlar için tarihsel 8B etiketi, çağrı değil); `envanter-tabela` (ortak sunucudaki eski önbellekli model, yalnız `--model=envanter-tabela` ile). Yol durumu katmanı kaldırıldı (2026-12-08). Yalnız stdlib |
| `ilce_ayar.py` | İlçe seçimi; çalışma klasörü (`_canli/yildirim_v2`) ve önbellek yolu buradan |
| `cikti_kapisi.py` | Çıktı kapısı (regresyon testi + denetim FAIL + sayı koruma + 3a ek kayıt bütünlüğü) |
| `ek_kayit.py` | Ek kayıtlar (2026-12-03): hattın üretmediği ama yayımlanan dükkân/kova kayıtlarının kalıcı kaynağı `<ilçe>/ek_kayitlar.json` (ek_id, kaynak, oluşturma, durum dogrulandi/inceleme/kaldirildi, doğrulama, eşleşme). Her çalıştırmada hatla dedup; inceleme asla Yüksek yayımlanmaz; silme yok (durum kaldirildi). Okuyan: `envanter_cikti.yayin_kayitlari`, `cikti_kapisi` 3a, `postgis_aktar.envanter_yukle` (kaynak bazında tarama) |
| `karar_deposu.py` | `claude_*.json` / `kova_karar.json` için tek güvenli yazıcı (elle de çalışır) |
| `postgis_aktar.py` | PostGIS yazımı (`envanter_cikti` ve `kapi_test` içe aktarır). 2026-12-01 (K6): bağlanış şemayı yalnız okur (`sema_eksik`); eksikse durur |
| `postgis_migrate.py` | PostGIS şema göçü (K6): `SEMA` (CREATE/ALTER/tetikleyici) burada; `python postgis_migrate.py` idempotent uygular, `sema_surum` tablosuna sha256 yazar; `--durum` yalnız okur; `--kuru` salt okur fark raporu (eksik/fazla tablo-sütun-tetikleyici + sürüm). Hiçbir modül içe aktarmaz (yalnız `tests/postgis_migrate_test.py`) |
| `ruhsat_kiyas.py` | **Ruhsat kıyaslama çekirdeği** (2026-12-08, kullanıcı kararı; tasarım `opus-uzman`): envanter dükkânlarını ruhsat anlık görüntüsüyle karşılaştırıp 5 liste üretir (eşleşen, "ruhsat kaydı bulunamadı — doğrulanmalı", kapalı ruhsat, belirsiz, görüntüde bulunamadı). Saf hesap: ağ/veritabanı YOK, `public.dukkanlar`'a yazmaz, kapılara dokunmaz; mevcut hattan içe aktarılmaz. Konum→aday (75 m), ad (ayırt edici kısım, Jaro-Winkler+Levenshtein), tür, parsel puanı, bire bir atama (scipy). KVKK: çıktıda ruhsat adı/unvanı yok, yalnız ruhsat_id ve puanlar. **Gerçek ruhsat verisiyle henüz çalıştırılmadı** (Yakın API yetkisi bekleniyor); eşikler sentetik dünyada seçildi. Yalnız stdlib + scipy |
| `tests/ruhsat_kiyas_test.py` | Ruhsat kıyas SENTETİK doğrulaması (birim kontroller + sentetik dünya: yanlış damga, yakalama, eşleşen yanlışı, belirsiz payı; ağ/veritabanı/gerçek veri yok). `tests\hepsi.py`'ye bilerek EKLENMEDİ (kullanıcı kararı 2026-12-08); `python testsuhsat_kiyas_test.py` ile ayrı koşar (~17 sn) |
| `yedek_kok.py` | Yedek yollarının tek kaynağı (2026-12-01, K4): `karar_deposu` (karar yedekleri) ve `web_app` (PostGIS web yedeği) içe aktarır. `YEDEK_KOK` (ortam ya da `.env`) tanımsızsa eski yerler; tanımlıysa `<kök>/karar/...` ve `<kök>/web/`. Yedek projeyle aynı diskteyse stderr uyarısı. `python yedek_kok.py` durum gösterir |
| `ad_duzeltme_test.py` | Ad düzeltme regresyonu; kapı içinde ve `tests\hepsi.py`'de koşar |
| `yan_dukkan.py` | Yan yana dükkân kaybı denetimi |
| `dukkan_ad.py`, `dukkan_tekil.py`, `okuma_v2.py` | `dukkan_oku`'dan ayrılmış ad kuralları / tekilleştirme / okuma v2 |
| `isletme_hat.py`, `isletme_kural.py` | Tür kuralları ve işletme listesi (birçok adım içe aktarır) |
| `kapsama.py` | Sokak kapsaması (`envanter_cikti` ve `web_app` içe aktarır) |
| `pano_bakis.py` | 360° kareden perspektif görüntü |
| `canli_hat.py` | Eski "canlı hat"; `canli_ilce` hâlâ içe aktarır (Graph API, ışın takibi). Yol durumu katmanı 2026-12-08'de kaldırıldı |
| `mapillary_envanter.py` | Eski Mapillary nesne envanteri; `ilce_ayar.me()`, `kapsama`, `gopro_oncelik` içe aktarır |
| `app.py`, `sokak.py` | Eski FastAPI denetim arka ucu; `app` LLM istemcisi olarak `isletme_hat`, `kova_turu`, `tabela_metin` tarafından, `sokak` `kova_turu`, `kova_coklu`, `cm_bakis` tarafından içe aktarılır. Web uygulaması **değildir** (o `web_app.py`) |
| `kova_turu.py`, `kova_dogrula.py`, `cm_bakis.py`, `tabela_metin.py` | Eski kova türü / doğrulama / CycloMedia bakış / tabela OCR; başka modüller içe aktarır |
| `canli_yollari.py` | Canlı çalışma yolları (yalnız stdlib): `calisma(ad)` → `_canli/<ad>` ya da arşivdeki `_arsiv/canli_eski/<ad>`; önbellek yolları `MLY_KARELER`, `ADRES_ONBELLEK`. `canli_hat`, `canli_ilce`, `canli_zenginlestir`, `colmap_tabela`, `arac\kova_hakem`, `arac\yolo_egit`, `arac\yolo_hakem` kullanır |
| `otomatik_suzme.py` | ek veri kaynağı sahte/mükerrer süzmenin otomatik katmanı (Claude göz kararını damıtan LR; mükerrer birleştirme + dükkân mı üç bandı). `dukkan_tekil.tekil()` sonunda kancayla çağrılır; **varsayılan KAPALI** (`OTOMATIK_SUZME=1` ya da `--otomatik-suzme` ile açılır), model yoksa yine kapalı. Açıkken `oto_suzme.json` günlüğü yazar. Yalnız stdlib (DINOv2 özelliği için numpy, isteğe bağlı) |
| `otomatik_mod.py` | **Otomatik mod** (yeni veri, Claude'suz/insansız; 2026-12-01). Varsayılan KAPALI: `OTOMATIK_MOD=1`, `envanter_cikti.py --otomatik` ya da doğrudan `python otomatik_mod.py`. Claude'suz girdileri `_canli/<kaynak>_otomatik/` klasörüne kopyalar, tekil→teyit→kova hattını orada çalıştırır, hiçbir kaydı silmez/birleştirmez; satır başına varlık/ad/tür güven bandı, tam liste + yüksek güven süzgeci + dükkân dışı katmanı, bütünlük kapısı. **Doğruluğu ölçmez, güveni gösterir.** Kaynağa, karar_deposu'na, PostGIS'e, Ollama'ya dokunmaz |
| `kova_test.py` | Kova birleştirme yardımcıları; `kova_son.py` içe aktarır (izlenir; genel `*_test.py` ignore kuralı 2026-11-30 kaldırıldı) |

### Web
| Dosya | Rol |
|---|---|
| `web_app.py` | Web uygulaması (`python web_app.py`, port 8000) + `web/` (statik dosyalar, `web/vendor/` yerel kütüphaneler). `_canli/` altında `nesneler.geojson` olan her klasörü "çalışma" olarak listeler (2026-11-30'dan beri yalnız aktif `yildirim_v2`; eskiler arşivde) |

### Elle çalıştırılan araçlar ve eski/deneme betikleri (hiçbir modül içe aktarmaz)
`kontrol_sayfa` (gözle kontrol; `kacan_denetim` içe aktarır), `kapi_test` (kapı sınaması, `tests\hepsi.py`),
`altin_set` (altın set etiketleme, port 8004), `kacan_denetim`, `gopro_oncelik`, `dukkan_kontrol`,
`tabela_sunucu_oku` + `tabela_sunucu_model`, `tabela_cikti`, `tabela_eslestir` + `tabela_beyan`, `tabela_boyut`,
`isletme_hakem`, `tabela_hakem` (+ `tabela_okuma_test`), `net_kirp`, `sam3_ayar` + `yolo_uzlasma`,
`canli_zenginlestir` (eski çalışmalar için adres/link; `canli_yollari.calisma`), `colmap_tabela` (COLMAP denemesi),
`kova_coklu`, `kova_sam3`, `kova_egitim`, `elle_etiket`, `okuma_v2_test`,
`haiku_sinyal` (2026-12-02, ÜÇÜNCÜ SİNYAL, harici API Anthropic Claude Haiku; VARSAYILAN KAPALI: `--haiku --gercek` ve `HAIKU_API_KEY` ister, aksi hâlde kuru çalıştırma / devre dışı; yalnız 30B'nin belirsiz bıraktığı dükkân türü / kova kümesi; 500K jeton sınırı; sonuç `dukkan_tur_haiku.json` / `kova_haiku.json`, karar dosyalarına yazılmaz) ve `haiku_olcum` (ölçüm betiği, kuru çalıştırma varsayılan; gerçek ölçüm ayrı onay). Tasarım: `_egitim/haiku_entegrasyon_tasarim_20261202.md`.
`okuma_yenile` (2026-12-01, "her şey 30B" Adım B, ERTELENDİ; ad okuma 8B iken reddeder, yalnız bilinçli 30B denemesi: eski 8B okumaları 30B ile ortak sunucuda yeniden okur; sonuç
`_canli/<ilçe>/_yenileme_30b/` ara klasörüne, kaldığı yerden; boş içerik kayda geçmez; canlıya yalnız `takas` komutuyla,
eski dosya `_onceki/<zaman>/`'a kopyalanır, yalnız 8B kayıtlar değişir),
`otomatik_suzme_egit` (otomatik süzme modelini eğitir/değerlendirir: `egit` → `_modeller/otomatik_suzme/model.json`,
`degerlendir` → `_egitim/otomatik_suzme_rapor.{json,md}` + etiketsiz denetim örneği; canlı dosyalara yazmaz).
Bunların çoğunun komutu hafıza notlarında `python <ad>.py` olarak geçtiği için kökte bırakıldı.

## Klasörler
| Klasör | Git | Amaç |
|---|---|---|
| `_canli/yildirim_v2/` | çıktı dosyaları izlenir, alt klasörler değil; `nesneler_zengin.geojson` (web/çıktı yedeği, üretilen) izlenmez | **Güncel çalışma**: kararlar, geojson, xlsx/gpkg |
| `_canli/<ad>_otomatik/` | dışı | Otomatik mod çıktısı (`otomatik_mod.py`): Claude'suz girdi kopyası + envanter, `_onceki/` son 10 çıktı. Kaynak klasörden ayrıdır. `nesneler.geojson` içerdiği için web listesinde çalışma olarak görünür |
| `_arsiv/canli_eski/{yildirim,eflak,eflak_tam}/` | dışı | Eski canlı hat çalışmaları (2026-11-30'da `_canli/`'dan taşındı: 19734 + 123 + 566 dosya, 291 + 1,8 + 11 MB; silinmedi). Web listesinde görünmez; `arac\kova_hakem`, `arac\yolo_egit`, `arac\yolo_hakem`, `colmap_tabela`, `canli_zenginlestir --ad=`, `canli_ilce --ad=yildirim` `canli_yollari.calisma()` ile buradan okur |
| `_canli/mly_kareler/` | dışı | `canli_hat.py` panorama önbelleği (`net_kirp` çevrimdışı test de kullanır). **Yerinde bırakıldı**: taşınırsa ~565 MB yeniden indirilir |
| `_canli/adres.json` | dışı | `canli_zenginlestir.py` adres önbelleği. **Yerinde bırakıldı** (taşınırsa adresler dakikada 60 sorguyla yeniden çekilir) |
| `_mly_onbellek/` | yalnız `osm_mahalleler.json` | Mapillary karo / OSM / sınır önbelleği (`ilce_ayar.ONBELLEK`) |
| `_arsiv/` | dışı | Arşiv ve yedekler (yedekler; yol kaldırma yedeği `_canli/yildirim_v2/_arsiv_yedek/yol_kaldirma_20261208/`) |
| `_egitim/` | dışı | Eğitim/deneme çıktıları, günlükler, eski yedek betikler |
| `_modeller/`, `weights/`, `runs/`, `*.pt` | dışı | Model ağırlıkları (SAM 3, sınıflandırıcılar, YOLO; `_modeller/otomatik_suzme/model.json` otomatik süzme modeli, `python otomatik_suzme_egit.py egit` ile yeniden üretilir) |
| `_kova_kareler*/`, `_tabela_kareler*/` | dışı | Kova/tabela kare önbellekleri (`kova_turu`, `kova_coklu`, `kova_sam3`, `tabela_metin`, `isletme_hat`) |
| `_veri/` | dışı | `isletme_hat` yolu olarak anılır (şu an boş) |
| `_web_onbellek/` | dışı | Web önizleme (WebP) önbelleği ve `yedek/<ad>/nesneler_zengin.geojson` (+`.sha256`) web'in PostGIS yedeği (türev; 2026-12-01'den beri web `_canli/`'ya yazmaz); silinebilir |
| `arac/` | izlenir | Kullanılmayan eski hat/eğitim araçları; `python arac\x.py` kökten |
| `deneme/` | dışı | Tek seferlik denemeler; `python deneme\x.py` kökten |
| `tests/` | izlenir | `python tests\hepsi.py` (web: `tests/web_test.py` TestClient, PostGIS sahte; karar deposu kesinti/kurtarma/geri yükleme: `tests/karar_kurtar_test.py`; otomatik mod: bant sınırları, kapalıyken sıfır fark, açıkken silme yok, kapı — `tests/otomatik_mod_test.py`; içe aktarma, ad regresyonu, kapı, uçtan uca, temiz klon: içe aktarılan yerel modüller git'te mi, karakterizasyon: büyük modüllerin dış adları/imzaları/örnek çıktıları, altın `tests/veri/karakter_altin.json`, bilerek yenileme `--yaz`); fikstür `tests/veri/` |
| `web/` | izlenir | Web uygulamasının statik dosyaları |
| `docs/` | izlenir | Belgeler |

`_` önekli klasörlerin çoğu git dışı yerel veri/önbellek demektir, ama kural tutarlı değildir (`_canli/yildirim_v2`
izlenir; `weights/`, `runs/`, `deneme/` öneksiz ama git dışı). Adlar kodda sabit yazıldığı için değiştirilmedi.

## Kökteki veri dosyaları
`mapillary_envanter.sqlite` (`canli_hat`, `isletme_hat`, `canli_zenginlestir` okur), `isletme_envanteri.*`,
`tabela_envanteri.*`, `mapillary_*.{xlsx,geojson}`, `isletmeler.geojson` (eski türetilmiş çıktılar, git dışı),
`akaryakit_markalari.json`, `banka_markalari.json`, `urun_marka.json` (kural sözlükleri), `requirements*.txt`, `pg.cmd`.
