# EnsWright 0.11 — her içerik türü, her sunucu ailesi

0.11, EnsWright'i "plugin çalıştırma laboratuvarı"ndan Minecraft sunucusunun yüklediği **her şeyi**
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

`enswright java 8 17 21 25 --cache <dizin>` (veya `jdks.runtimes(cache)`) Adoptium'dan Eclipse Temurin JDK'larını
yayımlanan SHA-256 ile doğrulayıp güvenli şekilde açar. Sonuç doğrudan `runtimes.start(java_runtimes=...)`'a
verilir; 1.8 sunucuları Java 8, 26.x sunucuları Java 25 ile açılır.

## İçerik denetimi — `enswright lint`

```sh
enswright lint MyPlugin.jar --version 1.20.4 --family paper
enswright lint pack.zip --version 1.21.4 --cache .enslab-downloads   # pack formatı Mojang JAR'ından
enswright lint scripts/shop.sk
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
from enswright.content_runtime import smoke
from enswright.jdks import runtimes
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

MCP: `enswright_lint`, `enswright_smoke`, `enswright_java`.

## Protokol botları ve proxy ağları

- `bot.create`: `brand`, `channels`, `version` (1.8 → 26.1) ve forced-host yönlendirmesi için `virtualHost`.
  1.13 öncesi botlar kanalları gerçek eski istemciler gibi `REGISTER` ile kaydeder.
- `bot.createMany` (eşzamanlı giriş yoğunluğu), `player.state.kick`, `sign.state` / `sign.respond`.
- `runtimes.prepare`: Velocity `forced_hosts`, `proxy_options` (`advanced.login-ratelimit` gibi bölümlü
  anahtarlar), `server_options` (`max-players` …), `forwarding='modern'` (Paper 1.13–1.18 `paper.yml`,
  1.19+ `paper-global.yml`; 1.13 öncesinde açık hata).

## Gerçek sunucu kabulü (31 Ekim – 1 Kasım 2026)

`scripts/acceptance_content.py` her satırda yeni bir sunucu hazırlar, içeriği yükler, yüklendiğini kanıtlar ve
kapatır. Sonuçlar: `verification/v0.11/content-acceptance.json` — **22/23 satır geçti**.

| Aile | Sürüm | İçerik |
|---|---|---|
| Paper | 1.8.8 (Java 8), 1.12.2, 1.16.5 (Java 16), 1.20.4, 1.21.4, 26.3 (Java 25) | LuckPerms / Chunky, data pack, Skript 2.13.2 / 2.14.3 / 2.17.1 |
| Paper | 1.16.5 **negatif kontrol** | Java 17 ile derlenmiş Chunky reddedildi ve hata doğru plugine bağlandı |
| Purpur, Pufferfish, Folia | 1.21.4, 1.20.4, 1.21.4 | Chunky (Folia uyumlu sürüm), data pack |
| Vanilla | 1.13.2, 26.3 | Çoğul ve tekil klasörlü data pack'ler |
| Fabric | 1.21.4, 26.3 | fabric-api, ferrite-core, data pack |
| Quilt | 1.20.1 | QSL |
| Forge | 1.8.9, 1.12.2 (Java 8, resmî installer), 1.20.1 | ferrite-core, data pack |
| NeoForge | 1.21.4, 26.3 | ferrite-core, data pack |
| Arclight (NeoForge) | 1.21.1 | Bukkit plugin'i (Chunky) hibrit sunucuda |
| SpongeVanilla | 1.21.4 | Önerilen build |
| Mohist | 1.20.1 | **Sağlayıcı kesintisi:** bütün indirmeler HTTP 500 / boş gövde; EnsWright sha256 ile reddetti |

Bot dünya etkileşimi (`scripts/acceptance_bots.py`): Paper 1.8.8'de 9/9, 1.21.4'te 10/10 — resource pack teklifi
(1.8'de `resource-pack-hash`), blok okuma, koyma, kırma ve sunucu onayı, sohbet, varlık görme, hasar animasyonu,
1.21.4'te sunucu tarafı can düşüşü, kick nedeni.

Kabul sırasında bulunan ve düzeltilen/belgelenen gerçek durumlar:

- Java 9–16, Paperclip'in `Launcher-Agent-Class`'ını ASCII olmayan bir Windows yolundan yükleyemez
  ("error loading java agent"); `start()` artık bunu açık bir hatayla bildirir.
- Quilt installer'ı seçenek değerlerini boşlukta böler; runtime göreli `--install-dir=.` kullanır.
- Modern Forge/NeoForge mod listesini konsola değil `logs/debug.log`'a yazar; smoke günlük dosyalarını da okur.
- Folia `/datapack` ve `/function` konsol komutlarını devre dışı bırakır; data pack'ler Folia'da komutla doğrulanamaz.
- Fabric `">1.21.4-"` gibi ön sürüm aralıkları 1.21.4'ü kapsar (gerçek Freecam bu biçimi kullanır).
- Mohist'in yeni build'leri sayı yerine commit kimliği taşır.
- Uzun yollarda Windows 260 karakter sınırı Fabric kütüphanelerini kopyalarken aşılabilir; çalışma dizinini kısa tutun.

## Sınırlar

- En güncel yayımlanmış sürüm 26.3'tür; npm'deki son minecraft-protocol (1.68.0) en fazla 26.1 botu destekler.
- Lint statik kanıttır; Skript ve `.mcfunction` denetimleri gerçek ayrıştırıcı değildir — kesin sonuç `smoke`'tur.
- Hibrit sunucular (Mohist, Arclight) ve Sponge, çalışma anında ek kütüphane indirir; ilk açılış uzundur.
- Botlar mod yüklü istemci değildir: Forge/Fabric el sıkışması, gerçek dil dosyası ve istemci davranışı yoktur.
