# EnsWright 0.7 — çok sürüm ve sunucu türü

Runtime sağlayıcıları SDK, CLI ve MCP'ye bağlandı. 154 Python testi geçti; atlama yok. 14 tür tanımı, 50 seçili profil,
44 profiler işlemi ve toplam 24 MCP aracı var. Profil sayısı, doğrulanmış sunucu
sayısı değildir. Gerçek kabul indeksi `python/enswright/assets/runtime_acceptance.json`
ve ayrıntılı kayıtlar `verification/v0.7/servers/` altında bulunur.

## Türler ve destek düzeyleri

| Tür | İndirme/hazırlama | Başlatma ve ölçüm | Bukkit bridge |
|---|---|---|---|
| Paper | Resmi Fill v3 + SHA-256 | Agent veya native JFR | Tam eşleşen kabul edilmiş 1.21.x build'lerinde auto |
| Purpur | Resmi API + upstream MD5, yerel SHA-256 | Agent veya native JFR | Kabul edilmiş 1.21.x build'lerinde auto |
| Folia | Resmi Fill v3 + SHA-256 | Agent region/packet veya native JFR | Desteklenmez; sahiplik router'ı eklenmedi |
| Velocity | Resmi Fill v3 + SHA-256 | Proxy konsolu ve JVM ölçümü | Bukkit API değildir; yüklenmez |
| Waterfall | Resmi Fill v3 + SHA-256 | Legacy proxy launch adayı, doğrulanmadı | Yüklenmez |
| Vanilla | Mojang version manifest + SHA-1 | Bot/console/JVM ölçümü | Plugin yüklemez |
| Fabric server | Resmi launcher + loader metadata/cache | Bot/console/JVM ölçümü | Bukkit plugin yerine mods |
| Canvas, Spigot, CraftBukkit | Kullanıcının yerel JAR'ı | Harici launch yolu; bu build'ler test edilmedi | Otomatik yüklenmez |
| Forge, NeoForge, Quilt | Yerel launch dosyaları ve açık argv | Argfile/installer sonrası komut yolu; modpack kabulü yok | Otomatik yüklenmez |
| custom | Yerel JAR veya launch dosyaları | Kullanıcının açık komutu | Yok |

Harici tür adları o yazılıma özgü native API adapter'ı olduğu anlamına gelmez.
Forge/NeoForge installer JAR'ını oyun sunucusu sanıp otomatik çalıştırmayın; kurulmuş
launch argfile ve gereken libraries dosyalarını açıkça sağlayın. Waterfall legacy
olarak etiketlenir. Hiçbir oyun/proxy/mod binary'si dağıtım paketine dahil edilmez.

## Gerçek kabul matrisi

Aşağıdaki 12 tuple bu sürümde gerçek JVM/sunucu koşusundan geçti:

| Sunucu | Sürüm | Yol | Kanıtlanan işlem |
|---|---|---|---|
| Paper | 1.20.4 | Agent | Hazır sunucu, bot bağlantısı/komut, JFR |
| Paper | 1.21.1, 1.21.8 | Bridge + Agent | Botla fixture menü/tıklama/kapanış/mesaj; listener/task/packet/world |
| Purpur | 1.20.6 | Agent | Hazır sunucu, bot bağlantısı/komut, JFR |
| Purpur | 1.21.4, 1.21.8, 1.21.11 | Bridge + Agent | Botla fixture menü/tıklama/kapanış/mesaj; listener/task/packet/world |
| Folia | 1.21.8 | Agent | Bot, console, gerçek region/packet ölçümü |
| Velocity | 3.4.0-SNAPSHOT | Agent | Proxy ready, console info, JFR; backend forwarding/login testi yok |
| Vanilla | 1.20.4 | Native JFR | Hazır sunucu, bot/komut ve agent'sız JFR |
| Vanilla | 1.21.8 | Agent | Hazır sunucu, bot/komut ve JFR |
| Fabric | 1.21.8 / loader 0.17.2 / installer 1.1.0 | Agent | Hazırlanmış loader cache, sunucu, bot/komut ve JFR; modpack/grafik testi yok |

Exact build numaraları, binary hash'leri, mode ve ölçülen hook kategorileri kabul
indeksinde tutulur. Önceki 0.6 Paper 1.21.4/1.21.11 ve Folia 1.21.11 kayıtları
korunur. Yeni hazırlama yolu bu önceki build'leri yeniden sertifikalandırmış sayılmaz.
Otomatik bridge seçimi exact family/version/build eşleşmesi kullanır. Başka bir
build'de veya plugin'de aynı sonuç garanti edilmez. Explicit `mode='bridge'`, aday
Paper/Purpur 1.21.x sürümlerini denemek içindir; başarısızlık görünür kalır.

## Sürüm keşfi ve binary çözümleme

