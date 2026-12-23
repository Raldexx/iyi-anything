# iyi-anything: 1.0 yol haritası

## Amaç ve 1.0'ın tanımı

iyi-anything, başka dilde yazılmış bir uygulamayı **parça parça iyi'ye** taşıtan ve her parçada eskisiyle aynı davrandığını kontrol eden bir araçtır. Kodu AI ajanı yazar, araç not verir. Araç iyi ile yazılır; Rust Anything yalnızca örnektir, ona bağımlılık yoktur.

**1.0 şu cümle doğru olduğunda çıkar:** Python veya JavaScript ile yazılmış gerçek bir projede, ajan tek komutla bir parçayı seçip iyi'ye taşıyabiliyor, araç sonucu kanıtlayabiliyor ve istenirse geri alınabiliyor. Bu, Linux ve Windows'ta çalışıyor.

1.0'da bilerek **olmayacaklar**: Python ve JavaScript dışındaki kaynak diller, grafik arayüz, mobil, aracın kendi içinde bir yapay zekâ.

Varsayımlar:

- İlk kaynak dil Python, ikincisi JavaScript/TypeScript.
- iyi sürümü 0.22.0'da sabit; yükseltme ayrı ve bilinçli bir iş.
- Tarih verilmez. Her sürüm, bitiş şartı sağlanınca kapanır.

## Durum

| Sürüm | Durum |
|---|---|
| 0.1 | Testler Linux ve Windows'ta geçti. Örnek denemesi Windows'ta bekliyor |
| 0.2 ve sonrası | Başlanmadı |

## Başlamadan önceki denemeler

Linux'ta denenenler:

| Deneme | Sonuç |
|---|---|
| iyi'den başka program çalıştırmak ve JSON okumak | Çalıştı |
| Python komut satırı programını iyi'ye taşımak (Rust Anything ile ölçüldü) | 23 testin 16'sı geçti |
| Farkın sebebi | `upcase` ASCII dışı harfleri çevirmiyor |
| C'den basit sayı fonksiyonu çağırmak | Çalıştı |
| C'den bellek ayıran iyi fonksiyonu çağırmak | Çöktü |
| Paylaşımlı kütüphane (`.so`) üretmek | Bağlanamadı (`-fPIC`) |
| WebAssembly dışa aktarma | 0.22.0'da yok, yayınlanmamış kodda var |

## Mimari

### Akış

```
analyze → record → (ajan iyi yazar) → build → replay → gate → enable
  ne        eski                       derle   karşılaştır  onay   devreye al
  taşınır   davranış
```

### Modüller

| Modül | Görevi |
|---|---|
| `cli` | Komutları ve seçenekleri okur |
| `case` | Test örneğinin biçimi: okur, yazar, doğrular |
| `runner` | Programı temiz bir klasörde, zaman sınırıyla çalıştırır |
| `compare` | Beklenen ile geleni karşılaştırır, ilk farkın yerini söyler |
| `report` | İnsana metin, ajana JSON üretir |
| `adapter/python`, `adapter/js` | Kaynak dile özel her şey: fonksiyon bulma, kaydetme, köprü |
| `bridge` | Eski uygulama ile iyi parçası arasındaki bağlantı |
| `gate` | "Bitti" demeden önceki bütün kontroller |

Kural: dile özel bilgi yalnızca `adapter` içinde durur. Yeni dil eklemek, yeni bir adaptör yazmak demektir.

### Parça parça taşımanın çözümü: işçi süreç

Fonksiyonu doğrudan çağırmak (FFI) şu an çöküyor. Bunu beklemeden ilerlemek için iyi parçası **ayrı bir yardımcı program** olarak çalışır. Eski uygulama ona "şu fonksiyonu şu değerlerle hesapla" diye bir satır JSON yollar, cevabı bir satır JSON olarak alır. Mutfaktaki yardımcıya pencereden sipariş vermek gibi.

- Artısı: bellek yöneticisi sorunu yok, her dilden kullanılır, çökerse ana uygulama ayakta kalır.
- Eksisi: her çağrıda bir haberleşme bedeli var. Küçük ve çok sık çağrılan fonksiyonlarda yavaş kalabilir; toplu çağrı gerekir.
- Durum: henüz denenmedi. 0.2'nin ilk işi bu.

FFI ve WebAssembly sonradan hızlandırma seçeneği olarak eklenir; arayüz aynı kalır.

### Diskteki hedef düzen

```
proje/
  iyi-anything.toml        ayarlar: kaynak dil, çalıştırma komutu
  .iyi-anything/
    units/<ad>/
      unit.json            hangi fonksiyon, hangi durumda
      cases.jsonl          kaydedilen örnekler
      recorded-from.json   eski kodun parmak izi
      known-diffs.jsonl    bilerek kabul edilen farklar ve sebebi
  iyi/<ad>/                yeni iyi kodu ve testleri
```

