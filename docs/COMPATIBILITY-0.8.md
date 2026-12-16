# EnsWright 0.8 — 1.8'den güncel sürüme

EnsWright artık Minecraft 1.8'den sağlayıcının güncel sürümüne kadar sürüm
keşfi, JAR hazırlama, Java seçimi, süreç kontrolü ve kabul kaydı sunar.
Bu sürümün sorgu anındaki üst sınırı **26.3**, kapsamı **75 oyun sürümü ×
8 istenen sunucu ailesi = 600 kullanılabilirlik hücresi**. Bu sayı 600 başarılı
oyun testi değildir. `runtime.coverage` canlı sorgudur; paket içindeki JSON
aynı sorgunun tarihli görüntüsüdür. Eksik fork sürümü başka yazılımla doldurulmaz.

## Sunucu aileleri

| İstek | Sağlayıcı / yürütme yolu | Sınır |
|---|---|---|
| Paper | Resmî Paper Fill API, eski Paperclip ön indirme | Yalnızca yayımlanmış build'ler |
| Purpur | Resmî Purpur API | 1.8 gibi yayımlanmamış hedefler mevcut sayılmaz |
| Leaf | Resmî Leaf v2 API, SHA-256 | Experimental build için açık `allow_experimental` gerekir |
| Bukkit | `craftbukkit` takma adı, resmî Spigot BuildTools | Bukkit API JAR'ı sunucu diye başlatılmaz |
| Spigot | Resmî BuildTools veya kullanıcı JAR'ı | Revizyon, Git, uygun JDK ve derleme gerekir |
| Folia | Resmî Fill API; agent veya native JFR | Legacy/modern Bukkit RPC bridge açılmaz; region ownership adapter tamamlanmış değildir |
| Velocity | Resmî Fill API + proxy/backend şablonu | Proxy build sürümü Minecraft protokolünden ayrıdır |
| BungeeCord | Resmî Jenkins, sayısal build sabitleme | `bungeecords` takma adı kabul edilir |

Önceki Vanilla, Fabric, Waterfall ve harici Canvas/Forge/NeoForge/Quilt/custom
yolları korunur: toplam 16 aile tanımı. Tanım bulunması yerel adapter veya oyun
kabulü bulunduğu anlamına gelmez.

## Gerçek kabul kapsamı

Ham sonuçlar `verification/v0.8/`, kısa makine indeksi
`python/enswright/assets/runtime_acceptance08.json` içindedir. Her build ve hash
kendi kaydında sabittir; sonraki `latest` build'e kabul aktarılmaz.

| Gerçek koşu | Doğrulanan akış |
|---|---|
| Paper 1.8.8 / 1.12.2 / 1.16.5, Java 8 | Legacy bridge; bot bağlantısı; 27 slot menü; satın alma; eşya; kapanış mesajı |
| CraftBukkit / Spigot 1.8.8, Java 8 | Resmî kaynaklardan derleme; aynı gerçek protokol ve menü akışı |
| Leaf 1.21.8, Java 21 | Modern bridge; bot menü akışı; otomatik ölçüm/JFR |
| Paper / Leaf / Folia 26.3, Java 25 | Hazır sunucu; konsol; native JFR ve analiz |
| BungeeCord build 2107, Java 21 | Proxy açılışı; konsol; agent/JFR |
| Velocity 3.4.0-SNAPSHOT / 4.3.0 ve BungeeCord 2107 | Her biri Paper 1.8.8 ve 1.21.11'e bağlanan botla menü/tıklama/mesaj; toplam 6 rota |

Proxy testleri yerel offline `forwarding=none` içindir. Premium giriş, modern
forwarding ve UUID aktarımı kabulü değildir. Aradaki her protokol ayrıca koşulmuş
sayılmaz. Önceki Purpur/Paper/Folia kabul kayıtları 0.7 ve 0.6 dizinlerinde korunur.

**26.3 oyuncu testi henüz yok:** paketli minecraft-protocol 1.68.0'ın açıkladığı
son bot protokolü 26.1'dir. Güncel sunucunun native JFR testinin geçmesi bot,
MockBukkit veya grafik istemci desteği anlamına gelmez. Grafik Fabric bridge ve
MockBukkit runtime hâlâ 1.21.4 hedefine aittir.

## Java ve ölçüm seçimi

| Minecraft | Varsayılan JDK |
|---|---|
| 1.8–1.16.5 | 8 |
| 1.17.x | 16 |
| 1.18–1.20.4 | 17 |
| 1.20.5–1.21.x | 21 |
| 26.x | 25 |

