# RedstoneTest 0.11

**Yeni:** plugin dışında mod, data pack, resource pack, Skript, `.mcfunction`, YAML/JSON/TOML denetimi
(`enslab lint`) ve bunları gerçek sunucuda açıp yüklendiğini kanıtlayan `smoke`; Forge, NeoForge, Quilt,
Pufferfish, Mohist, Arclight, SpongeVanilla aileleri (toplam 23); 1.8 → 26.3 için doğrulanmış Temurin JDK
indirme (`enslab java`); bloklar, eşyalar, varlıklar, sohbet ve resource pack teklifleriyle etkileşen botlar;
forced-host'lu çok sürümlü proxy ağları. Ayrıntı: [docs/REDSTONETEST-0.11.md](docs/REDSTONETEST-0.11.md).

Ajanlar için Sandbox / Scenario / Suite framework, unittest ve pytest entegrasyonu.
Mevcut EnsLab komutları ve MCP araçları korunur.

Kurulum: `python -m pip install -e ".[test,content]"`

Başlangıç: [RedstoneTest kullanım belgesi](docs/REDSTONETEST-0.10.md).
Referans plugin: `dist/RedstoneReference.jar`; bilerek hatalı varyant ayrı JAR’dır.
Mock kabulü: 3 sağlam + 3 hatalı koşu, toplam 48 kontrol.
Bu sürüm yeni çok sürümlü Bukkit emülatörü değildir; MockBukkit 1.21.4 kullanır.

## Proxy eklentisi testi (yayımlanmamış geliştirmeler)

Protokol botları artık istemci beyanlarını taklit edebilir ve proxy→backend ağı gerçekçi kurulabilir:

- `bot.create` için `brand` ve `channels` (`minecraft:register`); `bot.createMany` ile eşzamanlı giriş
  yoğunluğu (`prefix`, `count`, `staggerMs`); `bot.registerChannels`.
- Giriş sonrası atılma `player.state.kick` ve `player.kicked` olayıyla kaydedilir.
- `sign.state` / `sign.respond`: sunucunun açtığı tabela editörü okunur; bileşenler verilen
  `translations` tablosuyla (eksik anahtar → `fallback` → ham anahtar) çevrilip `update_sign` ile
  yanıtlanır, ya da `lines` ile dört satır doğrudan verilir.
- `runtimes.prepare(..., forwarding='modern', forwarding_secret=...)`: Velocity `forwarding.secret` ve
  Paper `config/paper-global.yml`; `legacy` Paper tarafında `spigot.yml` yazar.
- `proxy_options` (ör. `{'advanced.login-ratelimit': 0}`) ve `server_options` (ör. `{'max-players': 200}`);
  yönetilen bağlantı/forwarding anahtarları ezilemez, değerler yalnız tam sayı veya boolean olabilir.

Botlar mod yüklü bir istemci değildir: Forge/Fabric mod listesi el sıkışması, gerçek dil dosyaları ve
istemci davranışı taklit edilmez. Kullanım örneği: EnsModGuard `labtest/ensmodguard_lab.py`.

# EnsLab

EnsStudios tarafından geliştirilen, ajanların Minecraft eklentilerini çalıştırıp
gözlemlemesi için yerel çalışma laboratuvarı. Paket: `dev.ensisdev.enslab`.

**Sürüm: 0.9.0 — DeepTest paralel deney ve araştırma koordinatörü.**
Kalıcı lease kuyruğu, bağımsız süreç işçileri, sürüm/platform/senaryo matrisi,
kaynak bütçeleri, hata tekrarı/küçültme, araştırma ajanı görevleri, uzak worker,
çok sunuculu hedefler ve HTML/JSON kanıt raporu eklendi. DeepTest 22 eylem;
MCP toplam 25 araç. [Kullanım ve sınırlar](docs/DEEPTEST-0.9.md).

193 Python testi; üç gerçek Paper/Spigot hedefinde hatalı/fixed market karşılaştırması,
bağımsız tekrarlar, performans deneyi ve iki proxy ağı kabulü. "Her hatayı bulur"
garantisi yoktur; desteklenmeyen ve çalıştırılmayan alanlar ayrı raporlanır.

```sh
enslab --root .enslab deep examples/deep-submit.json
enslab --root .enslab deep examples/deep-run.json
enslab --root .enslab deep examples/deep-report.json
```

