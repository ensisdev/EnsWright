# EnsWright 0.3.0

Bu sürüm ajan deney orkestrasyonunu genişletir. Python SDK/CLI/MCP sürümü
0.3.0'dır; Java/Fabric runtime kaynakları ve yedi dağıtım JAR'ı değişmeyen
0.2.0 sürümüdür. `dist/SHA256.json` bunları doğrular.

## Eklenenler ve kullanım

### Durum modeli: ekonomi ve eşya kuralları

`enswright.model.run_model(snapshot, perform, actions, ...)`, her eylem sonrasında
gerçek gözlemleri beklenen durumla karşılaştırır. Her miktar için açık delta
verilir; alıcı, satıcı, stok, oyuncu envanteri ve sink hesaplarını ayrı ayrı
izleyebilirsin. Para integer minor unit veya tam ondalık metindir; float kabul
edilmez. Negatif bakiye/stok için min/max sınırı eklenebilir.

```sh
python examples/economy-model.py
enswright model examples/model-market.json --runtime-jar dist/EnsWright-MockRuntime.jar --plugin dist/EnsWright-Fixture.jar
```

İlk örnek, doğru işlemi ve kasıtlı çoğaltma hatasını gösteren **Python fixture**'ıdır;
Vault/gerçek ekonomi plugin'i kabulü değildir. İkinci örnek gerçek JAR'ın her
menü tıklamasında oyuncuya tam bir kılıç vermesini kontrol eder. Bu turda ikinci
komut Java 21 bulunmadığı için yeniden çalıştırılmadı.

JSON adapter'ında `probes` bir RPC çağrısı ve sonuç yolu tanımlar. `sum.where`
ile örneğin yalnız `DIAMOND_SWORD` miktarları toplanabilir. SDK callback'lerinde
Vault, veritabanı veya özel API sorgusu yapılabilir. Bağlantı koparma, çift tıklama
ve paralel satın alma mevcut scenario/bot/client eylemleriyle **bir action içinde**
kurulur; son checkpoint işlem kesinleşince alınır. Beklenen delta başarı/ret
sonucuna göre açıkça tanımlanmalıdır. Motor başarıyı fiyatlardan tahmin etmez.
`invariants` ile ağırlıklı korunum kuralları eklenebilir; örneğin
`{"name":"money","terms":{"buyer":1,"merchant":1}}` başlangıçtaki toplam
paranın korunmasını ister. Böylece yanlış yazılmış bir delta oracle'ı da toplam
kuralını atlayamaz. Açık `equals` varsa toplam ona eşit olmalıdır.
Seed ile seçim yapılır ve ilk bozulan prefix `replay` listesine kaydedilir.
Bu liste planın `replay` alanına verilince aynı eylem sırası tekrar çalışır.
Temiz başlangıç durumu olmadan replay anlamlı değildir. Altyapı hatası dupe
bulgusu gibi raporlanmaz.

### Plugin etkileşim matrisi

```sh
enswright matrix examples/plugin-matrix.json --output /tmp/enswright-plugin-matrix
```

`plugins` ad → `{path, requires}` kayıtları, `base` zorunlu plugin listesi,
`mode` ise `pairs` veya `all` alır. İkili mod boş temel/single/pair kombinasyonlarını
üretir; `requires` kapanışı dahil edilir, döngü ve bilinmeyen bağımlılık reddedilir.
Her kombinasyon/tekrar ayrı mock veya Paper JVM'sinde çalışır ve kapanır.
Başarısız senaryolar saklanır, checksum'lar kaydedilir. Örnekte fixture'sız ve
fixture'lı kayıt keşfi karşılaştırılır; gerçek plugin etkileşimi için kendi
Vault/PAPI/menü JAR'larını ve iş kuralı senaryonu ekle.

Paper için `backend: paper` ve `options` içinde `server_jar`, `bridge_jar`,
`accept_eula: true` gerekir. Bu ayar yalnız EULA'yı kabul ettiğinde kullanılır.
Controller süresi başlangıç/kapanış dahil süredir; plugin performans puanı değildir.
Gerçek performans kıyası JMH veya aynı yük altında spark/JFR ile yapılır.

### Regresyonu getiren commit

```sh
enswright bisect examples/bisect.json --output /tmp/enswright-bisect
enswright gate baseline-jmh.json current-jmh.json --max-regression 0.05
```

Planı gerçek repository ve good/bad commit'leriyle düzenle. Git checkout/reset
kullanılmaz; commit'ler ayrı dizinlere export edilir. First-parent zincirinde
binary search yapılır. `build` hatası, timeout, oracle exit 125 veya tekrarlar
arasında çelişki `skip` olur. Oracle 0=good, diğer nonzero=bad. Sınırdaki skip
ilk bozuk commit'in kesin bulunmasını engellerse sonuç `inconclusive` olur.

Arama monoton regresyon varsayar; hata düzelip tekrar geldiyse tam tarama gerekir.
Snapshot `.git`, dirty değişiklikler, submodule ve LFS çözümünü taşımaz. Git bilgisi
isteyen build'ler için fixture ekle. Symlink içeren snapshot reddedilir. Komutlar
ajan tarafından sağlanan gerçek programlardır, güvenlik sandbox'ı oluşturulmaz.

`gate` JMH confidence aralıkları örtüşünce veya eşleşen ölçüm eksikse kararsız
kalır: exit **0 geçer**, **1 regresyon**, **125 kararsız**, **2 çalıştırma hatası**.
Bu CLI CI'da ve bisect oracle'ında kullanılabilir. Aynı donanım/JDK/ölçüm ayarları
korunmalıdır; confidence kontrolü eşleştirilmiş istatistik testi değildir.

