# BiFazla · İlk kontrol önerisinin ölçümü

Bir bağlantıdan sonra oyuncu eski fiyatı mı gördü, yoksa bastığı düğmenin çalışmadığını mı söylüyor? İlk incelemede bu iki iddiayı ayırmak gerekiyor. [Python karşılaştırması](../playtest/reconnect.py) fiyat için teknik kararı verir. [İnceleme servisi](../playtest/review.py) bu kararı değiştiremez. Yalnız sonraki kontrolü seçer.

## 15 Aralık 2026 · Üç model, Sol için iki seviye ve iki basit yöntem

[GPT-6.2 Sol · yüksek](evidence/2026-12-15-sol-high-pilot.json) · [GPT-6.2 Sol · orta](evidence/2026-12-15-sol-medium-pilot.json) · [GPT-4.1 mini](evidence/2026-12-15-openai-pilot.json) · [Qwen3](evidence/2026-12-15-qwen-pilot.json) · [Ölçüm kodu](../tools/model_evaluation.py)

**Yüksek seviye, orta seviyede elenen beş önerinin hiçbirini kurtarmadı.** GPT-6.2 Sol, yüksek seviyede 30 sentetik notun tamamında beklenen ilk kontrolü seçti. Ancak 10 yanıtta kaynak listesi boştu. Panelin denetiminden geçen doğru öneri sayısı 24'ten 20'ye düştü. Her ayar yalnız bir kez denendi. Canlı panelin modeli değiştirilmedi.

| Yöntem | Doğru ilk seçim | Reddedilen yanıt | Kullanılabilir doğru öneri | Ortanca süre | Tahmini API ücreti |
|---|---:|---:|---:|---:|---:|
| Kural ve anahtar kelime | 28/30 | — | 28/30 (%93,3) | Ölçülmedi | 0 USD |
| GPT-6.2 Sol · orta | 29/30 | 5 | 24/30 (%80) | 1,97 sn | 0,03922 USD |
| GPT-6.2 Sol · yüksek | 30/30 | 10 | 20/30 (%66,7) | 2,92 sn | 0,08480 USD |
| GPT-4.1 mini | 20/30 | 7 | 17/30 (%56,7) | 0,84 sn | 0,00618 USD |
| Fiyat kuralı | 17/30 | — | 17/30 (%56,7) | Ölçülmedi | 0 USD |
| Qwen3 1.7B | 4/30 | 6 | 4/30 (%13,3) | 9,45 sn | 0 USD |

Her yöntem için payda 30. Kurallar doğrudan bir kontrol seçiyor. Modellerden ayrıca not içinden alıntı ve geçerli teknik kaynaklar isteniyor. Reddedilen yanıtlarda doğru bir işlem seçilmiş olsa bile panelde kullanılabilir puanı verilmiyor. Ücretler yalnız API kullanımını kapsıyor.

### Teknik duruma göre kullanılabilir doğru öneri sayısı

| Teknik durum | Fiyat kuralı | Kural ve anahtar kelime | Qwen3 | GPT-4.1 mini | Sol orta | Sol yüksek |
|---|---:|---:|---:|---:|---:|---:|
| Fiyatlar eşleşti | 4/10 | 9/10 | 3/10 | 3/10 | 7/10 | 5/10 |
| Fiyatlar farklı | 7/10 | 10/10 | 0/10 | 7/10 | 8/10 | 7/10 |
| Ekran bildirimi eksik | 6/10 | 9/10 | 1/10 | 7/10 | 9/10 | 8/10 |

### GPT-6.2 Sol · Yüksek seviye

İki Sol deneyinde isteklerde yalnızca `reasoning.effort` değeri `medium` yerine `high` oldu. [30 örneğin](../tools/triage_cases.json) sırası, teknik olaylar, istem, çıktı şeması, 1.200 belirteç sınırı ve kabul koşulları aynı kaldı. Yüksek seviye raporu ayrıca modelin döndürdüğü olay etiketlerini kaydediyor.

