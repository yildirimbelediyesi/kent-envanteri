# Yıldırım Kent Envanteri

## Proje Ne Yapıyor?
Sokak fotoğraflarından (Mapillary) dükkân tabelalarını, çöp kovalarını ve ATM'leri otomatik tespit eder, konumlandırır ve haritada gösterir.

## Neden Bu Proje?
Bir ilçenin dükkân ve kent donatısı envanterini elle çıkarmak aylar sürer, pahalıdır ve insan hatasına açıktır (aynı dükkânın iki kez sayılması, gözden kaçanlar, farklı kişilerin farklı yazması). Bu sistem aynı işi sokak fotoğraflarından otomatik yapar, her kaydın **kaynağını ve güvenini** işaretler, şüpheli kayıtları ayrı kuyruğa alır ve çıktıyı yayımlamadan önce sayı/bütünlük denetiminden geçirir.

## Sistem Mimarisi (Akış)
```
Mapillary 360° görüntüler
   → SAM 3 (tabela ve kova adayları)
   → Qwen 8B (tabela adını okur)
   → Kural motoru + Qwen 30B (tür)
   → Haiku (yalnız hâlâ belirsiz kalanlar)
   → Çıktı kapısı → PostGIS → Web haritası
```
1. **Mapillary:** Sokak fotoğrafları (konum ve çekim bilgisiyle) indirilir; 360° görüntüler düz karelere ayrılır.
2. **SAM 3:** Karelerde tabela ve çöp kovası adaylarını bulur; çok kareden görülen nesnelerin konumu üçgenlenir.
3. **Qwen 8B:** Tabela kırpıntısındaki yazıyı (dükkân adını) okur.
4. **Kural + Qwen 30B:** Önce ad ve marka kuralları türü belirler. Kural çözemezse Qwen 30B iki soruyla (metin ve cephe) tür önerir. Kova hattında Qwen "bu kova mı?" sorusunu yanıtlar, DINOv2 mükerrerleri birleştirir, Mapillary'nin kendi kova tespitiyle 8 m eşleşmesi güven bandını (Yüksek/Orta/Düşük) belirler.
5. **Haiku (harici API):** Yalnız hâlâ belirsiz kalan dükkân türleri ve "Orta" kovalar için üçüncü görüş verir. Hazır Haiku sinyallerinin okunması varsayılan açıktır; yeni Haiku çağrısı ise açık bayrak, anahtar, onay ve bütçe tavanı ister.
6. **Çıktı kapısı:** Yayımlamadan önce sayı koruması ve ek kayıt bütünlüğü denetimi yapar; kapı kapalıysa önceki çıktı dokunulmadan kalır.
7. **PostGIS:** Doğrulanmış envanterin tek kaynağıdır; Excel, GeoPackage ve GeoJSON çıktıları da buradan üretilir.
8. **Web haritası:** Tek liste halinde gösterir. Her kayıtta güven bandı ve kaynak etiketi ("Claude teyitli" ya da "Otomatik") görünür.

## Kullanılan Teknolojiler
| Teknoloji | Ne işe yarar |
|---|---|
| Mapillary | Sokak fotoğrafı kaynağı (konumlu, 360° dahil). |
| SAM 3 | Fotoğraflarda tabela ve kova adaylarını bulur. |
| Qwen3-VL 8B (Ollama) | Tabelanın yazısını okur. |
| Qwen3-VL 30B (Ollama) | Kuralın çözemediği türleri ve kova doğrulamasını görüntüden yanıtlar. |
| DINOv2 | Aynı kovanın farklı karelerdeki görüntülerini benzerlikle birleştirir. |
| Haiku API (Anthropic) | Belirsiz kayıtlar için üçüncü, harici görüş verir. |
| PostgreSQL + PostGIS | Doğrulanmış envanteri ve konumları saklar. |
| FastAPI | Web arayüzünün ve veri uçlarının sunucusu. |
| Leaflet | Tarayıcıda interaktif harita. |
| Excel / GeoJSON / GeoPackage | Belediye ve GIS kullanımı için dışa aktarım biçimleri. |

