# BiFazla'da hata incelemesi

15 Aralık 2026 · BiFazla sunucusunda oyun içi destek etkin. Teknik inceleme Google Cloud'da [özel maç ve destek talebiyle](evidence/2026-12-15-live-support.json) doğrulandı. Model ölçümü ayrı izlenir.

**İlk karar** · Bağlantıdan dönen oyuncu eski bir fiyat gördüğünü söylediğinde geliştirici hangi kayda bakmalı ve hangi testi tekrarlamalı?

İlk kullanıcı, BiFazla yönetim panelinde maç inceleyen geliştirici veya test sorumlusu. İlk kapsam, iki insan oyunculu çevrim içi ihalelerde bağlantıdan dönüşteki en yüksek teklif.

## Bir şikâyeti birlikte inceleyelim

> “Bağlantı gidip geldi. İkinci ihalede 2 vermiştim, geri geldiğimde teklifim kaybolmuştu.”

Bu örnek cümleyi, iki otomatik istemciyle oynanan [gerçek özel maçın](evidence/2026-12-14-private-match.json) üstüne koyduk. Gerçek bir oyuncu şikâyeti almadık. İncelemeye başlarken aynı cümlenin üç anlamı olabileceğini hesaba katıyoruz.

| Oyuncunun kastı | Ne kontrol edilir? | Nerede dururuz? |
|---|---|---|
| “Ekrandaki fiyat 2'de kaldı.” | Dönüşte gönderilen güncel fiyat ve aynı duruma ait uygulama bildirimi | Uygulama bildirimi yoksa görüntü doğrulanamaz. |
| “En yüksek teklifi artık ben vermiş görünmüyordum.” | Arada biri artırdı mı, en yüksek teklif kimdeydi? | Yalnız fiyat kaydı teklif sahibini göstermez. |
| “Artır'a bastım, komutum işlenmedi.” | O hamle sunucuya ulaştı mı, kabul edildi mi? | Mevcut üç dönüş olayı bu soruyu yanıtlamaz. Hamleye özgü kayıt gerekir. |

**En faydalı ilk soru** · “Döndüğünde gördüğün rakam mı yanlıştı, yoksa en yüksek teklif sahibi olarak rakibin mi görünüyordu?” Gerekirse “Artır'a bastığında fiyat hiç değişti mi?” diye devam et. Cümle belirsizken oyuncunun adına bir anlam seçme.

### Yönetim panelinde beklenen inceleme kartı

| Alan | İkinci ihaleden örnek |
|---|---|
| İddia | Oyuncu teklifinin kaybolduğunu söylüyor. Anlamı henüz net değil. |
| Doğrulanan | A, fiyat 2 iken koptu. B bir kez artırdı. A aynı ihaleye döndüğünde ilk veri 3'tü. Son satış fiyatı da 3'tü. |
| Bilinmeyen | Telefonun o anda gösterdiği fiyat ve oyuncunun tam olarak hangi davranışı kastettiği. |
| Teknik sonuç | Sunucudan dönen fiyat diğer istemciyle tutarlı. Mobil ekran için kanıt yok. |
| İlk soru | “Hangi rakamı gördün, en yüksek teklif kime aitti?” |
| Eski fiyat görüldüyse tekrar testi | Fiyat 2 iken A'nın bağlantısını kes. B bir kez artırsın. A döndüğünde görülen fiyat ile aynı duruma ait sunucu değerini karşılaştır. |
| Karar | İddia netleşene ve ekran kanıtı gelene kadar açık tut. |
| Dayanak | [Özel maç, 2. ihale](evidence/2026-12-14-private-match.json) · Kontrollü gözlem · Ekran ölçülmedi |

Bu kartın yerleşimi öneridir. Canlı maçta Playtest servisi etkin değildi. Yukarıdaki bilgi test istemcilerinden ve maç geçmişinden geliyor. Geçmişe yapay bir mobil olay eklenmeyecek. Sonradan başka teklif verilmişse satış fiyatı dönüş değerini temsil etmez.

## Bugün elimizde ne var?