**Önceki sürüm 0.8.0:**
**0.8.0 — 1.8'den güncel sürüme sürüm keşfi ve çalıştırma yolları.**
Paper, Purpur, Leaf, Bukkit/CraftBukkit, Spigot, Folia, Velocity ve BungeeCord
hedefleri; 16 aile tanımı, 47 profiler işlemi, 24 MCP aracı. 75 oyun sürümü ve
600 kullanılabilirlik hücresi bulunur. Bunlar 600 doğrulanmış oyun koşusu değildir;
fork'un yayımlamadığı sürüm mevcut sayılmaz.

Java 8 legacy bridge, resmî Spigot/CraftBukkit BuildTools, Leaf/Bungee sağlayıcıları,
Java 8/16/17/21/25 seçimi, proxy→backend senaryoları ve sayfalı profiller eklendi.
Gerçek kabul kapsamı ve örnekler: [docs/COMPATIBILITY-0.8.md](docs/COMPATIBILITY-0.8.md).
Güncel 26.3 Paper/Leaf/Folia süreç ve native JFR kabulü geçti; paketli bot
26.3 protokolünü henüz desteklemiyor. Mock ve grafik istemci bridge hâlâ 1.21.4.

```sh
enslab profiles --family bukkit --game-version 1.8.8
enslab profiler examples/runtime-coverage.json
enslab provision leaf --version 1.21.8 --allow-experimental --cache .enslab-downloads
```

İndirme, derleme, süreç açılışı, protokol ve plugin kabulü ayrı durumlar olarak
raporlanır. Desteklenen işlemler `capabilities` ile sorgulanır.
Önceki çok sürüm testleri: [docs/RUNTIMES-0.7.md](docs/RUNTIMES-0.7.md).

0.6: otomatik JDBC/cache/listener/task/paket/world/region/client hook’ları,
izole classloader desteği, bridge olmadan JVM süreç kontrolü ve API metot denetimi.
**37 profiler işlemi, toplam 24 MCP aracı.** Gerçek Paper 1.21.4/1.21.11 menü ve
hook kabulü, Folia 1.21.11 agent-only ölçüm kabulü, H2/Caffeine ve Chromium testleri.
Kullanım ve kalan ürün/ortam sınırları: [docs/PROFILER-0.6.md](docs/PROFILER-0.6.md).


Yeni profiler: spark/JFR/JMH içe aktarma, flame graph, call tree, süre dağılımları,
allocation/GC, thread analizi, canlı tetikleyiciler, tekrar deneyleri ve taşınabilir
HTML kanıt görünümü. 0.5 analiz işlemleri korunur.
Kullanım, 36 optimizasyon başlığının karşılığı ve doğrulama sınırları:
[docs/PROFILER-0.5.md](docs/PROFILER-0.5.md).

```sh
enslab profiler examples/profiler-import-jfr.json
enslab --root .enslab profiler serve
```

İlk komut paketteki önceki gerçek Paper kaydını içe aktarır; yeni sunucu açmaz.
SQL/cache/paket/bölge/client ayrıntıları için opt-in hook veya adapter verisi gerekir.

Yeni: durum/ekonomi oracle'ı, plugin kombinasyonları, Git regresyon araması,
uzun süreli ölçüm, görsel profil matrisi ve CI JMH kapısı. Kullanım ve yeni
doğrulama sınırları: [docs/RELEASE-0.3.md](docs/RELEASE-0.3.md).
Legacy bridge/fixture 0.8.0, Agent 0.6.0; diğer altı Java/Fabric JAR 0.2.0 sürümüdür.

36 başlığın Workbench motorları, 60 işlem ve profiler için ortak telemetry zemini:
[docs/WORKBENCH-0.4.md](docs/WORKBENCH-0.4.md). Yeni gerçek oyun kabul sınırları
burada açıkça listelenir.

Türkçe locale / Windows UTF-8 düzeltmeleri ve `enslab doctor` kullanımı:
[docs/PORTABILITY-0.4.1.md](docs/PORTABILITY-0.4.1.md).

## Gereksinimler

- Python 3.11 veya üstü; çekirdek SDK harici Python paketi gerektirmez.
- Protokol botları için Node.js 22+ ve `cd bot-runtime && npm ci`.
- Piksel karşılaştırması için `pip install -e ".[visual]"`.
- **JDK 21**. `JAVA_HOME` tanımlanabilir veya `enslab --java /path/to/java` kullanılabilir.
- Sabitlenmiş ilk profil: Paper/MockBukkit **Minecraft 1.21.4**.
- Gerçek istemci için Minecraft 1.21.4 + Fabric Loader 0.16.10 + Fabric API
  0.119.3+1.21.4, çalışan grafik ortamı ve önceden hazırlanmış bir oyun kurulumu.