## Kurulum
Gereksinimler: Python 3.12, PostgreSQL + PostGIS, Ollama (yerel; Qwen modelleri için). Görüntü modelleri (SAM 3, DINOv2) için GPU önerilir.
```
python -m pip install -r requirements.txt        # çekirdek hat + web + testler
python -m pip install -r requirements-ml.txt     # yalnız model çalıştıracaksanız
copy .env.example .env                           # sonra kendi anahtarlarınızı yazın (.env git'e girmez)
```
- `.env` içinde ihtiyaç duyulan anahtarlar (Mapillary, isteğe bağlı Haiku, isteğe bağlı Yakın API) boş şablon olarak `.env.example`'dadır. Gerçek değerleri depoya koymayın.
- PostGIS yoksa çıktı hattı dosya çıktısıyla (`--dosya`) çalışır.
- Ollama modelleri ve ortak sunucu kuralları: `model_ayar.py`.

## Çalıştırma
Komutlar proje kök klasöründe, `PYTHONIOENCODING=utf-8` ile çalıştırılır.
```
python envanter.py                 # tüm hat: sınır → SAM 3 → okuma → tür → kova → denetim → çıktı
python envanter.py --adim=denetim  # yalnız denetim + çıktı
python web_app.py                  # web haritası: http://localhost:8000
python tests/hepsi.py              # tüm testler (16 modül)
```
Bakım, hata sınıfları ve ayrıntılı işleyiş: [docs/BAKIM.md](docs/BAKIM.md).

## Proje Yapısı
| Yol | İçerik |
|---|---|
| `envanter.py`, `envanter_cikti.py`, `cikti_kapisi.py` | Ana hat, çıktı üretimi ve çıktı kapısı |
| `dukkan_*.py`, `isletme_*.py`, `tur_cephe.py` | Dükkân hattı: ad okuma, tür kuralları, tür modeli |
| `kova_*.py` | Kova hattı: doğrulama, birleştirme, güven bandı |
| `haiku_sinyal.py`, `model_ayar.py` | Haiku üçüncü sinyali; tek model ayar noktası |
| `otomatik_mod.py` | Claude/insan teyidi olmadan çalışan otomatik mod |
| `ruhsat_kiyas.py` | Ruhsat kıyaslama çekirdeği (sentetik aşama; gerçek veri bekliyor) |
| `postgis_aktar.py`, `postgis_migrate.py` | PostGIS aktarımı ve şema göçleri |
| `web_app.py`, `web/` | Web sunucusu ve arayüz (HTML/JS/CSS) |
| `tests/` | Testler; hepsi `tests/hepsi.py` ile |
| `docs/` | `DIZIN.md` (dosya haritası), `BAKIM.md` (bakım kılavuzu) |
| `_canli/` | İlçe çalışma verisi (yerel; git'e girmez) |

Her dosyanın rolü için: [docs/DIZIN.md](docs/DIZIN.md).

## Bilinen Sınırlar
- **Doğruluk ölçümü küçük örnekli.** Güven bantlarının (özellikle "Orta") doğruluğu kapsamlı ölçülmedi; kova ve tür doğruluğu küçük etiketli örneklerle kontrol edildi.
- **Otomatik modda teyit yok.** Yeni veride Claude/insan göz kontrolü yoktur; bu kayıtlar web'de "Otomatik" etiketlidir.
- **Haiku bütçesi neredeyse dolu.** Yeni Haiku çağrısı için tavanın yükseltilmesi gerekir.
- **Yedekler düzenli değil.** Otomatik, zamanlanmış yedekleme ve geri yükleme provası yok.
- **Performans ölçülmedi.** Büyük ilçe ölçeğinde süre ve kaynak kullanımı ölçülmedi.
- **Ruhsat kıyaslaması bekliyor.** Kıyaslama çekirdeği yalnız sentetik veriyle sınandı; gerçek ruhsat verisi için Yakın API yetkisi bekleniyor.
- **Tek ilçe.** Sistem Yıldırım (Bursa) için ayarlandı; başka ilçe için ayar ve doğrulama gerekir.

## Lisans
Belediye içi kullanım. Ticari değildir.