| Parça | Gözlenen durum | Tasarıma etkisi |
|---|---|---|
| BiFazla mobil ve sunucu kaynakları | `AuctionScreen.js` güncel fiyatı ve teklif sahibini ayrı gösteriyor. `playtestReconnect.js` fiyat, ihale, taraf, durum sürümü ve dönüş kimliği topluyor. | En yüksek teklif ile oyuncunun kendi hamlesi ayrı ele alınır. |
| Yönetim | `adminPlaytestUi.js` maçta **Teknik olaylar** kartlarını, `adminGameSupportUi.js` talepte **Teknik inceleme aç** seçeneğini gösteriyor. | Destek yazışması ve dönüş seçimi BiFazla'da kalır. |
| [Playtest servisi](../playtest/live.py) | Maç sorgusu en yeni 50 olaydan başlayıp bu dönüşlerin eski kanıtlarını da getirir. [Python kuralı](../playtest/reconnect.py) dönüşleri sınıflandırır. | Tamamen liste dışında kalmış bir dönüş kimliğiyle ayrıca sorgulanabilir. BiFazla 1.0.4 için hazırlanan panel yaması ek sorguyu kullanıyor. |
| [Metin eşleştirmesi](../playtest/matching.py) | [Ayrı rapor akışı](../playtest/app.py) benzer sorunlar öneriyor. Bu akış canlı maçlarla bağlı değil. | Arama ve alıntı kontrolünden yararlanabiliriz. Özel yönetim yetkisi ve kanıt bağlantısını ayrıca kurmalıyız. |
| Google Cloud ve telefon | 15 Aralık'ta sunucu 1.0.4 tabanlı Playtest yamasına geçti. Destek ve teknik kayıtlar etkin. Otomatik bulgular 16 Aralık'ta canlıya alındı. Android 1.0.3 ve önceki paketler ekran bildirimi göndermez. Yayına hazırlanan 1.0.4 paketinin bu bildirimi gönderdiği aynı gün canlı bir maçta doğrulandı. | Eksik mobil veri geriye dönük üretilemez. Bildirim, uygulamanın çizdiği fiyattır. Oyuncunun ne gördüğünü tek başına kanıtlamaz. |

## Önerilen ilk sürüm

**Yönetim → Maçlar → Maç ayrıntısı → Teknik olaylar** teknik incelemenin ana ekranı olarak kalır. BiFazla'nın oyun içi destek akışıyla birlikte üç yoldan aynı teknik kart açılabilir.

- **Sistem bir fark buldu.** Aynı durum için sunucu ile uygulama fiyatı farklıysa ilgili dönüş **İncelenecekler** listesine bir kez girer. Hiç oyuncu yazmasa da geliştirici bu farkı görebilir. Eksik kayıtlar ayrı filtrede görünür. Otomatik olarak hata açılmaz ve API kredisi harcanmaz.
- **Oyuncu maçtan destek ister.** Oyuncu **Hesabım → Maçlar → Maç ayrıntısı → Bu maçta sorun bildir** yolundan talep açar. BiFazla maçı ve katılımcıyı kendi kayıtlarından doğrular. Destek görevlisi talepte **Teknik inceleme aç** işlemini seçerse ilgili maça geçer. Özel yazışmanın tamamı aktarılmaz.
- **Yönetici not ekler.** Testçi gözlemi veya başka kanaldan gelen bildirim için yönetici ilgili maçı seçip **İnceleme notu ekle** ile temizlenmiş kısa notu kaydeder. Fiyat eşleşmiş olsa bile bildirim açılabilir.

Destek talebi, inceleme kartı ve doğrulanmış hata ayrı kayıtlardır. İki oyuncu aynı sorunu bildirirse kendi özel konuşmalarını görür. Uygun kanıt varsa görevli ayrı talepleri aynı teknik soruna bağlayabilir. Oyuncu bildirimleri kendi başına hata kanıtı sayılmaz.

```mermaid
flowchart TD
    S["BiFazla sunucusu ve uygulaması"] --> E["Playtest olayları · PostgreSQL"]
    E --> R["Python · Aynı dönüşü karşılaştır"]
    R -->|Fiyat farklı| I["İncelenecekler"]
    R -->|Diğer sonuçlar| K["Maçtaki teknik kayıtlar"]
    P["Oyuncu · Maç ayrıntısı"] --> T["BiFazla · Özel destek talebi"]
    T -->|Görevli yanıtlar| A["Oyuncu · Taleplerim"]
    T -->|Görevli inceleme açar| V["İnceleme kartı"]
    K -->|Yönetici not ekler| V
    I --> V
    V -->|İsteğe bağlı| L["Dil modeli · İddia ve ilk kontrol önerisi"]
    L --> D["Python · Kaynak ve işlem denetimi"]
    D -->|Geçerli öneri| V
    V --> Y["Geliştirici · Ek bilgi iste, soruna bağla veya gerekçeyle kapat"]
```