| Örnek | Oyuncunun sorusu | İki seviyenin de seçtiği kontrol | Orta | Yüksek |
|---:|---|---|---|---|
| 2 | Dönüşte yükselt düğmesine basıldı mı? | Hamlenin kabulü | Elendi | Kaynak boş |
| 7 | Sıra geçtiğinde süre ne oldu? | Sıra ve sayaç | Elendi | Kaynak boş |
| 8 | Kart kime verildi? | Kazanan | Elendi | Kaynak boş |
| 19 | Fiyat da değişti ama süre neden sıram gelmeden bitti? | Sıra ve sayaç | Elendi | Kaynak boş |
| 20 | Fiyat da farklıydı ama kart kimin oldu? | Kazanan | Elendi | Kaynak boş |

**Diğer değişiklikler** · 6, 9, 18 ve 24. örneklerde orta seviyenin doğru ve kabul edilen önerileri yüksek seviyede elendi. 29. örnekte orta seviye yanlış bir kontrol önerdi ve bu öneri denetimden geçti. Yüksek seviye doğru biçimde oyuncudan ayrıntı istemeyi seçti, ancak kaynak göstermedi. Böylece yüksek seviyede denetimden geçen 20 önerinin tamamı doğruydu. Orta seviyede geçen 25 önerinin 24'ü doğruydu.

**Boş kaynaklar** · Dört hamle kabulü, iki sıra veya süre, iki kazanan ve iki açıklama isteğinde model `refs: []` döndürdü. [Çıktı şeması](../playtest/review.py) boş listeye izin veriyor. Aynı dosyadaki `validated` işlevi ise en az bir geçerli olay istiyor. Kopma anı ve fiyat kayıtları, örneğin sunucunun bir artırmayı kabul ettiğini tek başına göstermez. 3 ve 4. örneklerde model kopma ve dönüş kayıtlarına atıf yaparak denetimi geçti. Bu atıflar da sıra veya kazanan iddiasını doğrulamıyor.

**Öneri** · Sonraki bağımsız deneyde, oyuncunun sözlerine dayanarak hangi kaydın inceleneceğini önermekle bir olayın gerçekleştiğini doğrulamayı ayrı puanlayalım. Birinci durumda alıntının doğruluğunu ve önerilen kontrolü ölçelim. Teknik bulgu için ilgili olay kaydını zorunlu tutalım. Bu deneyde kabul kuralları değiştirilmedi.

**Süre ve maliyet** · 30 istek toplam 97,51 saniye sürdü. 12.140 giriş ve 6.052 çıkış belirteci kullanıldı. Çıkışın 5.005'i düşünme belirteciydi. En uzun yanıt 475 belirteçti. Önbellekten giriş okunmadı. [Standart tarife](https://developers.openai.com/api/docs/models/gpt-6.2-sol) ile tahmini maliyet 0,08480 USD oldu. Bu deneyde yüksek seviyenin maliyeti ortanın 2,16 katıydı. Ortanca yanıt süresi %48 uzadı.

### GPT-6.2 Sol · Orta seviye

30 örneğin 25'inde öneri gösterilebilir durumdaydı. Beş doğru öneri geçersiz kanıt listesi nedeniyle reddedildi. 2. örnekte düğme ve hamle kabulü, 7 ve 19'da sıra veya sayaç, 8 ve 20'de teklif sahibi veya kazanan soruluyordu. Mevcut olaylar fiyat değişimini ölçüyor. Bu kayıtlar tek başına kimin kazandığını veya düğmeye basıldığını kanıtlayamaz. Test kaydında hata türü tutuldu. Hangi kaynak listesinin boş, tekrar eden veya geçersiz olduğu bu koşudan ayrı ayrı çıkarılamıyor.

29. örnekte oyuncu “Sonra her şey garip oldu, tam anlayamadım.” dedi. Sol ve anahtar kelime yöntemi ekran ölçümünü incelemeyi seçti. Beklenen ilk adım oyuncudan ayrıntı istemekti. Bu, Sol'un yanlış işlem seçtiği tek örnekti.

**Sonradan yapılan hesap** · Sol'un önerisi reddedildiğinde anahtar kelime yöntemini ayrı bir kontrol önerisi olarak kullanmak bu kayıtlarda 29/30 verdi. Bu fikir sonuçlar görüldükten sonra denendi. Bağımsız bir doğrulama sonucu sayılamaz. Geçersiz model dayanakları yine gösterilmemeli.

