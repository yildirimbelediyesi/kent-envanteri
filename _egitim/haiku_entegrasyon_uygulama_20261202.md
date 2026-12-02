# Haiku entegrasyonu — uygulama raporu (2026-12-02)

Tasarım: `_egitim/haiku_entegrasyon_tasarim_20261202.md`. Bu görevde **gerçek Haiku isteği 0**, ortak Ollama'ya istek 0. Anahtar kullanıcıdan gelecek (`.env` → `HAIKU_API_KEY`); kullanıcının hesabından/başka kaynaktan alınmaz, yazdırılmaz, rapora konmaz.

## "Sıfır Claude" durumu
Haiku bir Claude modelidir. **Canlı zincirde açıldığı anda "sıfır Claude" iddiası GEÇERSİZdir.** Varsayılan KAPALI (`HAIKU_ACIK=1` + `--haiku --gercek` + anahtar gerekir); kapalıyken çıktı Haiku'suz hatla aynıdır (canlı SHA256 değişmedi). Açıkken kaynak etiketi: **"haiku tahmini (düşük güven, harici API)"** / sinyal dosyasında `harici_api: true`, model `claude-haiku-5-5`.

## K1–K9 (ne yapıldı, test, kabul)
| K | Uygulama | Kanıt |
|---|---|---|
| K1 | Yalnız hedef küme (`haiku_sinyal.hedef_kume`): dükkân = kural kesin değil, göz etiketi yok, 30B tek görüşlü, riskli değil; kova = sınıflandırıcı/Claude kararı yok ve 30B "goremiyorum". Küme dışı kayıt `HedefDisi` ile durur, çağrı yok. | T16; canlı dükkân hedefi **81/1547** (%5,2), kova **0/1121** |
| K2 | Etiket + yukarıdaki not; karar dosyalarına (`claude_tur.json`/`kova_karar.json`) yazılmaz, `karar_deposu` `kaynak` içinde "haiku" geçen girdiyi `KararHatasi` ile reddeder. | T15 |
| K3 | Varsayılan kuru çalıştırma (anahtar okunmaz, istemci kurulmaz, dosya yazılmaz); `--gercek` olmadan istek yok; anahtar yoksa tek satır "Haiku devre dışı (anahtar yok)". `anthropic.Anthropic(api_key=…)` açık verilir, `ANTHROPIC_API_KEY`'e düşülmez, `ANTHROPIC_BASE_URL` tanımlıysa istemci kurulmaz. `anthropic` paketi kurulu değil; içe aktarma tembel. | T1, T2, T18 |
| K4 | `haiku_olcum.py` (altın set + kova, kuru çalıştırma varsayılan, Wilson GA, 500K sayacı). **Çalıştırılmadı** (yalnız kuru plan + sahte test). | t_olcum |
| K5 | Güven ≥ 0.6, iki istemde de, aynı tür; 30B birleşme kuralı (H ∈ S, S'de farklı tür yok). | T3, T4 |
| K6 | 200 istek/çalıştırma, 600 birikimli, %25 oran: aşılırsa iş hiç başlamaz; > 30 istek `--haiku-onay`; ≤ 2 eşzamanlı; 5 ardışık hatada durur. | T9, T17, T8 |
| K7 | Claude'suz kova kapsam dışı; canlı kova hedefi 0. | — |
| K8 | 500K sınırı, aşağıda. | K8a–f |
| K9 | Fiyat sabitleri `model_ayar.py`'de, raporlarda "DOĞRULA". | — |

Riskli türler (akaryakıt, banka, tasarruf_finansman, ATM) ve DUKKAN_DEGIL Haiku'ya girmez, 3 katman: gönderme öncesi filtre (T5), şema enum'undan ve istem listesinden çıkarma (T5), sonuç reddi (T3/T5, okuma tarafında da `dukkan_kabul`).

## 500K token sınırı
- Sayaç `haiku_sayac.json` (kümülatif), değer gerçek yanıtın `usage.input_tokens + output_tokens` alanından okunur (K8a; sahte testte aynı alan simüle edilir).
- Gönderme öncesi rezerv: kullanılan + uçuştaki + istek payı (4 512) 500.000'i aşacaksa istek **atılmaz** (K8d, K8f). %90 (450K) uyarı (K8b). 500K'da DUR + açık mesaj "KULLANICIYA HABER VER" + çıkış kodu 3 (K8c). Sınır, istek tavanlarından önce denetlenir; dolu sayaçla yeni çalıştırma istek atmaz (K8d).
- Not: `kapat` gerçek kullanımı ekler; rezerv payı en kötü durumu kapsadığı için sınır pratikte ≈495K'da durur.

## Test ve kanıtlar
- `tests/haiku_sinyal_test.py`: **64/64**; `tests/hepsi.py`: **16/16** (taban 15/15 + yeni); `model_ayar_test` 28/28 (model adı taraması artık `claude-…` yakalar).
- **Canlı SHA256 aynı:** `_canli` altı 927 dosya, önce/sonra fark 0.
- **Gerçek API isteği 0:** `anthropic` paketi kurulu değil; testlerde sahte modül; `requests.post/get` çağrılırsa test kırılır; kuru çalıştırmada `ma.haiku_anahtar` çağrılmaz (T18); `.env`'de HAIKU/ANTHROPIC satırı yok.
- PostGIS/web açılmadı.

## Tahmin (ölçülmedi, fiyat DOĞRULANMADI)
- Canlı dükkân kuru plan: 81 kayıt = 162 istek ≈ **308.610 jeton ≈ $0,04–0,06**. Kova canlıda 0 hedef.
- Claude'suz kova (407 "goremiyorum") ≈ 1,5 M jeton → 500K'yı AŞAR, parçalanmadan başlamaz; ≈$0,18. Kapsam dışı, ayrı onay.
- 500K sınırı canlı dükkân turuna yeter (≈62%); tamamı bu işe harcanırsa Claude'suz kova için yetmez.

## Kuru çalıştırma doğrulaması (anahtar ve URL .env'de, `--gercek` YOK)
- `python haiku_sinyal.py dukkan` → hedef **81/1547** (%5,2), bekleyen 81, istek 162, tahmini ≈308.610 jeton, ≈$0,056 (fiyat DOĞRULA). İstek atılmadı, anahtar okunmadı, istemci kurulmadı.
- `python haiku_sinyal.py kova` → hedef **0/1121**. Bu hata değil, tanım gereği: canlıdaki 1121 kovanın tamamında Claude göz kararı (`dogru`/`sil`) var ya da 30B kararı açık. "Claude kararı yok" koşulu canlıda hiç kova bırakmıyor. Beklenen ≈407, Claude kararı **yok sayılınca** çıkıyor (259 `sil` + 148 `dogru` içindeki "goremiyorum"); kuru çalıştırma bunu ayrıca basıyor: **407 kova ≈ 614.570 jeton** (kova başına tahmin 1.510). Önceki rapordaki "≈1,5 M" yanlıştı (1.510 jeton/istek ile karıştırılmış); doğrusu ≈615K ve yine 500K'yı AŞAR. Bu senaryo kapsam dışı, ayrı onay.
- Düzeltilen: dükkân hedefi önce 0 çıkıyordu (`bilinmiyor` türü yanlışlıkla "riskli" sayılıyordu); sınıflandırıcı puanı olan kova artık kümeden çıkarılıyor (kova_son ile aynı mantık).
- Testler artık `.env`'deki gerçek anahtarı görmez (boş değer .env'i ezmez); 66/66, `tests/hepsi.py` 16/16, `_canli` SHA256 önce/sonra 927 dosya, fark 0.
- Anahtar sızıntısı: gerçek anahtar değeri için git deposu, test çıktısı, rapor, `*.py`, `tests/*.py`, canlı Haiku dosyaları tarandı: 0 eşleşme.
- `HAIKU_BASE_URL`: `.env`'deki adres `HAIKU_API_KEY` ile birlikte yalnız `--haiku --gercek` yolunda kullanılır; ANTHROPIC_BASE_URL'e düşülmez, https zorunlu.