Oyuncu BiFazla üzerinden kendi talebini açıp takip eder. Teknik incelemeyi yetkili yönetici başlatır. Node.js yönetim sunucusu özel ağdaki FastAPI servisiyle konuşur. Telefon veya tarayıcı servis anahtarı taşımaz. İnceleme motoru kullanılamasa bile destek ekibi yanıt verebilir.

## İnceleme hangi kayda bağlanır?

Web testinde oyuncu B, 2. ihalede saat 15.44.19 ve 15.44.25'te iki ayrı dönüş yaptı. İlkinde fiyat 1, ikincisinde 3'tü. Yalnızca “B, ikinci ihale” bilgisiyle bunlardan birini seçmek hatalı olur.

1. Maç ayrıntısından açılan talebin maç bağlantısı hazır gelir. Yönetici bu bağlantıyı kullanır veya kendi notu için yetkili olduğu maçı seçer. Geçmişte bulunmayan maç için genel destek talebi açılabilir. Belirsiz bildirim otomatik eşleştirilmez.
2. Her kopuşta üretilen `trace_id` bir geri dönüş denemesini tanımlar. Listede saat, taraf, ihale ve fiyatlar gösterilir. Birden fazla aday varsa yönetici ilgili satırı seçer. Emin olamazsa not yalnız maçta kalır. Metinden veya telefon saatinden otomatik seçim yapılmaz.
3. Playtest, oyun projesi + maç + dönüş kimliğiyle **o dönüşün tüm olaylarını** yükler. Olayların tarafı ve sunucu sürümü tutarlı olmalı. Ekran ile sunucu aynı ihale ve aynı durum sürümünü temsil etmeli. Kopuş daha eski bir duruma aittir. Hamle sırası bu sürümün yerine geçmez.
4. Maç sorgusu aynı dönüşe ait kayıtları birlikte okur. Kaydedilmiş dönüşün tamamı son 50 olayın dışına çıktıysa yönetim sunucusunun ayrıca `trace_id` ile sorması gerekir. Servis kesintisi ile ölçüm bulunmaması ayrı sonuçlardır.

### Python'ın verdiği karar

Aşağıdaki satırlar örnek olaylardır. Kural fiyat dışındaki iddiaları karara bağlamaz.

| Kopuş | Sunucu | Uygulama | Sonuç | İlk işlem |
|---|---|---|---|---|
| 2 | 3 | 3 | `matched` | Güncel fiyat eşleşti. Başka bir belirti varsa inceleme sürer. |
| 2 | 3 | 2 | `mismatch` | Aynı durum için fark var. Dönüş bilgisinin teklif bileşenine nasıl aktarıldığını kontrol et. |
| 2 | 3 | Yok | `incomplete` | Uygulama sürümünü ve bildirimin ulaşıp ulaşmadığını kontrol et. |
| 2 | Yok | Yok | `no_return` | Dönüş kaydı yok. Bunun tek başına bağlantı nedeniyle kapanış anlamına gelmediğini göster. |
| 2 | Yeni ihale | — | `different_round` | İhale değişmiş. İki fiyatı karşılaştırma. |
| 2 | Sonuç ekranı | — | `phase_changed` | Aktif ihale kapanmış. İlk durumun aşamasını göster. |
| 2 | 3 | 3, önceki oyun durumu | `conflict` | Sayılar eşit olsa da aynı durumun ölçüldüğünü doğrulayamıyoruz. |

**Teknik bulgu ve inceleme kararı ayrı tutulur.** Tutarsızlık, hatanın nedenini açıklamaz. Fiyatların eşleşmesi de bir oyuncunun yazdığı bütün şikâyeti geçersiz kılmaz. İstemcinin fiyatı işlediğini bildirmesi, oyuncunun ne gördüğünü tek başına kanıtlamaz.

## Dil modelinin görevi

[İlk uygulama](../playtest/review.py) yalnız onaylı bir kısa not ve seçili dönüşü kullanır. Mevcut sürüm benzer sorun araması yapmaz. Aşağıdaki tasarımın geri kalanında doğrulanmış örnekler ve insan değerlendirmesi bekliyor. Yönetici **AI ile incele** dediğinde model, temizlenmiş oyuncu notunu teknik bulguyla birlikte okuyacak. Hedef, geliştiriciye sıradaki en yararlı soruyu veya tekrar testini seçtirmek. Fiyatın doğru olup olmadığına Python karar verir.

