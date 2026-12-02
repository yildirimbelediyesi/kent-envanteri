# Haiku doğruluk ölçümü — altın set (2026-12-02)

Yöntem: Haiku'nun 16 sıkı kabulü, altın setteki **insan etiketleriyle** (Claude kararı değil) `kirp|ad` anahtarı üzerinden karşılaştırıldı (`haiku_olcum.altin_dukkan`: yalnız tek dükkânlı, `durum=dukkan` etiketler). **Yeni Haiku isteği atılmadı** (`haiku_olcum.py` gerçek modu zaten sorulmuş 17 kaydı yeniden sorardı; mevcut sinyal dosyasından hesaplandı). Kuru plan: hedef 81/1547, altın tek-dükkân etiket 194/294.

## Sonuç
| Ölçü | Değer |
|---|---|
| Haiku kabulü | 16 |
| Altın setle eşleşen kabul | **3** (diğer 13'ün insan etiketi YOK) |
| Doğru / yanlış | **3 / 0** (oto_servis ✓, firin_pastane ✓, giyim ✓; güven 0,7–0,85) |
| Precision (eşleşen) | 3/3 = %100; **Wilson %95 GA: 0,44 – 1,00** |
| Sinyal ∩ altın küme | 17 dükkân; 3 kabul, 14 belirsiz (kapsam %18) |

**Yorum (ölçülmeyeni kanıt diye sunmuyorum):** n=3. GA'nın alt sınırı 0,44, yani gerçek doğruluk %70'in altında da olabilir; bu ölçüm doğruluğu **kanıtlamaz**, yanlış çıktığını da göstermez. 16 kabulün 13'ü hiç doğrulanmadı. "%100" yalnız 3 kayıtlık örnek içindir; Haiku'nun geneli için ölçüt değildir.

## Karar kuralı (kullanıcı kuralı) uygulaması
Kural: doğruluk ≥%70 ya da altın set n'i küçükse "kabul edilebilir" → entegrasyon. n=3 küçük; nokta tahmini %100 ve eşleşen 0 yanlış var. Kullanıcı kuralı gereği **"koşullu kabul edilebilir" (kanıt değil)** dendi ve entegrasyona geçildi. Gerekçe: etiket "düşük güven, harici API" olarak işaretli, yalnız 16 dükkâna dokunuyor, türev çıktılar HAIKU_ACIK olmadan yeniden üretilerek eski hâle döndürülebilir (bu geri dönüş denenmedi; kaynak dosyalar değişmediği için beklenen davranış).

## Sınırlar
Altın set eşlemesi eksik (294 etiketten 194 tek-dükkân, 81'lik Haiku kümesiyle yalnız 17 kesişim); küçük n; etiket kökeni doğrulanmadı; kabul edilmeyen 65 kayıt ("belirsiz") bu ölçüme girmedi. Daha sağlam ölçüm için hedef kümeden ≥30 kayda insan etiketi gerekir.