Bu bantlar başlangıç politikasıdır; fork/build gereksinimi ayrıca geçerlidir.
1.8–1.11 için Java 8 üst sınırı, 1.12–1.16 için Java 16 üst sınırı uygulanır.
Gerekli olduğunda bilinçli `allow_java_mismatch=True` seçilebilir.
`runtime.start` içindeki `java_runtimes={"8":"/jdk8/bin/java",...}` veya
`ENSWRIGHT_JAVA8`, `ENSWRIGHT_JAVA16`, `ENSWRIGHT_JAVA17`, `ENSWRIGHT_JAVA21`, `ENSWRIGHT_JAVA25`
değişkenleri ile seçilir. JDK'lar pakete gömülü değildir.

Java 8 legacy bridge gerçek heap/thread ve Bukkit durumunu verir; JFR, agent
hook'u veya MSPT uydurmaz. Java 8 `console` modu yalnızca süreç kontrolüdür;
`profile=null`, `coverage=null`, `measurements_available=false` döner. Java 11/16
native JFR kaydı analiz edilirken `analysis_java` ile JDK 17+ seçilmelidir.
Java 25'te auto modu native JFR kullanır; eski agent hook kabulü Java 25'e
aktarılmaz.

1.16.5'te iptal edilen plugin tıklamasının transaction onayı gelmeyebilir.
Bot işlemi varsayılan olarak hata verir. Açık `allowUnconfirmed=true` seçilirse
yalnızca bu onay zaman aşımı `confirmation=timed-out` olarak döner; kabul testi
başarı için ayrıca sunucudaki eşya, event ve mesajları doğrular. Gerçek transaction
reddi bastırılmaz; gönderilmiş paket başarılı satın alma diye sunulmaz.

Legacy bridge Java 8 bytecode ile derlenir. İşlemler ana Bukkit thread'inde
yürür. Destek: capabilities, scenario.begin, player.list/command/state,
inventory.snapshot/close, console.command, events, metrics, report. Gerçek
tıklama protokol botuyla yapılır. Arbitrary reflection veya Folia thread
taklidi yoktur. Etkin RPC işlemleri her zaman `capabilities` ile sorgulanır.

## Kullanım

```sh
enswright profiles --family bukkit --game-version 1.8.8
enswright profiler examples/runtime-coverage.json
enswright provision leaf --version 1.21.8 --allow-experimental --cache .enslab-downloads
enswright provision bungeecord --version latest --cache .enslab-downloads
enswright provision spigot --version 1.8.8 --build-java /jdk8/bin/java --cache .enslab-downloads
```

`enswright profiles` sayfalıdır; `--limit` ve `--offset` ile devam edilir. MCP
`enswright_profiles` aynı filtreleri sunar. Profiler toplam 47 işlem, MCP 24 araçtır.

```python
from enswright import Lab
from enswright.runtimes import prepare, start

lab = Lab('.enswright', '/jdk8/bin/java')
prepared = prepare('paper', '1.8.8', '.enslab-downloads', 'fresh-server',
                   accept_eula=True, plugins=['my-plugin.jar'])
launched = start(lab, prepared['manifest'], mode='legacy',
                 legacy_bridge='dist/EnsWright-LegacyBridge.jar', ready_timeout=180)
session = lab.sessions[launched['session']]
print(session.capabilities())
print(session.call('player.list'))
lab.close()
```

Proxy hazırlarken `backends={"lobby":"127.0.0.1:25566"}` verilir. Şablon yalnızca
yerel uçları kabul eder. Backend'in eklenti yüklemesi proxy klasörüne yapılmaz.
Uçtan uca çalıştırılabilir örnek: `scripts/validate_proxy_routes.py --help`.

BuildTools önce `runtime.build.plan`, sonra `runtime.build.run` ile de kullanılabilir.
Plan resmî revision refs ve BuildTools build numarasını sabitler. Yeni çalışma
dizininde native Git ile bu commit'ler checkout edilir; Maven deposu izoledir.
Eski CraftBukkit revizyonunda BuildTools ara remapped dosyayı sonuç üzerine
yazarsa, yalnızca aynı derlemenin tamamlanmış ve doğru Main-Class içeren kesin
Maven çıktısı alınır. İndirilen sunucu JAR'ları dağıtım ZIP'ine konmaz.

Derleme makinesinin HTTPS proxy/truststore ayarı gerekiyorsa `build_jvm_args`
veya build.run `jvm_args` ile açık JVM `-D...` seçenekleri verilebilir. Maven
alt sürecine ağ ayarları aktarılır. Java/sürüm/sertifika kontrolü kapatılmaz.

Resmî kaynaklar: [BuildTools](https://www.spigotmc.org/wiki/buildtools/),
[Leaf](https://www.leafmc.one/en/download),
[Paper downloads](https://docs.papermc.io/misc/downloads-service/),
[Velocity compatibility](https://docs.papermc.io/velocity/server-compatibility/).