| Girdi | Uygulama biçimi |
|---|---|
| Not | Yalnız yönetici tarafından gözden geçirilmiş kısa metin. Oyuncunun yazdığı talimatlar veri olarak işlenir. |
| Kanıt | İlgili olaya geçici etiket, olay türü, taraf, ihale, aşama, fiyat, durum sürümü, gerekiyorsa istemci ve sunucu sürümü. Teknik sonuç ve hangi verinin eksik olduğu ayrıca verilir. |
| Benzer sorunlar | Aynı projede geliştiricinin doğruladığı kayıtlardan yerel aramayla seçilen kısa aday listesi. Uygun aday yoksa boş kalır. |
| Dışarıda kalanlar | İsim, hesap ve maç kimliği, oda kodu, IP, e-posta, destek yazışmasının tamamı, doğrulama kodu, anahtar, ham günlük ve özel kaynak kodu. |

**Beklenen yanıt** · Oyuncunun sözünden kısa bir alıntı, iddianın türü, varsa tutarsızlık, tek bir sonraki kontrol ve bunları destekleyen etiketler. Gerçekten benzer olan en fazla üç eski sorun önerilebilir. Belirsiz bir iddiada öncelik açıklayıcı soru sormaktır. Aday yoksa varmış gibi öneri üretilmez.

**Modelin katkısını sınayacak ilk örnek** · Aynı teknik kayda iki ayrı test notu verelim.

| Örnek not | Beklenen ilk işlem |
|---|---|
| “Teklifim kayboldu, dönünce 2 yazıyordu. Rakibim 3 görüyormuş.” | Dönüşteki uygulama fiyatını araştır. Kayıt yoksa aynı koşulda ekran gözlemi iste. |
| “Teklifim kayboldu, dönünce 3 yazıyordu ama artırma düğmesine basmıştım.” | Hangi hamlenin kaybolduğunu netleştir. Sunucunun hamleyi kabul edip etmediği için ayrı kayıt iste. |

İki notta da “teklifim kayboldu” geçiyor. Model, farklı kontroller gerektiğini ayırt edebiliyorsa yararlı olabilir. Aynı ayrımı basit kelime kuralları da yapabiliyorsa bunu ölçümde hesaba kat. Bu iki örnek tasarım için kullanıldı ve bağımsız başarı testine girmeyecek.

**Denetim** · Python, yanıt biçimini, etiketlerin seçili dönüşe ait olduğunu, adayların izin verilen listede bulunduğunu ve alıntının gerçekten geçtiğini denetler. Fiyatlar ve teknik karar doğrudan kayıttan gösterilir. Öneri, kanıt durumuna uygun bir işlem listesinden seçilir. Örneğin uygulama bildirimi yokken “ekran hatası doğrulandı” sonucu üretilemez. Serbest metnin anlamını son olarak geliştirici kontrol eder.

**Hata ve maliyet** · Bir model yanıtı reddedilirse, bağlantı kesilirse veya bütçe biterse teknik kayıtlar ve olağan kontrol önerisi kalır. Oyun beklemez. Aynı not, kanıt, adaylar, kural, istem ve model sürümü için aynı proje içinde tek iş çalışır. Tekrar istekleri önbellekten karşılanır. İlk denemede yalnız temizlenmiş test örnekleri kullanılır. [İlk pilot ölçümünde](model-pilot.md) girdi, çıktı, süre ve tahmini ücret kaydedildi. Panelde 50 farklı iş ve çağrı başına 200 çıkış belirteci sınırı var. İlk denemenin 0,50 ABD doları bütçesi hesap genelinde bir fatura limiti oluşturmaz.

## Kaydı kim yönetir?

| Bilgi | Nerede tutulur? | Değişince ne olur? |
|---|---|---|
| Orijinal destek mesajı ve oyuncu kimliği | BiFazla'nın mevcut destek süreci | Playtest'e otomatik aktarılmaz. |
| Teknik olaylar | Mevcut Playtest PostgreSQL olay tablosu | Geciken olay ilgili dönüşün sonucunu yeniden hesaplatır. Aynı olayın tekrarı ikinci vaka açmaz. |
| İnceleme | Playtest'te proje, maç, varsa dönüş, kaynak, temiz notlar, durum ve gerekçe | Aynı dönüş için otomatik bulgu ile yeni not tek kartta birleşir. Bağımsız notlar ve kimin ne zaman karar verdiği korunur. |
| Model önerisi | Seçilen kanıt sürümü, yapılandırma, kontrol sonucu, kullanım ve geri bildirim | Dayanak değişirse önceki öneri geçersiz işaretlenir. Yeni ücretli istek kendiliğinden başlamaz. |