Dört model denemesinde aynı 30 girdi, istem metni, çıktı şeması ve doğrulayıcı kullanıldı. Sol'un iki seviyesinde de `temperature` gönderilmedi. [Düşünme belirteçleri de çıktı sınırına dahil](https://developers.openai.com/api/docs/guides/reasoning) olduğu için Sol'a 1.200, önceki modellere 200 belirteçlik yanıt sınırı tanındı. Orta seviyenin en uzun yanıtı düşünme dahil 145 belirteçti.

Sol 12.140 giriş ve 1.494 çıkış belirteci kullandı. Çıkıştaki 488 düşünme belirteci ayrıca ücret hesabına eklenmedi. Önbellekten okunan giriş sıfırdı. [Standart fiyat](https://developers.openai.com/api/docs/models/gpt-6.2-sol) üzerinden toplam tahmin 0,03922 USD. 30 isteğin süreleri toplamı 67,11 saniye. GPT-4.1 mini'ye göre yaklaşık 6,35 kat API maliyetine karşılık 7 ek kullanılabilir doğru öneri alındı.

### Önceki iki model

**GPT-4.1 mini** · Model, 20 örnekte beklenen kontrolü seçti. Kanıt doğrulaması sonrası doğru ve gösterilebilir 17 öneri kaldı. 23 öneri gösterilebilir bulundu. Bunların altısı etiketle uyuşmadı. Yedi öneri reddedildi. Dördü boş kaynak listesi sundu, ikisi bulunmayan uygulama bildirimini dayanak gösterdi, biri teknik kararla çelişti. Üç doğru seçim de kanıt yetersizliği yüzünden elendi.

Örneğin 30. notta uygulamadan ekran fiyatı gelmemişti. Model doğru adımı seçti fakat var olmayan ekran kaydını kaynak gösterdi. Böyle bir yanıt kullanıcıya sunulmadı. 18. notta ise fiyat uyuşmazlığı gerçekten vardı. Oyuncu özellikle artırma hamlesinin sayılıp sayılmadığını sorduğu hâlde model fiyatı kontrol etmeyi önerdi. Kaynak doğrulaması bu tür niyet hatalarını yakalamıyor.

30 dış çağrıda 11.780 giriş ve 917 çıkış belirteci kullanıldı. Ortanca süre 0,84 saniyeydi. Tahmini toplam 0,0061792 ABD dolarıdır. Bu hesap [model tarifesindeki](https://developers.openai.com/api/docs/models/gpt-4.1-mini) birim fiyatları kullanır. Hesap bakiyesi veya sağlayıcı faturası okunmadı.

**Qwen3 1.7B** · Model 24 kez ayrıntı istemeyi önerdi. Kalan altı yanıt teknik kanıtla çeliştiği için filtrelendi. Doğrulama yanlış bir iddiayı engelleyebiliyor. Kabul edilen bir önerinin yararlı olduğunu garanti etmiyor. Yerel işlem süresinin ortancası 9,45 saniye oldu. Harici API çağrısı yoktu.

**Karar** · Otomatik işlem veya oyuncuya yanıt kapalı tutulmalı. Yöntemler ve örnekler aynı geliştirme sürecinde hazırlandığı için sonuçlar başka şikâyetlere genellenemez. Yeni değerlendirmede özellikle birden fazla belirti içeren notlar, gerçek destek uzmanı etiketleri ve doğru ilk kontrole kadar geçen süre gerekli.

## Deney düzeni

[30 Türkçe test notu](../tools/triage_cases.json) çalıştırmadan önce yazıldı. 10 eşleşme, 10 kontrollü fiyat farkı, 10 eksik bildirim var. Bu gruplar gerçek müşteri şikâyetlerinden türetilmedi. Aynı teknik koşula sahip farklı notlarla, belirtilen soruya göre seçimin değişip değişmediği inceleniyor. Örnekler ve beklenen ilk kontroller bu geliştirme çalışmasında üretildi. Bağımsız uzman doğrulaması yapılmadı. Üretim başarısını ölçmek için başka bir değerlendiricinin bağımsız olarak etiketlediği gerçek kayıtlar gerekiyor.

- **Teknik kural** eşleşmede açıklama ister, farkta bileşeni, eksik kayıtta ekran bildirimini kontrol eder.
- **Anahtar kelimeler** notta düğme, süre, sıra veya kazanan gibi ifadeler arar. Bulamazsa teknik kuralı kullanır.
- **Model** yalnız filtrelenmiş notu, teknik sonucu ve geçici adlarla sunulmuş kanıtları görür. Beklenen işlem, kimlikler, ham teknik günlük ve özel yazışmalar dışarıda kalır.
- **Doğrulama** kısa alıntının notta bulunmasını, olayların gerçekten var olmasını ve ilk işlemin teknik kararla çelişmemesini denetler. Reddedilen yanıtlar başarı sayılmaz. Her yanıtın reddedilmesi teknik kaydı değiştirmeden öneriyi gizler.

Modelin şu üç soruya verdiği yanıtlar ayrı değerlendirilir. Hangi kontrolü önerdi? Bunu sunmak güvenli mi? Beklenen ilk kontrolle eşleşti mi? Şemaya uyan bir yanıtın doğru olduğu varsayılmaz.

## Tekrarlama

Sol için `PLAYTEST_OPENAI_KEY` yalnız değerlendirme işleminde tanımlanır. Her komut ayrı bir ücretli deney başlatır. Kesinti hâlinde aynı çıktı yolu ve aynı ayarlarla devam etmek tamamlanmış satırları korur. Canlı model seçimi değişmez.

```powershell
python -B -m tools.model_evaluation --backend sol --effort medium --output docs/evidence/sol-medium-repeat.json
python -B -m tools.model_evaluation --backend sol --effort high --output docs/evidence/sol-high-repeat.json
```

Yerel ölçüm [Qwen3 1.7B Q8_0](https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/tree/90862c4b9d2787eaed51d12237eafdfe7c5f6077) ve [llama.cpp b13327](https://github.com/ggml-org/llama.cpp/releases/tag/b13327) ile çalışır. Model ve motor, ürün imajının ve kaynak deposunun dışında tutulur. Geçici sunucu yalnız geri döngü adresinde çalışır. Çalışma bittiğinde kapanır.

```powershell
$models = '..\.playtest-local\models'
python -B -m tools.run_local_evaluation --server "$models\llama-b13327\llama-server.exe" --weights "$models\Qwen3-1.7B-Q8_0.gguf" --output "docs\evidence\qwen-repeat.json"
```

Ayrı bir OpenAI değerlendirmesi için yalnız bu işleme ait ortamda `PLAYTEST_OPENAI_KEY` tanımlanır. Anahtarın kendisini dosyaya, komut satırına veya günlüğe ekleme. `python -B -m tools.model_evaluation --backend openai --output docs/evidence/openai-pilot.json` yeni bir sonuç dosyası gerektirir ve 30 istek yapar. Tekrar çalıştırma yeni bir ücretli deneydir. Bu komut, canlı panelin önbelleğini ve veritabanını kullanmaz.

## Paneldeki sınırlar

Yalnız oturum açmış yönetici, kayda bağlı bir dönüş seçerek kısa notunu onaylayabilir. Teknik kanıtlar yenilenirse veya başka dönüş seçilirse önceki istek reddedilir. Basit iletişim bilgisi filtreleri her kişisel veriyi tanıyamaz. Bu yüzden otomatik olarak destek metni alınmaz. Notun anonim olması yöneticinin kontrolündedir.

[OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) kullanılarak işlem, alıntı ve dayanak listesi istenir. [GPT-4.1 mini](https://developers.openai.com/api/docs/models/gpt-4.1-mini) için sabit sürüm ve bir milyon giriş/çıkış belirteci başına 0,40/1,60 ABD doları üzerinden tahmin kullanılır. Her istekte 200 çıkış belirteci ve 5.000 baytlık istek gövdesi sınırı vardır. Panel projesinde toplam 50 farklı işlemden sonra çağrı durur. Bu sınır sağlayıcı hesabına ait genel harcama limiti değildir.

Aynı teknik kanıt, not, model ve istem için ikinci çağrı yapılmaz. Önbellek alıntı metnini tutmaz. Yalnız seçilen işlem, kaynak etiketleri ve alıntının not içindeki aralığı saklanır. Sağlayıcı hataları ve doğrulama hataları otomatik olarak tekrarlanmaz. Model kapalıyken inceleme, teknik kanıtlar ve destek yanıtı çalışmaya devam eder.
