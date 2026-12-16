# EnsWright 0.2 gelişmiş iş akışları

## Protokol oyuncuları: gerçek sunucu, grafik maliyeti olmadan

`bot-runtime` içinde `npm ci --ignore-scripts` çalıştırın. Node.js 22+ gerekir.

```python
with lab.bots("bot-runtime/index.mjs") as bots:
    bots.call("bot.create", name="EnsWrightBot", port=25589)
    bots.call("player.command", player="EnsWrightBot", command="market")
    bots.wait_for("inventory.snapshot", lambda v: v["title"] == "Market", player="EnsWrightBot")
    bots.call("inventory.click", player="EnsWrightBot", slot=13)
    bots.call("inventory.close", player="EnsWrightBot")
    print(bots.call("player.messages", player="EnsWrightBot"))
```

128 oyuncuya kadar kayıt sınırı vardır; bu sayı donanım kapasitesi veya test
edilmiş yük garantisi değildir. Bağlantılar yerel geliştirme sunucusuyla sınırlı.
Gerçek protokol işlemleri kullanılır; resource pack görünüşü ve ses render edilmez.
Botun `size` ve slot indeksleri player inventory dahil tam pencereyi kapsar.

## Seed ile girdi üretimi ve hata küçültme

```python
from enswright.fuzz import run_properties

result = run_properties(
    invoke=lambda args: my_method(args[0]),
    domains=[{"type": "int", "min": 0, "max": 10000}],
    check=lambda result, args: result >= 0,
    seed=42, cases=100, output="properties.json",
)
```

Domain'ler: `int`, `bool`, `string`, `list`, `choice`. Başarısız girdi ve
kısıtlı küçültme sonucu saklanır. Aynı seed aynı girdileri üretir. Girdi ve
küçültme bütçeleri sınırlıdır; sonuç küresel olarak en küçük örnek iddiası taşımaz.
Hatalı oracle ve desteklenmeyen/bozulan runtime bir plugin hatası diye sayılmaz.
SDK'da stateful fixture için `invoke` içinde yeni ortam hazırlayabilirsiniz.

MCP `enswright_fuzz` adapter'ı public static, durumdan bağımsız olduğu açıkça
bildirilen metotlar içindir. Örnek spec: `examples/properties.json`.

## Menü haritası keşfi

```python
from enswright.explore import explore_menus
graph = explore_menus(
    lambda: lab.mock("dist/EnsWright-MockRuntime.jar", ["MyPlugin.jar"]),
    "EnsWrightExplorer", ["market", "shop"],
    max_states=20, max_depth=2, output="menu-graph.json",
)
```

Her dal temiz bir mock oturumunda komut ve tıklama dizisiyle yeniden kurulur.
Boş olmayan slotlar araştırılır; yetki, ekonomi, dünya ve bütün komut argümanı
kombinasyonlarının kapsandığı ileri sürülmez. Komutlar gerçek çalışma kaydından
veya ajanın plugin bilgisinden seçilmelidir.

## Güvenilir optimizasyon deneyi

`examples/optimization.json` tam bir plan örneğidir. Motor:

1. Kaynak projeyi ayrı çalışma kopyalarına alır.
2. Önce orijinali derleyip davranış testlerinden geçirir.
3. Adayın tam eşleşen metin değişikliklerini uygular.
4. Adayı derler ve aynı testlerden geçirir.
5. JMH çalıştırıp eşleşen benchmark/girdi/ölçü birimlerini karşılaştırır.
6. Eksik ölçümü, regresyonu veya belirsiz kazancı kabul etmez.
7. Özgün kaynağı değiştirmeden rapor ve incelenebilir çalışma kopyasını bırakır.

```sh
enswright experiment examples/optimization.json --output ../optimization-run
```

Örnekte döngüyle toplam alma, çift faktörü önce ikiye bölerek hesaplanan formüle
çevrilir. Örnek davranış kontrolü 1.008 sınır/rastgele girdiyi bağımsız BigInteger
oracle'ıyla denetler. Bu örnek kontrol tüm olası long girdilerini çalıştırmaz.

Motor kod öneren LLM içermez. Aday kodu bağlı ajan yazar; EnsWright, iddiayı
doğrulayacak çalışmaları yürütür. Başarılı aday production'a otomatik birleştirilmez.

## Mutation deneyi

```json
{
  "project": "/path/to/project",
  "build": [["./gradlew", "jar"]],
  "test": ["./gradlew", "test"],
  "mutants": [{
    "name": "permission-check-inverted",
    "edits": [{"path": "src/main/kotlin/Permission.kt", "before": "if (allowed)", "after": "if (!allowed)"}]
  }]
}
```

```sh
enswright mutate mutations.json --output ../mutation-run
```

Sonuçlar `killed`, `survived`, `invalid`, `timeout` olarak ayrılır. Geçersiz
mutant ve timeout başarı sayılmaz. Bu motor açıkça tanımlanan kaynak mutasyonlarını
çalıştırır; PIT'in bütün bytecode operatörlerini uyguladığı iddia edilmez.

## Hata koşulları ve görsel regresyon

```python
with lab.http_fixture([
    {"status": 503, "body": {"retry": True}},
    {"delay_ms": 100, "body": {"ok": True}},
]) as service:
    print(service.url)  # Plugin'in test yapılandırmasına bu yerel URL verilir.
```

HTTP fixture sıralı hatalar, gecikme ve bağlantı kesilmesi oluşturur; istek
kayıtlarını tutar. Veritabanının kendisi yerine geçmez.

```python
from enswright.visual import compare_images
result = compare_images("expected.png", "actual.png", masks=[(0, 600, 500, 720)],
                        threshold=16, max_changed_ratio=.01, output="diff.png")
```

Sabit kamera/menü ve uygun maskeler gerekir. Piksel farkı, tasarımın iyi olduğu
anlamına gelmez. `client.screen/mouse/key/text` genel ekran etkileşimini sağlar;
`inventory.click` gerçek inventory protokolü için daha anlamlı bir araçtır.

## Profil ve kanıt paketi

```python
with server.spark_profile(package_prefix="dev.example.") as profile:
    # Gerçek senaryoyu çalıştırın.
    pass
print(profile["analysis"])

server.jfr_start(duration_seconds=30)
# senaryo...
print(server.jfr_stop())

from enswright.evidence import bundle
print(bundle(server, "../evidence.zip"))
```

spark profili dışarı yüklenmez; `--save-to-file` kullanılır. Protobuf/gzip ve
canonical JSON çözülür. Toplam/inclusive süreler birbirinin üstüne biner;
allocation ağırlıkları CPU zamanı diye yorumlanmaz. Thread dump için
`server.call("debug.threads")` kullanılabilir.

## Gerçek oyun kabulü

`scripts/validate_game.py`, Paper + iki protokol oyuncusu + isteğe bağlı Fabric
istemcisini çalıştırır. Menü, gerçek tıklama, ESC ile kapanma, sunucu mesajları,
title/subtitle/bossbar/ses/parçacık gözlemleri, gerçek PNG, spark ve JFR doğrulanır.

İstemci başlatma JSON'u `enswright provision client` tarafından hazırlanabilir.
Minecraft EULA kabulü açık `--accept-eula` ile verilir. Linux CI'da `xvfb-run`
kullanılabilir; Windows'ta normal masaüstü yeterlidir. CI şablonu oyun testlerini
yalnızca manuel seçim ve EULA kabulü birlikte verildiğinde çalıştırır.