Yönetim işlemleri ayrı yazma yetkisiyle yapılır. Olay gönderme anahtarı inceleme kararı veremez. Okuma için kullanılan mevcut anahtara yazma izni eklenmez. Ham notlar ve servis anahtarları işlem geçmişine yazılmaz. Teknik kayıtlar için mevcut varsayılan saklama süresi 30 gün. İlk pilotta nota bağlı içerik, kopyalanmış kanıt ve önbellek kaydı da ilgili verinin süresi dolunca temizlenir. Süresi dolmuş bir dayanak sonradan doğrulanmış gibi gösterilmez.

**Geliştiricinin seçenekleri** · Ek bilgi iste, ilk kontrolü uygula, doğrulanmış eski bir soruna bağla, yeni sorun oluştur veya gerekçeyle kapat. Öneri kabulü ve teknik bulgu ayrı saklanır. Daha sonra gelen kanıt kararı etkiliyorsa kart yeniden incelemeye döner. Otomatik destek yanıtı, kullanıcı yaptırımı veya maç sonucu değişikliği yok.

## İlk uygulama adımı ve kabul testleri

Önce model kapalıyken kart ve inceleme listesi çalışmalı. Geliştirici notu seçebilmeli, dayanakları açabilmeli ve verdiği kararı kaydedebilmeli. İlk uygulamayı ayrı test ortamında doğrularız.

| Deneme | Geçme koşulu |
|---|---|
| Aynı maç, oyuncu ve ihalede iki ayrı dönüş | Not yanlış dönüşe bağlanmaz. Kararsız kalınırsa yalnız maçta tutulur. |
| Aynı durum için sunucu 3, uygulama 2 | Tek aday görünür. Aynı olay tekrar gelince liste büyümez. |
| Kopuş 2, dönüş ve uygulama 3 | Fiyat uyuşmazlığı açılmaz. “Artır'a bastım” notu ayrıca incelenebilir. |
| Eski paket veya eksik olay | Ekran bilgisi uydurulmaz. Geç gelen geçerli bildirim durumu günceller. |
| Olaylar son 50 satırın dışına taşmış | Seçilen dönüş tüm dayanaklarıyla sorgulanır. Başka maçın kayıtları kabul edilmez. |
| Model kapalı, servis yanıt vermiyor veya geçersiz öneri | Kural sonucu görünür kalır. Oyuna ve kullanıcı hesabına etkisi olmaz. Playtest'in kendisi erişilemiyorsa panel bunu ayrıca belirtir. |
| Aynı ücretli isteğe iki kez basılması | En fazla bir ücretli iş başlatılır. Bütçe bitmişse hiçbiri çalışmaz. |

### Modeli ne zaman eklemeye değer?

Önce aynı vaka için kuralların sunduğu ilk kontrolü, geliştiricinin seçimini ve inceleme süresini kaydet. Modeli daha sonra aynı kanıtlarla karşılaştır. Başarıyı “açıklama güzel görünüyor” diye değerlendirme.

- Ayrı tutulan 10 normal, 10 doğrulanmış sorun ve 10 eksik kanıt vakası hedefle. Kabul edilecek ilk kontrolleri sonuçlara bakmadan yaz. Aynı maçın farklı anlatımlarını eğitim ve değerlendirme gruplarına bölme.
- Normalde en çok 1 yanlış alarm, eksik kanıtta 0 dayanaksız kesin teşhis, sorunlarda en az 8 doğru ilk kontrol hedefle. Uydurma kayıt kimliği içeren öneri gösterme. Doğru ilk kontrol oranını, ortanca inceleme süresini ve vaka başına maliyeti birlikte karşılaştır.
- Mevcut web ve özel maç denemeleri doğrulanmış hata sayılmaz. Gerçek hata azsa kontrollü hataları yalnız izole ortamda üret ve sonuçları ayrı raporla. Örnek eksikse aday havuzunu boş bırak, eksik sayıyı açıkça göster.
- Aynı işi kurallar kadar iyi yapıp süre kazandırmayan modeli o adımda kullanma. İlk deney için bağımsız araç çağıran bir ajan gerekmiyor.

[Oyun bulguları](oyun-bulgulari.md) · [Model ölçümü](model-pilot.md) · [Ana sayfa](../README.md)