### Uzun süreli deney

`enswright.soak.run_soak(session, plan)` veya `enswright_soak` MCP aracı workload'u
tekrarlar ve her iterasyonda heap/thread/task ölçümlerini JSONL'ye yazar.
Custom probe ile plugin handle sayısı veya başka sayısal metrik eklenebilir.
`warmup_samples` ilk örnekleri trend hesabından çıkarır; delta, max ve saniyelik
lineer eğim için bütçe tanımlanır. Bütçesiz sonuç `passed: null` olur.

`examples/soak-menu.json` setup aşamasında oyuncu oluşturur. CLI kullanımı:

```sh
enswright soak examples/soak-menu.json --runtime-jar dist/EnsWright-MockRuntime.jar --plugin dist/EnsWright-Fixture.jar
```

Mevcut soak workload tek session kullanır; multi-client deneyleri için aynı
ölçüm analizine `analyze_samples` ile SDK'dan örnek aktarılabilir.

Heap eğimi tek başına sızıntı kanıtı değildir. Bu modül GC zorlamaz, heap dominator
ve kalıcı referans sahipliği çözümlemez. Rapor incomplete olduğunda geçer sayılmaz.

### Görsel profil matrisi

`enswright.visual_matrix.run_visual_matrix(server, plan, output)` / MCP
`enswright_visual_matrix`, her varyant için temiz gameDir ve yeni Fabric client açar.
`width`, `height`, `gui_scale`, `language` ve ZIP `resourcepacks` seçenekleri vardır.
Mevcut oyun klasörünün options dosyası değiştirilmez. `mods` listesinde client
bridge ve eşleşen Fabric API JAR'ı bulunmalıdır.

```python
plan = {
  "schema": "enswright.visual-matrix/v1",
  "launch": json.load(open("/cache/client-launch.json")),
  "mods": ["dist/EnsWright-ClientBridge-1.21.4.jar", "/path/fabric-api.jar"],
  "variants": [
    {"name": "tr-scale-2", "language": "tr_tr", "gui_scale": 2,
     "baseline": "/baselines/tr-scale-2.png"},
    {"name": "en-scale-3", "language": "en_us", "gui_scale": 3}
  ],
  "scenario": {"schema": "enswright.scenario/v1", "steps": [
    {"target": "client", "method": "client.connect",
     "params": {"host": "127.0.0.1", "port": 25565}},
    {"target": "client", "wait": {"method": "client.state",
     "until": {"path": "connected", "op": "equals", "value": True}}},
    {"target": "client", "method": "player.command", "params": {"command": "labmenu"}},
    {"target": "client", "wait": {"method": "inventory.snapshot",
     "until": {"path": "title", "op": "equals", "value": "EnsWright Market"}}}
  ]}
}
result = run_visual_matrix(server, plan, "/tmp/visual-matrix")
```

Portu gerçek oturumun `environment.json` dosyasından al. Her varyantın senaryosu
sunucu durumunu sıfırlamalıdır. Ek iki frame sonrası gerçek framebuffer kaydedilir.
Baseline verilmezse `captured-ungraded` ve `passed: null` döner; capture kendiliğinden
başarılı tasarım yargısı üretmez. Hareketli bölgelere compare maskesi gerekir.
Yeni matris orkestrasyonu Python fixture ile test edildi; bu turda gerçek
resource-pack matrisi koşulmadı.

### Açık sürüm profilleri

`enswright profiles` / `enswright_profiles` doğrulanmış, doğrulanmamış ve desteklenmeyen
katmanları ayrı gösterir. Paper 1.21.11 için indirme olanağı uyumluluk kanıtı
değildir. Mock/Fabric köprüsü 1.21.4'e sabitlidir. **Folia runtime desteği henüz
yoktur.** Entity/region/global scheduler, ownership-aware reflection ve bölgeler
arası kabul senaryoları ayrı çalışma gerektirir. Folia için yalnız descriptor'a
`folia-supported: true` eklenmemiştir.

Resmî teknik dayanaklar: [Folia desteği](https://docs.papermc.io/paper/dev/folia-support/),
[Java sürümleri](https://docs.papermc.io/paper/getting-started/).

## Doğrulama

`verification/v0.3/tests.txt`: 43 Python testi geçti; 18 yeni test dahil.
`verification/v0.3/final-acceptance/result.json` ayrıca gerçek Git/process,
MCP ve ledger kabulünü kaydeder. Bunlar gerçek Git export/bisect, subprocess oracle, ledger hataları, matris
orkestrasyonu, soak kayıtları ve PNG profil karşılaştırmasını kapsar. Matris/soak/
client oturumları yeni workflow testlerinde test doubles kullanır.

Bu host Java 17 içeriyor. Java 21 indirmesi erişim kısıtı nedeniyle tamamlanmadı;
yeni JVM/gerçek oyun kabulü iddia edilmiyor. Önceki **0.2**'nin gerçek Paper1.21.4,
iki bot, Fabric framebuffer, spark/JFR, JMH ve JAR kabul kanıtları korunmuştur.

## Sonraki ayrı geliştirme alanları

- Folia için tam bölge sahipliği adapter'ı ve gerçek çok bölgeli oyuncu kabulü.
- 1.21.11/26.x için ayrı mod/API build'leri ve test matrisi.
- Vault/SQL ekonomi fixture'ı, crash recovery ve idempotency kayıtları.
- Heap dump dominator analizi; classloader/task/listener referans zincirleri.
- Gerçek paket kaydı ve kontrollü ağ gecikmesi; deterministik thread replay iddiası olmadan.
- Bukkit/Paper API yüzeyinde hangi çağrının hangi fixture ile kabul edildiğini tutan coverage haritası.