### Bir örnek (case) neleri tutar

Kimlik, girdiler (argümanlar, stdin, ortam değişkenleri, dosyalar), beklenen sonuç (dönüş değeri veya hata türü, stdout, stderr, çıkış kodu, yazılan dosyalar) ve örneğin nereden geldiği (elle, otomatik, test paketinden).

Değerler tipiyle saklanır: tam sayı ile ondalık, `null` ile "yok", `NaN`, `-0`, büyük sayılar ve ham baytlar birbirine karışmamalı. Biçimin bir sürüm numarası olur.

## Sürüm sürüm plan

### 0.1: komut satırı programlarını kaydet ve karşılaştır

- `iyi-anything init`, `record`, `replay`.
- Girdi: argümanlar, stdin, ortam değişkenleri. Çıktı: stdout, stderr, çıkış kodu.
- Her örnek boş, geçici bir klasörde ve zaman sınırıyla çalışır.
- `record` eski programı iki kez çalıştırır; iki sonuç farklıysa örneği "kararsız" diye işaretler.
- Fark raporu: hangi örnek, hangi satır, hangi karakter.
- Aracın kendi çıkış kodları: 0 geçti, 1 fark var, 2 araç hatası.

**Biter:** büyük harf denemesinde araç Türkçe harf hatasını yakalıyor; aynı kayıt Linux ve Windows'ta çalışıyor.

### 0.2: risk denemeleri

Kod büyümeden en riskli üç şey sınanır.

- İşçi süreç prototipi: Python'dan 10.000 çağrı; hız, çökme ve zaman aşımı ölçülür.
- Windows'ta iyi 0.22.0: derleme, süreç çalıştırma, Türkçe karakterli dosya yolları.
- Değer biçimi: yukarıdaki zor değerler iyi'de kayıpsız okunup yazılıyor mu.

**Biter:** her biri için yazılı sonuç ve karar var. İşçi süreç kabul edilemeyecek kadar yavaşsa plan burada yeniden tartışılır.

### 0.3: fonksiyon seviyesinde kayıt (Python)

- `analyze`: fonksiyonları listeler; dosya, ağ, saat, genel değişken kullananları "şimdilik taşınmaz" diye sebebiyle işaretler.
- `record <fonksiyon>`: dönüş değeri, hata, stdout ve değiştirilen argümanlar.
- Girdiler: elle yazılan (`--inputs`), tipe göre tuzak değerler (boş, emoji, `ığİ`, çok büyük sayı), mevcut testlerden (`--from-tests -- pytest`).

**Biter:** gerçek bir açık kaynak Python projesinden 5 fonksiyon kaydedilebiliyor.

### 0.4: köprü ve karşılaştırma

- `bridge <fonksiyon>`: iyi iskeleti, JSON okuma yazma kodu, Python sarmalayıcısı.
- `build` ve fonksiyon seviyesinde `replay`; tek örneği tekrar çalıştırma (`--case`).
- Derleme hataları `iyi check -f json` ile ajana veri olarak verilir.
- Aynı sebepten doğan farklar gruplanır (40 hata yerine "1 sorun, 40 örnek").

**Biter:** bir fonksiyon uçtan uca iyi ile taşınıyor ve Python uygulaması onu kullanıyor.

### 0.5: gate ("bitti" kontrolü)

- Bütün örnekler geçiyor; `iyi check`, `iyi test`, `iyi vet`, `iyi fmt --check` temiz.
- Doldurulmamış iskelet yok.
- **Gizli örnekler:** gate sırasında yeni girdiler üretilir, ajan bunları önceden göremez.
- **Hile kontrolü:** cevapları koda gömmek, örnek dosyasını okumak, eski kodu çalıştırmak reddedilir.
- Eski kod değiştiyse kayıt "bayat" sayılır.
- Örnek silmek veya değiştirmek fark edilir.
- `selftest`: bilerek yanlış yazılmış parçalar hazırlanır, gate hepsini reddetmek zorundadır.

**Biter:** selftest'teki her tuzak yakalanıyor, doğru parça geçiyor.

### 0.6: devreye al, geri al, gölge modu

- `enable` ve `disable`: geri alınca dosyalar bayt bayt eski haline döner.
- `shadow`: ikisi birden çalışır, kullanıcı eski sonucu alır, farklar günlüğe yazılır.
- İşçi süreç çökerse otomatik olarak eski koda dönülür ve bu sayılır.
- `bench`: haberleşme bedeli dahil hız karşılaştırması. Yavaşsa araç bunu açıkça söyler.