```sh
enswright profiles
enswright profiler examples/runtime-catalog.json
enswright profiler examples/runtime-versions.json
enswright provision purpur --version 1.21.8 --cache .enslab-downloads
enswright provision folia --version 1.21.8 --cache .enslab-downloads
enswright provision velocity --version 3.4.0-SNAPSHOT --cache .enslab-downloads
enswright provision vanilla --version 1.20.4 --cache .enslab-downloads
```

`enswright_provision` MCP aracına aynı türler eklendi. Fabric grafik istemcisi için eski
`kind='client'` korunur; yeni `kind='fabric'` **sunucudur**. Grafik client bridge hâlâ
1.21.4'tür. `--build` Fill/Purpur build seçimi içindir. Çözülen build id'leri tüm
sağlayıcılarda string tutulur; `latest` başlatma sırasında yeniden çözülmez.

SDK/MCP üzerinden:

```python
from enswright import Lab
lab = Lab('.enswright')
try:
    p = lab.profiler
    print(p.call('runtime.versions', family='paper'))
    artifact = p.call('runtime.resolve', family='purpur', version='1.21.8',
                      cache='.enslab-downloads', build='2497')
    print(artifact['sha256'], artifact['integrity'])
finally:
    lab.close()
```

Seçili profil örnekleri 1.20.4, 1.20.6, 1.21.1, 1.21.4, 1.21.8, 1.21.11,
26.1.2 ve 26.2'yi kapsar. Her sağlayıcının her tuple'ı yayınladığı iddia edilmez.
Canlı `runtime.versions` sonucu yalnızca yayınlanmış sürümleri listeler; kabul kanıtı
değildir. Bu turun discovery snapshot'ı `verification/v0.7/provider-discovery.json`.

Fill'de non-STABLE build için açık `allow_experimental=True` gerekir. İstenen sürüm
bulunamazsa sessizce başka Minecraft sürümüne geçilmez. Purpur'un upstream MD5'i
bütünlük kontrolüdür; güçlü imza/authenticity kanıtı diye sunulmaz. Her artifact'ın
yerel SHA-256'sı ayrıca kaydedilir. Fabric launcher endpoint'i upstream digest
vermediğinden bu dosya yalnızca HTTPS + yerel hash olarak etiketlenir; loader
kütüphaneleri metadata'da sunulan digest ile indirilir. Mojang SHA-1'i legacy upstream
bütünlük hash'idir. Metadata okumaları geçici 429/5xx ve bağlantı hatalarında sınırlı
tekrar yapar; kalıcı hata başarıya çevrilmez.

## Hazırla, doğrula, başlat

```python
from enswright import Lab
lab = Lab('.enswright')
try:
    p = lab.profiler
    prepared = p.call('runtime.prepare', family='purpur', version='1.21.8',
        cache='.enslab-downloads', output='runs/purpur-new', accept_eula=True,
        plugins=['MyPlugin.jar'])
    manifest = prepared['manifest']
    print(p.call('runtime.verify', manifest=manifest))
    started = p.call('runtime.start', manifest=manifest,
        agent='dist/EnsWright-Agent.jar', bridge='dist/EnsWright-PaperBridge.jar',
        mode='auto', ready_timeout=180)
    print(started)
    if started['mode'] == 'bridge':
        server = lab.sessions[started['session']]
        print(server.capabilities())
        # Senaryo/oyuncu işlemleri burada.
        server.close()
        p.call('hooks.import', path=str(server.directory/'hooks.jfr'),
               status=str(server.directory/'hooks-status.json'))
    else:
        capture = started['capture']
        p.call('process.send', capture=capture, text='list')
        p.call('process.stop', capture=capture)
        print(p.call('process.collect', capture=capture))
finally:
    lab.close()
```

Oyun sunucularında EULA için gerçek boolean `True` gerekir; proxy'lerde EULA dosyası
yazılmaz. Başlatma shell üzerinden yapılmaz. `plugins`/`mods` ayrımı uygulanır;
Vanilla'ya Bukkit plugin'i veya Paper'a mod dosyası verilirse hazırlama reddedilir.
Yeni çıktı dizini gerekir. Dosyaların hash'leri `enswright-runtime.json` içinde tutulur;
yol kaçışı, duplicate hedef, symlink escape ve değiştirilmiş bildirilmiş girdiler
verify sırasında reddedilir. Yapılandırma/oyun verisi sunucu tarafından değişince
temiz bir hazırlama yapın. Bu manifest bir sandbox değildir: eklenen dosyalar ve
harici argv referansları güvenlik izolasyonu sağlamaz.

