# RedstoneTest 0.11 — her içerik türü, her sunucu ailesi

0.11, RedstoneTest'i "plugin çalıştırma laboratuvarı"ndan Minecraft sunucusunun yüklediği **her şeyi**
test edebilen bir araca genişletir: plugin, mod, data pack, resource pack, Skript, `.mcfunction`,
YAML/JSON/TOML ayarları. Statik denetim (`lint`) ile gerçek sunucu açılışı (`smoke`) birbirini tamamlar:
lint hatayı önceden tahmin eder, smoke gerçekten yüklendiğini kanıtlar.

## Sunucu aileleri (23 tanım)

| Aile | Kaynak | Not |
|---|---|---|
| Paper, Folia, Velocity, Waterfall | PaperMC Fill API, SHA-256 | |
| Purpur | Purpur API | MD5 bütünlük |
| Leaf | Leaf API | |
| Pufferfish | Resmî Jenkins | Her hat için yalnız son build yayımlanır (1.17.1, 1.18.2, 1.19.4, 1.20.4, 1.21.x) |
| Spigot, CraftBukkit | Resmî BuildTools | Yerelde derlenir |
| BungeeCord | md-5 Jenkins | |
| Vanilla | Mojang manifest, SHA-1 | |
| Fabric | Fabric meta | |
| **Forge** | Forge Maven + `.sha256`, resmî installer | 1.1 → 26.3; 1.7.10–1.9.4 koordinat biçimi dahil |
| **NeoForge** | NeoForged Maven + `.sha256`, resmî installer | 1.20.2 → 26.3 |
| **Quilt** | Quilt meta, resmî installer | Kararlı loader varsayılan |
| **Mohist** (hibrit) | Mohist API + `fileSha256` | Plugin + Forge modu birlikte; build yayımlanmamış sürümler mevcut sayılmaz |
| **Arclight** (hibrit) | GitHub sürümleri, varsa GitHub `sha256` digest | `loader` = forge / neoforge / fabric |
| **SpongeVanilla** | Sponge indirme API'si + SHA-1 | Varsayılan önerilen build; Sponge plugin'leri `mods/` içine |
| Canvas, custom | Çağıranın JAR'ı / argv | |

`runtimes.versions(<aile>)` her sağlayıcıdan canlı listeyi döndürür. Liste bir kabul listesi değildir;
yayımlanmamış bir build başka bir build ile **doldurulmaz**.

Installer'lı aileler (`forge`, `neoforge`, `quilt`) `prepare` sırasında resmî installer'ı çalışma dizininde
çalıştırır ve ürettiği gerçek başlatma argümanlarını (`@libraries/.../win_args.txt` veya eski
`forge-*.jar`) manifest'e yazar. `installer_java` ile installer'ın Java'sı seçilir.

## Java

`enslab java 8 17 21 25 --cache <dizin>` (veya `jdks.runtimes(cache)`) Adoptium'dan Eclipse Temurin JDK'larını
yayımlanan SHA-256 ile doğrulayıp güvenli şekilde açar. Sonuç doğrudan `runtimes.start(java_runtimes=...)`'a
verilir; 1.8 sunucuları Java 8, 26.x sunucuları Java 25 ile açılır.

## İçerik denetimi — `enslab lint`

```sh
enslab lint MyPlugin.jar --version 1.20.4 --family paper
enslab lint pack.zip --version 1.21.4 --cache .enslab-downloads   # pack formatı Mojang JAR'ından
enslab lint scripts/shop.sk
```

| Tür | Denetlenenler |
|---|---|
| plugin.yml | Zorunlu anahtarlar, main sınıfı JAR'da var mı, `api-version` hedeften yeni mi (1.13 öncesi sunucular yok sayar), kendine bağımlılık, komut/izin şeması, yazım hatası öneren bilinmeyen anahtar |
| paper-plugin.yml | `api-version` zorunlu, descriptor'da komut yasağı, bağımlılık fazları ve `load` değerleri |
| bungee.yml, velocity-plugin.json | Zorunlu alanlar, Velocity id biçimi, main sınıfı |
| fabric.mod.json / quilt.mod.json | id biçimi, ortam (`client` modu sunucuda yüklenmez), mixin config'i JAR'da mı, **minecraft bağımlılığı hedef sürüme uyuyor mu** (Fabric aralık söz dizimi) |
| mods.toml / neoforge.mods.toml | Zorunlu alanlar, modId biçimi, **Maven sürüm aralığı** hedefe uyuyor mu, NeoForge'da `mandatory` yerine `type` |
| Çoklu yükleyici JAR'ları | Yalnız hedef ailenin okuduğu metadata bağlayıcıdır; 1.13 öncesi Forge `mcmod.info`, sonrası `mods.toml` okur |
| Data pack | 1.13 öncesi desteklenmez; **1.21 klasör yeniden adlandırmaları** (functions → function …); küçük harf yolları; pack formatı; `.mcfunction`'da baştaki `/` |
| Resource pack | 1.11+ küçük harf kuralı, PNG imzası (büyük dosyalarda yalnız başlık okunur), pack formatı |
| JSON | Pack içindeki dosyalarda Minecraft'ın esnek okuyucusu taklit edilir: yorum, tırnaksız anahtar, sondaki virgül **uyarı**dır, gerçek bozukluk hata |
| YAML | Yinelenen anahtar (satır numarasıyla), girintide sekme, UTF-8 dışı kodlama, U+FFFD bozulması, BOM |
| Skript | Bölüm başına sabit girinti, tab/boşluk karışımı, gövdesiz başlık, kapanmamış dize, `{değişken}` dengesi, `%` dengesi, `trigger:`'sız komut, 2.10+ `using`/`example:` |
| Sınıf sürümü | JAR'ın gerektirdiği Java, hedef sürümün tipik Java'sından yeniyse uyarı |