Minecraft istemcisi, sunucu JAR'ı, hesap veya oyun varlıkları bu pakette dağıtılmaz.

## Hızlı başlangıç: gerçek JAR'ı sunucusuz çalıştır

ZIP'i açıp proje dizininde:

```sh
python -m pip install -e .
enslab run examples/market.json --runtime-jar dist/EnsLab-MockRuntime.jar --plugin dist/EnsLab-Fixture.jar
```

Windows'ta da aynı komutlar kullanılabilir. Gerekirse `python` yerine `py`.

Bu senaryo JAR'ı yükler ve etkinleştirir, oyuncu oluşturur, `/labmenu` çalıştırır,
27 slotluk menünün 13. slotunu inceler, tıklar, menüyü kapatır ve eklentinin
gönderdiği iki mesajı doğrular. Çıktılar `.enslab/<oturum>/` altında saklanır.

```sh
python examples/agent.py
enslab inspect dist/EnsLab-Fixture.jar
```

İlk örnek `menu.html` semantik önizlemesini de oluşturur. Bu önizleme gerçek
Minecraft ekran görüntüsü değildir; resource pack font/model görünümünü taklit etmez.

## Python ile etkileşim

```python
from enslab import Lab

lab = Lab("runs")
with lab.mock("dist/EnsLab-MockRuntime.jar", ["MyPlugin.jar"]) as env:
    player = env.player("EnsisDev", create=True)
    player.command("market")
    print(player.inventory())
    player.preview(env.directory / "market.html")
    player.click(13)
    player.close_inventory()
    print(player.messages())
    env.advance(200)
    print(env.call("discover"))
```

Mock click, Bukkit `InventoryClickEvent` dağıtır. Vanilla item taşıma, ağ ve
istemci doğrulamasını üretmez. Gerçek tıklama semantiği için istemci kullanılır.

## Önceden yazılmış işlemlerin ötesine geç: canlı nesneler

```python
player_object = env.object("player", "EnsisDev")
print(player_object.methods())
print(player_object.invoke("getName"))
inventory_object = player_object.invoke("getInventory")
print(inventory_object.invoke("getSize"))

item = env.construct("org.bukkit.inventory.ItemStack",
                     ["org.bukkit.Material", "int"], ["DIAMOND", 3])
inventory_object.invoke("setItem", ["int", "org.bukkit.inventory.ItemStack"], [0, item])
player_object.release()
item.release()
inventory_object.release()
```

Root nesneleri: `server`, `player`, `world`, `plugin`. Java metot imzaları açıkça
belirtilir; overload tahmini yapılmaz. Koleksiyonlar `elements(offset, limit)` ile
sayfalanır. Handle'lar oturuma özeldir, en fazla 10.000 adet tutulur. Uzun koşularda
kullanılmayan handle'ları serbest bırakın. Paper'da tüm bu çağrılar ana thread'de
yürütülür. MockBukkit'in uygulamadığı bir API bu yolla da gerçek davranış kazanmaz.

## Sunucusuz metot çalıştırma

```python
with lab.method("dist/EnsLab-MethodRuntime.jar", "dist/EnsLab-Benchmark.jar") as env:
    print(env.call("method.list", **{
        "class": "dev.ensisdev.enslab.benchmark.SampleTarget"
    }))
    print(env.call("method.invoke", **{
        "class": "dev.ensisdev.enslab.benchmark.SampleTarget",
        "method": "calculate",
        "parameterTypes": ["long"],
        "arguments": [100]
    }))
```

Sonuç `4950` olur. Bu ortam public static metotları çalıştırır. JSON ile
çevrilebilen parametreler gerekir; harici JAR'lar `dependencies=[...]` ile verilir.
Tek çağrı süresi reflection maliyetini içerir; optimizasyon kanıtı değildir.
Instance durumları ve Bukkit bağımlılıkları için mock ortam/canlı nesneler kullanılır.

## Gerçek Paper ortamı

Minecraft EULA'sını kabul etmişseniz `accept_eula=True` ile yerel bir koşu açılır:

```python
with lab.paper(
    server_jar="paper-1.21.4.jar",
    bridge_jar="dist/EnsLab-PaperBridge.jar",
    plugins=["MyPlugin.jar"],
    accept_eula=True,
    game_port=25576,
) as env:
    print(env.capabilities())
    print(env.call("discover"))
    print(env.call("console.command", command="list"))
```