Default sunucular loopback/offline yerel test ayarlarıyla, Velocity açık local bind
ve forced-hosts bölümüyle hazırlanır. `game_port` verilebilir; boş port seçimi kalıcı
port rezervasyonu değildir. Auto bridge yolu hazırlanmış binary/plugin'leri Lab'ın
yeni Paper oturum dizinine taşır; dönen gerçek session directory kullanılmalıdır.
`mode='agent'` bridge kurmaz. `mode='native'` agent gerektirmez. `ready_timeout=0`
yalnızca başlatır ve `ready=False` döndürür; pozitif süre hazır log satırını bekler.
Log hazır sinyali tek başına bir plugin senaryosu kabulü değildir. Başarısız ready
bekleyişinde sahip olunan süreç kapatılır. `process.stop` ve `process.collect` ayrı
adımlardır; Lab kapanması collection'ı otomatik yapmaz.

Hazırlama matrisi `runtime.matrix(plan={cases:[...]}, output='new-matrix')` en fazla
64 case alır. Çıktısının scope'u **preparation-only**'dir. Gerçek kabul için:

```sh
python scripts/validate_runtimes.py --plan examples/runtime-acceptance.json --cache .enslab-downloads --runs .enslab-game-runs/my-new-run --output verification/my-runtime-run --java /absolute/path/to/java --accept-eula --bots
```

Bu komuttaki EULA flag'ini yalnızca EULA'yı kabul ettiyseniz kullanın. Botlar için
`cd bot-runtime && npm ci` gerekir. Her case temiz runtime dizini kullanır.

## Fabric ve harici launch dosyaları

Fabric hazırlığı, resmi launcher'ın `.fabric/server` cache sözleşmesini pinned
game/loader metadata'sıyla doldurur. Minecraft server JAR'ı ve gereken loader
kütüphaneleri Python HTTPS transport üzerinden indirilir. Launcher entry point'i
korunur; değiştirilen Fabric kodu dağıtılmaz. `bootstrap=False` bu ön hazırlığı
kapatır; Java'nın ilk açılışta indirme erişimi gerekir. Fabric API ve modlar ayrıca
`mods=[...]` ile sağlanır; boş loader kabulü bir modpack kabulü değildir.

Forge/NeoForge/Quilt veya başka kurulmuş sunucu için:

```python
prepared = p.call('runtime.prepare', family='neoforge', version='1.21.8',
    cache='.enslab-downloads', output='runs/neoforge-new', accept_eula=True,
    launch_files=[
        {'path':'installed/user_jvm_args.txt', 'target':'user_jvm_args.txt'},
        {'path':'installed/libraries/example/unix_args.txt', 'target':'libraries/example/unix_args.txt'},
        # Argfile'ın referans verdiği bütün JAR/dosyaları da açıkça sağlayın.
    ], argv=['@{runtime}/user_jvm_args.txt', '@{runtime}/libraries/example/unix_args.txt', 'nogui'])
```

Bu örnek template'tir; mevcut kurulumunuzun gerçek dosya yollarını kullanın. Eksik
installer/dependency/argfile tamamlanmış sayılmaz. Harici JAR için `jar='...'` ve
isteğe bağlı beklenen `sha256='...'` verilebilir. Bilinen dağıtım adı dosyanın gerçekten
o dağıtım olduğuna dair otomatik doğrulama değildir; yerel hash/origin açık tutulur.

## Java ve kabul sınırları

Mojang `javaVersion` bilgisi varsa kullanılır. Paper/Purpur/Folia 1.20..1.21.11 için
konservatif Java 21 politikası; 26.x için Java 25; Velocity 4.x için Java 25 uygulanır.
Bu, harici modpack'in gerçek gereksinimlerini keşfetmez. `Lab(java=...)` veya
`runtime.start(java=...)` seçilebilir; bridge yolu Lab.java kullanır. Göreli Java
executable yolları subprocess çalışma dizini değişmeden önce mutlaklaştırılır.
Bilerek farklı bir Java denemesi için `allow_java_mismatch=True` vardır; bunun
uyumluluk garantisi olmadığı açık kalır.

Java 25+ auto modu **native JFR** seçer. Bundled Byte Buddy hook'ları bu platformda
kabul edilmediğinden agent mode otomatik denenmez. Native mod doğrudan JDK JFR
başlatır; kapatmadan önce jcmd snapshot dener, attach kullanılamazsa çıkış kaydını
bekler. Plugin/paket/bölge hook kapsamı **None** kalır; örneklerden sahte sahiplik
üretilmez. Native mod Java17 fixture ve Java21 Vanilla 1.20.4'te doğrulandı.
**Java25/26.x gerçek oyun koşusu bu turda yapılmadı.** Politika/unit desteği actual
server kabulü olarak etiketlenmez.

Referanslar:
- https://docs.papermc.io/misc/downloads-service/
- https://docs.papermc.io/paper/getting-started/
- https://docs.papermc.io/velocity/getting-started/
- https://purpurmc.org/docs/purpur/
- https://fabricmc.net/use/server/
- https://wiki.fabricmc.net/install
