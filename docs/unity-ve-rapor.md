# Playtest AI · İlk prototip: Unity hata takibi ve rapor eşleştirme

Bu sayfa projenin BiFazla entegrasyonundan önceki ilk prototipini anlatır. BiFazla bulgu servisi `playtest.live:create_live_app` üzerinden ayrı çalışır. Buradaki Unity ve yazılı hata raporu araçlarını BiFazla için başlatmak gerekmez.

## Unity hata takibi

1. [PlaytestCapture.cs](../unity/PlaytestCapture.cs) dosyasını Unity projenin `Assets` klasörüne koy ve sahnedeki bir GameObject'e **Playtest Capture** bileşeni olarak ekle.
2. Aynı testi her sürümde karşılaştırabilmek için Inspector'da aynı **Scenario Id** değerini kullan. Oyun kimliği varsayılan olarak Unity ürün adından, sürüm ise Unity uygulama sürümünden gelir.
3. Play'e bas, testini yap ve Play modundan çıkmadan önce bileşen menüsünden **Finish and export playtest capture** seç. Unity Console, kaydedilen JSON'un yolunu gösterir. Aynı senaryonun hata üretmeyen oturumunu da bu şekilde kaydet.
4. [Unity panelindeki](http://127.0.0.1:8000/unity) **Oturum içe aktar** düğmesiyle dosyaları yükle. Yerel sunucu açıksa Inspector'daki **Upload Url** alanına `http://127.0.0.1:8000/api/telemetry/runs` da yazabilirsin. Aktarım sırasında dosya yerelde kaydedilir.

16 Aralık 2026'da bileşen, [kontrol testiyle](../unity/check/PlaytestTriageUnityCheck.cs) birlikte Unity 6 (6000.6.3f1) editöründe toplu modda çalıştırıldı. Derleme hatasız ve uyarısız geçti. Hatalı oturumda üç kontrollü istisna, temiz oturumda sıfır kayıt çıktı. İki dosya telemetri API'sinde tek grup olarak, `smoke-a` sürümünde 3, `smoke-b` sürümünde 0 tekrarla göründü. Oyuncu build'i veya cihaz denenmedi. [Rapor](evidence/2026-12-16-unity-capture-smoke.json)

Unity açmadan akışı denemek için [örnek hatalı oturumu](../unity/examples/run-failure.json) ve [örnek temiz oturumu](../unity/examples/run-clean.json) içe aktar. İkisi de örnek senaryodur. Hata listesinde tek grup, `0.1.0` sürümünde üç tekrar ve aynı senaryonun `0.1.1` sürümünde sıfır tekrar görünür.

Backend, hata türü ile ilk oyun metodunu kullanarak tekrarları gruplar. Sürüm karşılaştırmasında aynı oyun, senaryo ve kaynak tipinden gelen kayıtlar kullanılır. Arşiv dosyaları kendi grubunda görünür. Karşılaştırmadaki sıfır, o tamamlanmış testte kaydedilen sonucu gösterir.

### OpenAI özeti

[Yerel kurulumu](#yerelde-çalıştırma) yaptığın PowerShell'de anahtarı gizli girişle ayarla.

```powershell
$key = Read-Host "OpenAI API key" -AsSecureString
$env:OPENAI_API_KEY = [System.Net.NetworkCredential]::new('', $key).Password
Remove-Variable key
& $playtestPython -B -m uvicorn playtest.app:create_app --factory --host 127.0.0.1 --port 8000
```

Unity panelinde **OpenAI ile özetle**, hata türünü, metot adını ve en fazla dört kısaltılmış mesajı gönderir. Backend dönen kanıt kimliklerini doğrular ve aynı kanıt değişmeden sonuç açılsa da yeni API çağrısı oluşmaz. Varsayılan model `gpt-5.4-mini`. Modeli değiştirmek için `TELEMETRY_OPENAI_MODEL` ayarlanabilir. [Model ve fiyatlandırma](https://developers.openai.com/api/docs/models/gpt-5.4-mini)

### Mevcut Unity logunu içe aktarma

```powershell
& $playtestPython -B import_unity_log.py "C:\logs\Player.log" --project example-game --source player --frame Example.Inventory.Open --output (Join-Path $playtestState 'archive.json')
```

Araç, seçilen metodun tekrarlarını sayıp içe aktarılabilir bir JSON yazar. Önceki build bilinmiyorsa kayıt `archive-unknown` olarak görünür.

## Demo

1. `Çantayı açınca ekran kilitleniyor` raporunu aç. Rapor `1.3.0`, eski envanter hatasının düzeltme sürümü `1.2.0`.
2. Envanter hatasındaki **Onayla ve yeniden aç** düğmesine bas. Benzer adlı eşya kaybı hatası ayrı bir kayıt olarak kalır.
3. **Bağlı hata kaydını aç** düğmesiyle sürüm geçmişine git. İlk bildirim, düzeltme ve yeni sürümde yeniden açılma ayrı olaylar olarak görünür.
4. **Rapor gönder** ile yeni bir bildirim dene. Rapor önce sıraya girer, ardından öneriler görünür. Kurulumdaki raporlar ve hatalar sentetik örneklerdir.

## Yerelde çalıştırma

Python 3.12 veya üstüyle aşağıdaki PowerShell komutlarını proje dizininde çalıştır.

```powershell
$playtestState = Join-Path (Split-Path -Parent $PWD.Path) '.playtest-local'
New-Item -ItemType Directory -Force -Path $playtestState | Out-Null
$playtestEnvironment = Join-Path $playtestState 'venv'
$playtestPython = Join-Path $playtestEnvironment 'Scripts\python.exe'
if (!(Test-Path -LiteralPath $playtestPython)) {
    python -m venv $playtestEnvironment
}
& $playtestPython -m pip install -r requirements.txt
$env:DATABASE_URL = 'sqlite:///' + (Join-Path $playtestState 'playtest.sqlite3').Replace('\', '/')
& $playtestPython -B -m uvicorn playtest.app:create_app --factory --host 127.0.0.1 --port 8000
```

[Panel](http://127.0.0.1:8000) ve [OpenAPI dokümanı](http://127.0.0.1:8000/docs) açılır. Python ortamı ve SQLite veritabanı proje klasörünün yanındaki `.playtest-local` dizininde tutulur. Worker API sürecinde ayrı bir iş parçacığı olarak çalışır. İlk açılışta örnek veriler eklenir. Boş veritabanıyla başlamak için, ilk açılıştan önce `DEMO_DATA=0` ayarla.

PostgreSQL ve ayrı bir worker süreciyle çalıştırmak için Docker Desktop açıkken:

```sh
docker compose up --build
```

Bu kurulum yerel demo içindir. Panelde rapor gönderme ve inceleme aynı oturumdan yapılabilir. Ekip kullanımına açmadan önce kimlik doğrulaması ve roller eklenmelidir.

## Eşleştirme

- **Yerel mod** Türkçe ve İngilizce metni sözcük ve eş anlamlı terimler üzerinden eşleştirir. Ağ bağlantısı ve API anahtarı gerektirmez.
- **Raporlar için OpenAI eşleştirmesi** ayrıca `REPORT_MATCH_MODE=openai` ile açılır. `OPENAI_MODEL` varsayılanı `gpt-5.4-mini`. Rapor metni ve en fazla sekiz aday hatanın özeti OpenAI Responses API’ye gönderilir. [Structured Outputs dokümanı](https://developers.openai.com/api/docs/guides/structured-outputs)
- Worker aday kimliğini, rapordan alıntıyı ve hata kaydından alıntıyı doğrular. Kayıt durumu, kullanıcı onayı ve sürüm karşılaştırmasıyla belirlenir. Model geçici olarak yanıt vermezse rapor yeniden denenir. Üç başarısız denemeden sonra elle inceleme ve tekrar deneme seçenekleri açılır.

## Backend

| Uç nokta | Görevi |
|---|---|
| `POST /api/reports` | Raporu ve kuyruk durumunu yazar. Tekrar isteğinde aynı `Idempotency-Key` aynı raporu döndürür. |
| `GET /api/reports/{id}` | İşleme durumunu ve eşleşme önerilerini döndürür. |
| `POST /api/reports/{id}/review` | Raporu mevcut hataya bağlar veya yeni hata kaydı oluşturur. |
| `POST /api/reports/{id}/retry` | Başarısız eşleştirmeyi tekrar sıraya alır. |
| `POST /api/issues/{id}/resolve` | Düzeltme sürümünü kaydeder. |
| `GET /api/issues/{id}` | Hatanın durumunu ve sürüm geçmişini döndürür. |

Rapor satırı aynı zamanda kuyruk kaydıdır. Worker işi süreli bir sahiplik anahtarıyla alır. Worker kapanırsa iş süre dolduğunda tekrar alınabilir. Yeni durum ve sürüm geçmişi tek veritabanı işlemiyle kaydedilir.

## Test ve ölçüm

```powershell
& $playtestPython -B -m unittest discover -s tests -v
& $playtestPython -B evaluate.py
```

10 etiketli sentetik rapor üzerinde ilk üç öneriye bakılır. Altı rapor kayıtlı bir hatayla eşleşir, dördü ayrı bir hatayı tarif eder.

| Yöntem | Doğru kayıt ilk 3'te | Eşleşmesi olmayan raporda öneri |
|---|---:|---:|
| Anahtar kelime | 4 / 6 | 2 / 4 |
| Yerel eş anlamlı terimler | 6 / 6 | 2 / 4 |

Bu küçük örnek seti demo senaryolarını ölçer. Canlı model karşılaştırması için API anahtarıyla `python evaluate.py --openai` çalıştırılır. Entegrasyon testleri model yanıtını ve geçici hataları yerel HTTP taklidiyle sınar.