Her koşu yeni dizin kullanır. Sunucu ve RPC yalnızca loopback'e bağlanır.
Bu yerel test sunucusu `online-mode=false` kullanır. Bridge token'ı rastgele
üretilir ve çocuk sürece environment değişkeni olarak verilir.
Paper plugin'leri açılıştan önce yüklenir; hot-load/reload yapılmaz.
Kaynak kod değişikliğinden sonra yeni oturum başlatıp senaryoyu yeniden çalıştırın.

Hazır bir sunucuya bağlanmak için sunucu sürecinde `ENSLAB_PORT` ve en az
24 karakterlik `ENSLAB_TOKEN` belirleyip bridge JAR'ını yükleyin:

```python
env = lab.attach(port=38123, token="your-long-random-local-token")
```

Attach edilen sunucunun sahibi SDK değildir; `close()` o sunucuyu kapatmaz.

## Gerçek Minecraft istemcisi

`dist/EnsLab-ClientBridge-1.21.4.jar` ve Fabric API'yi oyun kurulumunun `mods`
dizinine yerleştirin. SDK, **süreç sona erene kadar açık kalan** bir başlatma
komutu dizisi alır. Shell metni veya hesap parolası almaz.

```python
client = env.launch_client(
    argv=["/path/to/foreground-minecraft-launcher", "your-launcher-specific-arguments"],
    cwd="/path/to/game-directory",
)
client.call("client.connect", host="127.0.0.1", port=25576)
client.wait_for("client.state", lambda state: state["connected"], timeout=30)
client.call("player.command", command="market")
client.wait_for("inventory.snapshot", lambda menu: menu["title"] == "Market")
client.call("inventory.click", slot=13, action="PICKUP", button=0)
client.call("inventory.close")
print(client.call("player.messages"))
print(client.call("client.screenshot", filename="market-result.png"))
```

Başlatıcı argümanları başlatıcıya özgüdür; yukarıdaki yol yer tutucudur. Mevcut
istemciyi ayrıca `lab.attach(port, token, backend="client")` ile bağlayabilirsiniz.
Süreçte `ENSLAB_CLIENT_PORT` ve `ENSLAB_TOKEN` bulunmalıdır.

İstemci kontrolü: yerel sunucuya bağlanma, komut gönderme, menü okuma/tıklama/kapatma,
bakış yönü, sınırlı süreli hareket tuşları ve gerçek framebuffer PNG'si.
Chat, oyun mesajları, actionbar, title ve subtitle alınan tarafta yakalanır.
Bossbar, ses, parçacık ve scoreboard paketlerinin gelişi ayrıca gözlenir.
`client.screen`, `client.mouse`, `client.key` ve `client.text` ekran widget
keşfi, tıklama, tuş ve metin girişi sağlar. İlk kaynak yüklemesi sürerken
bağlanmak yerine `client.state.overlay` alanının boşalmasını bekleyin.

İstemci snapshot slotları player inventory dahil tüm screen handler'ı kapsar;
sunucu snapshot'ında top inventory ve player inventory ayrı tutulur.

## Ajanlara MCP bağlantısı

MCP destekleyen ajanınızda sunucu komutu:

```json
{
  "mcpServers": {
    "enslab": {
      "command": "python",
      "args": ["-m", "enslab", "--root", "/absolute/path/to/runs", "mcp"],
      "env": {"JAVA_HOME": "/absolute/path/to/jdk-21"}
    }
  }
}
```

Araçlar: `enslab_inspect`, `enslab_start`, `enslab_call`, `enslab_client`,
`enslab_report`, `enslab_stop`. `enslab_start` sonucundaki session kimliğiyle
sonraki çağrılar yapılır. `backend`: `mock`, `paper`, `method`.

```json
{
  "backend": "mock",
  "options": {
    "runtime_jar": "/absolute/path/EnsLab-MockRuntime.jar",
    "plugins": ["/absolute/path/MyPlugin.jar"]
  }
}
```

MCP süreci kapandığında sahip olduğu sunucular/istemciler kapatılır. Her durumda
ajan önce `capabilities`, ardından `discover` sorgulamalıdır.

## Performans ve gözlem

- `events(after=...)`: sınırlı olay günlüğü; eski kayıtlar düşerse `truncated` görünür.
- `metrics`: heap, thread sayısı, GC ve gözlenen tick aralıkları.
- Tick aralığı **MSPT değildir**. SDK çağrı süresi de transport'u içerir.
- `env.jfr_start(jcmd=".../jcmd", duration_seconds=30)` / `env.jfr_stop(...)`:
  mock/Paper köprüsü üzerinden gerçek JFR kaydı. Bu ortamlarda attach soketi
  gerekmez; method runtime için jcmd fallback'i vardır.
