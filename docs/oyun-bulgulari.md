# BiFazla · Oyun bulguları

**Yönetim → Oyun bulguları** ekranı, oyuncunun destek talebi açmasını beklemeden incelenecek maçları gösterir. Yeni sürümün kurulduğu ortamlarda çalışır. Önceki sürümde kalan maçlar topluca taranmaz.

## Hangi kayıt ne anlama geliyor?

| Bulgu | Koşul | İlk kontrol |
|---|---|---|
| Sunucu ve uygulama farklı teklif bildirdi | Aynı maçta aynı dönüş, taraf, ihale ve durum sürümü için sunucunun teklifi ile uygulama bildirimi farklı. | İstemci sürümünü ve teklif bileşenine gelen değeri karşılaştır. |
| Teklif geriye düştü | Kopuş ve dönüş aynı aktif ihalede. Durum sürümü ilerlemiş, sunucu teklifi düşmüş. | Kabul edilen artırmaları ve dönüş durumunu incele. İhale veya aşama değişirse bu kural işlemez. |
| Kayıtlar çelişiyor | Aynı dönüşte bir olay türü birden fazla kez farklı kimlikle geldi veya taraf, sürüm, sıra ya da ihale bilgileri birbiriyle bağdaşmıyor. | Olayların eşleştirilmesini kontrol et. Sonradan gelen çelişki önceki fiyat bulgusunun yerini alır. |
| Sık kopuş | Aynı maçın aynı tarafı için en az üç ayrı kopuş kimliği var. | Diğer oyuncunun da benzer sorun yaşayıp yaşamadığını kontrol et. Maç ve taraf başına tek kart gösterilir. |
| Bağlantı kaybıyla biten maç | Oyun sunucusu maçın bu nedenle kapandığını bildirdi. | Kapanış ve yeniden bağlanma zamanlarını incele. Normal çıkış veya tek başına geçici kopuş bu bulguyu üretmez. |

Üç kopuş başlangıç için seçilmiş bir eşiktir. [Python kurallarında](../playtest/findings.py) `REPEAT_LIMIT` ile tanımlanır. Bağlantı bulguları ağ veya sunucu arızasının nedenini kanıtlamaz.

**Örnek** · Oyuncu koptuğunda fiyat 2 ise ve rakibi o sırada 3'e yükselttiyse dönüşte 3 görülmesi normaldir. Uygulama aynı durumda 2 bildirirse uyuşmazlık kaydı oluşur. Ekran bildirimi yoksa maç ayrıntısında eksik kayıt görünür. Tek başına eksik kayıt fiyat uyarısı oluşturmaz.

## Yönetici akışı

1. Okunmamışları filtrele. **Teknik kayıtları aç** ile olayları karşılaştır. **Maçı aç** bağlantısı arşivdeki maç ayrıntısına gider. Maç henüz bitmediyse arşiv kaydı hazır olmayabilir.
2. **Okudum** yalnız okunma durumunu değiştirir. Oyuncuya bir mesaj gitmez. Maçın sonucu değişmez.
3. Model etkin bir ortamda öneri istersen kısa ve anonim bir not yaz. Kişisel bilgi içermediğini onayla ve **AI ile incele** düğmesine bas. Model kapalıysa kurallar ve kanıtlar çalışmaya devam eder.

Görünür yönetim sekmesi 30 saniyede bir yakın tarihli okunmamış bulguların sayısını ve en yeni kimliğini ister. 100 ve üzeri kayıtta sayaç 99+ gösterir. Yeni bulgu ilk sayfaya otomatik gelir. Eski bir sayfadaki incelemeyi, açık kanıtları veya taslağı bozmamak için bu durumlarda yalnız yeni kayıt uyarısı gösterilir. Oturum pasiflik süresi arka plan istekleriyle uzatılmaz.

## Teknik sınırlar

- [Olay kabulü](../playtest/live.py) ve bulgu aynı PostgreSQL işlemi içinde yazılır. Aynı maçın eşzamanlı teslimleri sıralanır. Tekrar gelen aynı olay sayılmaz. Kaynaklardan ilki saklama süresini doldurduğunda bulgu da temizlenir.
- Olay geldiğinde yalnız ilgili maçtaki değişen dönüşler ve kopuş yaşayan taraf sorgulanır. Yönetici ekranının açık kalması gerekmez. Arka planda model çağrısı veya sürekli maç taraması yoktur. Veritabanı ve sunucu kaynakları kullanılır.
- Kimlik doğrulamalı sorgular `GET /v1/findings/summary` ve `GET /v1/findings` üzerinden gider. Liste 20 kayıt döndürür. Daha eski kayıtlar için `before` ve filtre için `unread=true` kullanılabilir. Yönetici işlemleri `POST /v1/findings/{id}/read` ve `POST /v1/findings/{id}/analysis` şeklindedir.
- [İsteğe bağlı model](../playtest/review.py) yalnız onaylı not, bulgu türü ve seçili ölçümleri alır. Kayıt kimlikleri yerel etiketlere çevrilir. Maç kimliği, yazışma, kullanıcı adı ve sürüm adı gönderilmez. Etiketler, izinli kontrol ve not alıntısı doğrulanır. Destekle aynı önbellek ve pilot istek sınırı geçerlidir. Bu yeni öneri akışının gerçek model doğruluğu henüz ölçülmedi.
- Kayıtlar, düğmeye basıldığını, sıra süresinin doğru hesaplandığını, doğru kişiye kart verildiğini, bütçe ve puan hesabının doğru olduğunu tek başına göstermez. Bunlar için sırasıyla hamle kabulü, sıra ve zaman bilgileri, ihale sonucu ve anonim maç sonu hesapları gerekir.

## Yerel kabul

[İki bağlantılı maç testi](../tests/bifazla_support.cjs) aynı oyuncuyu üç kez koparıp geri bağlar. İlk dönüş normaldir, ikinci dönüşte istemci bilerek farklı fiyat bildirir, üçüncüde bildirim yoktur. Destek talebi sayısı sıfırken yönetici API’sinde yalnız iki bulgu beklenir. Fiyat farkı ve sık kopuş. Bu test canlı oyuna veri yazmaz.

[Senaryo testi](../tests/test_findings_scenarios.py) sekiz sentetik maçı gerçek olay API'si üzerinden gönderir. Beş maçın her birinde tek bir bulgu beklenir. Rakibin yokluğunda artan fiyat, sonraki ihaleye dönüş ve eksik ekran bildirimi bulgu üretmez. Destek talebi açılmaz, model çağrılmaz.

[Veritabanı testleri](../tests/test_live.py) farklı sırada ve eşzamanlı teslim, geç çelişki, eksik kayıt, tekrar, okundu durumu, erişim, proje ayrımı, saklama süresi ve model onayını sınar. Ücretli servis yerine yerel test yanıtı kullanılır.