**Biter:** iyi parçası kasten çökertildiğinde uygulama çalışmaya devam ediyor.

### 0.7: JavaScript ve TypeScript

- İkinci adaptör; kayıt, köprü, enable.
- `async` fonksiyonlar, `undefined` ile `null` ayrımı, sayı biçimleri.
- Ortak kodda dile özel bir şey kaldıysa ayıklanır.

**Biter:** 0.3 ile 0.6'nın bitiş şartları JavaScript için de sağlanıyor.

### 0.8: ajan deneyimi

- Skill dosyası: adım sırası ve iyi tuzakları (`Program.args`, `upcase`, sonradan bulunanlar).
- `--json` her komutta; MCP sunucusu.
- `go`: profil çıkar, parça seç, kaydet, ajana ver, gate'ten geçir. Yarıda kalırsa kaldığı yerden devam eder.
- `doctor`: eksik kurulumu söyler.

**Biter:** projeyi hiç bilmeyen bir ajan yalnızca skill ile bir parçayı taşıyabiliyor.

### 0.9: dosyalar, web sunucuları, sağlamlık

- Yazılan ve silinen dosyaların karşılaştırılması.
- HTTP modu: sunucuyu başlat, istekleri oynat, durum kodu, başlık ve gövde karşılaştır.
- Zaman damgası ve UUID gibi değişken alanlar için normalleştiriciler.
- En az 3 gerçek projede deneme; çıkan her hata için test.

**Biter:** 3 projenin raporu depoda duruyor.

### 1.0: yayın

- Komutlar, ayar dosyası ve case biçimi donduruluyor.
- Linux ve Windows için hazır paketler (`.zip`), CI her ikisinde de yeşil.
- Belgeler: kurulum, ilk taşıma, sınırlar, sorun giderme.
- "Neyi kontrol etmiyoruz" sayfası açıkça yazılı.

## Her sürümde geçerli kurallar

1. Her hata önce onu gösteren bir testle yakalanır, sonra düzeltilir.
2. Araç emin olamadığı yerde "geçti" demez.
3. iyi'de bulunan her tuzak not edilir; derleyici hatasıysa küçük örnekle iyi projesine bildirilir.
4. Kayıtlarda gizli veri olabileceği için `.iyi-anything/` paylaşılmadan önce uyarı verilir.

## Riskler

| Risk | Ne yaparız |
|---|---|
| iyi hızlı değişiyor | Sürümü sabitle, yükseltmeyi ayrı iş yap |
| İşçi süreç yavaş kalır | Toplu çağrı; sonra FFI veya WebAssembly |
| Windows'ta iyi sorun çıkarır | 0.2'de erken öğren |
| Ajan testi geçmek için hile yapar | Gizli örnekler ve hile kontrolü; yine de bu tam bir güvenlik kafesi değildir |
| Kaydedilmeyen girdide davranış farklı | Gölge modu ve gerçek kullanım örnekleri |

## 1.0 sonrası: Rust Anything'de gördüğümüz eksikler

Bunlar 24 Aralık 2026'da incelenen kopyanın belgelerinden alındı; kodda tek tek doğrulanmadı. Uygulamaya başlamadan önce güncel sürümde tekrar bakılmalı.

| Eksik | Bizim fikrimiz |
|---|---|
| Belgeye göre kontroller güvenlik kafesi değil; bazı dillerde cevap dosyası taşınan kodun sürecinde duruyor | Cevapları taşınan kod hiç görmesin; karşılaştırma ayrı süreçte yapılsın. İşçi süreç tasarımı buna uygun |
| Fonksiyon karşılaştırmasında stderr yok, log satırları karşılaştırılmıyor | stderr ve logları da kaydet |
| Ulaşılmayan koşulların listesi yalnızca TS/JS ve Python için | Her adaptörde zorunlu kapsam raporu |
| Saat ve rastgeleliği sabitleme yalnızca TS/JS ve Python için | Adaptör şartı yap |
| Gölge modu PHP, C#, PowerShell ve Swift'te yok; devreye alma yalnızca TS/JS, Python, PowerShell'de | İşçi süreç sayesinde her dile aynı gölge ve anahtar |
| Bütün uygulama taşıma yalnızca Node'da gerçek projede doğrulanmış | Her dil için gerçek proje şartı |
| Sandbox macOS ve Linux araçlarına dayanıyor, Windows yok | Windows için sandbox araştır |
| Kayıttan sonra bağımlılıkların yaptıkları tam görülemiyor | Dosya ve ağ erişimini çalışırken izle |

Sıra önerisi: önce Windows sandbox'ı ve kapsam raporu, sonra yeni kaynak diller (Go, Ruby), en son FFI hızlandırması.