- `lab.paper(..., agent_jar="dist/EnsLab-Agent.jar", trace_package="my.plugin.")`:
  seçilen paketin metotlarını ölçen Byte Buddy agent. `method-trace.jsonl` üretir;
  trace ek yük oluşturur ve tek başına mikrobenchmark yerine geçmez.
- `with env.spark_profile() as evidence:` profil başlatır, yerel spark dosyasını
  toplar ve sıcak metotları çözümler. `enslab spark profile.sparkprofile` veya
  `enslab_spark` MCP aracı protobuf/gzip ve canonical JSON girdilerini okur.

JMH ile ölçüm:

```sh
java -jar dist/EnsLab-Benchmark.jar -prof gc -rf json -rff before.json
```

Hazır adapter `public static long method(long)` imzasını destekler. Başka bir
JAR'daki metodunuz için:

```sh
java -Denslab.target.class=dev.example.Calculator -Denslab.target.method=calculate -cp "dist/EnsLab-Benchmark.jar:MyPlugin.jar" org.openjdk.jmh.Main -prof gc -rf json -rff before.json
```

Windows classpath ayırıcı `;` olur. Bağımlılık JAR'larını da classpath'e ekleyin.
MethodHandle çağrı maliyeti ölçüme dahildir; başka imzalar için açık JMH fixture'ı yazılır.

```python
from enslab.performance import compare_jmh, budget_score
print(compare_jmh("before.json", "after.json"))
print(budget_score({"ns_per_op": 120}, {"ns_per_op": 200}))
```

Ölçülmeyen metriğe puan verilmez. Puan yalnızca seçilen bütçeye uyumu belirtir;
eklenti doğruluğu veya evrensel kalite notu değildir. Karşılaştırma aynı makine,
JDK ve ayarlarda yapılmalıdır. `verification/jmh-smoke.*` kısa smoke koşusudur,
yayınlanabilir performans iddiası değildir.

## Kaynaktan derleme

```sh
python scripts/build.py
python scripts/build.py --with-client
python -m unittest discover -s tests -v
```

SDK'yı önce `pip install -e .` ile kurun. Gradle Wrapper depoları internetten
indirir; JDK 21 gerekir. İstemci modülü varsayılan build'e dahil değildir.
Unix-domain socket kullanamayan ortamlarda istemci için alternatif:

```sh
python scripts/build_client_portable.py --java-home /path/to/jdk-21
```

Bu alternatif resmi Minecraft bağımlılıklarını indirip Yarn/Tiny Remapper ile
derler; oyun binary'lerini release'e eklemez. Build cache tekrar kullanılabilir.

## Çalıştırma sınırları

Çocuk JVM ayrı süreçtir; **işletim sistemi güvenlik sandbox'ı değildir**. Yüklenen
JAR normal yerel kod yetkileriyle çalışır. Bilinmeyen JAR'lar için projeyi ayrı bir
container/VM içinde çalıştırın. Object bridge oturumun API'lerine geniş erişim sağlar.

Kaynak olmayan JAR'dan bütün davranışları, doğru girdileri veya tüm senaryoları
otomatik çıkarmak garanti edilmez. EnsLab sınırlı menü keşfi, seed ile girdi
üretimi, hata küçültme ve aday değişiklikleri doğrulayan deney motoru içerir.
İş kurallarını ve kod değişikliği adaylarını bağlı ajan tanımlar; gömülü bir LLM
ve otomatik production merge yoktur.

## Gelişmiş deneyler ve gerçek oyun doğrulaması

[docs/ADVANCED.md](docs/ADVANCED.md), [docs/SCOPE.md](docs/SCOPE.md) ve
[docs/STATUS.md](docs/STATUS.md) tamamlanan kapsamı ve doğrulama kanıtlarını açıklar.

- `enslab experiment examples/optimization.json --output ../optimization-run`
- `enslab mutate mutations.json --output ../mutation-run`
- `enslab provision paper --cache ../enslab-cache`
- `python scripts/validate_game.py --help`

Deney çıktısı kaynak projenin dışında olmalıdır. Windows'ta deney planındaki
`./gradlew` komutunu `gradlew.bat` olarak düzenleyin.

## Lisans

EnsLab kaynak kodu MIT. Üçüncü taraf bileşenler kendi lisanslarına tabidir;
`docs/THIRD_PARTY.md` ve `third-party-notices/` içeriğine bakın.