## Commitler
9e84ba7 model_ayar · c4c4c02 haiku_sinyal · f0d561d envanter_cikti · d5740f3 kova_son · 91334c7 otomatik_mod/karar_deposu/postgis · 298a007 haiku_olcum · f2df8e1 testler · 1487e10 docs/DIZIN

## Kullanıcı kararı bekleyenler
(a) Gerçek ölçüm turu onayı + kabul ölçütü. (b) Canlıya alma (varsayılan kapalı → açık). (c) Claude'suz kova ayrı onay. (d) Fiyat doğrulama. (e) 500K bütçesinin canlı mı Claude'suz mu kullanılacağı. (f) `.env`'e `HAIKU_API_KEY` (siz eklersiniz) ve `anthropic` paketinin kurulumu.

## Bilinen sınırlar
Fiyat/jeton tahmini doğrulanmadı; Haiku doğruluğu ölçülmedi (kanıt yok); yapılandırılmış çıktı (`output_config.format`) Haiku 5.5'te doğrulanmadı; %25 oran eşiği tahmin; altın set eşlemesi eksik (207), n=59 küçük, etiket kökeni doğrulanmadı; `dukkan_tur.adaylar()` eski `kural_karar` kullanıyor (hedef küme `tur_karar` mantığıyla kuruldu).
