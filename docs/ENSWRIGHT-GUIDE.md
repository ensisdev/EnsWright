# EnsWright — Tam Kullanım Rehberi (Playwright for Minecraft)

## EnsWright Tam Olarak Nedir ve Ne İşe Yarar?

Web geliştiricileri için **Playwright** neyse, Minecraft eklenti (plugin), mod, datapack, Skript, proxy ve 3D Block Display geliştiricileri (ve AI kodlama ajanları) için **EnsWright** odur.

Klasik yöntemde bir eklentiyi test etmek için:
1. Sunucuyu elle indirir, EULA imzalar, klasör kurar, başlatır beklersiniz,
2. Oyuna kendi Minecraft istemcinizle girer, komutları tek tek elinizle yazarsınız,
3. Başka sürümde (1.8.8, 1.20.4, 1.21.4, 26.3) veya Folia/Purpur/Spigot üzerinde çalışıyor mu diye aynı eziyeti baştan yaparsınız,
4. Performans veya güvenlik açığını çoğu zaman üretimde (production) oyuncular şikâyet edince fark edersiniz.

**EnsWright bütün bunları tek bir terminal/CLI, Python DSL, Web Paneli ve MCP arayüzüne taşır:**
- **Yapay zekâ ajanları (`enswright guide`, `enswright mcp`):** Kodlama ajanı kendi başına `enswright --help` ve `enswright guide` okuyup yazdığı plugini test edebilir, hataları görüp düzeltebilir, yayın öncesi açıkları kapatabilir.
- **23 sunucu ailesi + 1.8 → 26.3 sürümleri:** Paper, Folia, Purpur, Spigot, CraftBukkit, Leaf, Pufferfish, Vanilla, Fabric, Forge, NeoForge, Quilt, Mohist, Arclight, SpongeVanilla, Velocity, BungeeCord, Waterfall.
- **Her içerik türü:** Plugin JAR, Mod JAR, Data Pack, Resource Pack, Skript (`.sk`), `.mcfunction`, YAML/JSON/TOML.

---

## Temel İş Akışları

### 1. Tek Dosyada Python Testi (`enswright run` veya `py demo.py`)
```python
from enswright import EnsWright, expect

with EnsWright.mock(["dist/EnsWright-Reference.jar"]) as mc:
    alex = mc.player("Alex")
    alex.command("rtref menu")
    expect(alex.inventory()).to_have_title("EnsWright Reference")
    alex.click(13)
    expect(alex.messages()).to_contain("balance:90")
```
Çalıştırmak için:
```sh
enswright run examples/demo_enswright.py
```

### 2. Saniyeler İçinde Statik Denetim (`lint`) & Stüdyo Güvenlik Taraması (`audit`)
Ürünü yayınlamadan önce tek komutla hata, yetki sızıntısı, Folia uyumsuzluğu ve bytecode riski taraması:
```sh
enswright lint MyPlugin.jar --version 1.21.4 --family paper
enswright audit MyPlugin.jar --targets paper:1.21.4,folia:1.21.4 --accept-eula
```

### 3. Hızlı Çok-Sürüm & Çok-Yazılım Gerçek Sunucu Testi (`smoke` & `matrix`)
`--fast` modu flat dünya, dünya şablon önbelleği (world template cache), hardlink JAR kopyalama ve hızlı JVM bayraklarıyla açılışı ciddi oranda hızlandırır:
```sh
enswright smoke MyPlugin.jar --family folia --version 1.21.4 --fast --accept-eula
enswright matrix MyPlugin.jar --targets paper:1.8.8,paper:1.21.4,folia:1.21.4,purpur:1.21.4 --parallel 2 --fast --accept-eula
```

### 4. Sıcak Sunucu Yönetimi & Protokol Botları
Sunucuyu bir kez başlatıp peş peşe komut ve gerçek oyuncu botları bağlamak için:
```sh
enswright server start --family paper --version 1.21.4 --plugin MyPlugin.jar --accept-eula
enswright server exec "plugins"
enswright bot command --port 25565 --player Bot1 --command "shop"
enswright bot stress --port 25565 --count 20
enswright server stop
```

### 5. 3D Model & Block Display Önizleyici (`preview3d`)
Hem sizin hem de AI ajanlarının Block Display, Item Display, Text Display, Resource Pack modeli ve `.bbmodel` yapılarını görsel olarak denetlemesi için 4 açılı PNG (`front`, `side`, `top`, `iso` + `sheet.png`), geometri anomali raporu ve interaktif 3D HTML üretir:
```sh
enswright preview3d examples/block_display_demo.mcfunction --out .enswright/demo-3d --render-png
```
Canlı sunucu oturumunda da `mc.displays("world")` ve `mc.region_blocks(...)` ile sahne yakalanabilir.

### 6. Canlı Local Web Paneli: EnsWright Studio (`enswright ui`)
```sh
enswright ui --port 4173
```
Tarayıcıda açılan yerel panelde:
- **Canlı Akış (SSE):** Ajanın veya testin attığı her adımı gerçek zamanlı izleyin.
- **Test & Matris:** Hangi sunucu/sürümde geçtiğini veya kaldığını görün.
- **GUI / Envanter:** Açılan Minecraft sandık menülerini 9x6 slot gridi olarak görün.
- **3D & Block Display Viewer:** Modelleri fareyle 360° döndürün, anlık `/summon block_display` komutu yapıştırıp önizleyin.
- **Güvenlik / Audit & Konsol Logları:** Yayın öncesi riskleri tek ekrandan inceleyin.