Pack formatı ve protokol tahmin edilmez: `content.version_facts()` Mojang'ın sunucu JAR'ındaki `version.json`'u okur.

**Gerçek dünya doğrulaması:** Modrinth'in en çok indirilen 120 içeriği (plugin, Fabric/Forge/NeoForge modu,
data pack, resource pack; 1.8.9, 1.12.2, 1.20.1, 1.21.4, 26.3) ve SkriptLang'in 12 resmî örnek script'i sahte
hata vermeden denetlendi. Kalan bulgular gerçek sorunlardır (ör. 1.13 öncesine listelenmiş data pack'ler,
Java 25 ile derlenmiş WorldEdit 7.4.6'nın Java 21 sunucuda çalışmayacağı).

## Gerçek açılış — `content_runtime.smoke`

```python
from enslab.content_runtime import smoke
from enslab.jdks import runtimes
report = smoke("paper", "1.21.4", ".enslab-downloads", "runs/demo", accept_eula=True,
               plugins=["MyPlugin.jar"], datapacks=["pack.zip"], scripts=["shop.sk"],
               files={"plugins/MyPlugin/config.yml": "debug: true\n"},
               commands=[{"command": "myplugin reload", "expect": "Reloaded"}],
               java_runtimes=runtimes(".enslab-downloads"))
```

Akış: hazırla (installer gerekiyorsa çalıştır) → içeriği yerleştir → doğru Java ile başlat → hazır satırını
bekle → Bukkit ailelerinde `plugins`, modlarda yükleyici günlüğü, data pack'lerde `datapack list`, Skript'te
`sk reload all` hata çıktısı → çağıranın komutları ve beklenen çıktıları → günlükteki hataları içeriğe bağla →
durdur. Skript `skript=True` veya script verildiğinde SkriptLang'in yayımladığı destek aralıklarına göre indirilir
(1.19.4–1.20.3 → 2.11.2, 1.20.4 → 2.13.2, 1.21.0–1.21.4 → 2.14.3, 1.21.5–26.3 → 2.17.1); 1.19.4 öncesi için
`skript_version` açıkça verilmelidir.

MCP: `enslab_lint`, `enslab_smoke`, `enslab_java`.

## Protokol botları ve proxy ağları

- `bot.create`: `brand`, `channels`, `version` (1.8 → 26.1) ve forced-host yönlendirmesi için `virtualHost`.
  1.13 öncesi botlar kanalları gerçek eski istemciler gibi `REGISTER` ile kaydeder.
- `bot.createMany` (eşzamanlı giriş yoğunluğu), `player.state.kick`, `sign.state` / `sign.respond`.
- `runtimes.prepare`: Velocity `forced_hosts`, `proxy_options` (`advanced.login-ratelimit` gibi bölümlü
  anahtarlar), `server_options` (`max-players` …), `forwarding='modern'` (Paper 1.13–1.18 `paper.yml`,
  1.19+ `paper-global.yml`; 1.13 öncesinde açık hata).

## Sınırlar

- En güncel yayımlanmış sürüm 26.3'tür; npm'deki son minecraft-protocol (1.68.0) en fazla 26.1 botu destekler.
- Lint statik kanıttır; Skript ve `.mcfunction` denetimleri gerçek ayrıştırıcı değildir — kesin sonuç `smoke`'tur.
- Hibrit sunucular (Mohist, Arclight) ve Sponge, çalışma anında ek kütüphane indirir; ilk açılış uzundur.
- Botlar mod yüklü istemci değildir: Forge/Fabric el sıkışması, gerçek dil dosyası ve istemci davranışı yoktur.
