<div align="center">

# EnsWright

**Playwright for Minecraft**

AI kodlama ajanları ve Minecraft stüdyoları için uçtan uca çalıştırma, çok sürümlü test,
çok sürümlü test matrisi, 3D Block Display önizleme, yayın öncesi güvenlik denetimi
ve performans profilleme framework'ü.

[![CI](https://github.com/ensisdev/EnsWright/actions/workflows/ci.yml/badge.svg)](https://github.com/ensisdev/EnsWright/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](pyproject.toml)
[![Java](https://img.shields.io/badge/Java-21-orange.svg)](build.gradle.kts)
[![Node](https://img.shields.io/badge/Node-22%2B-green.svg)](bot-runtime/package.json)

</div>

> **Detaylı rehber:** [docs/ENSWRIGHT-GUIDE.md](docs/ENSWRIGHT-GUIDE.md) · **Katkı:** [CONTRIBUTING.md](CONTRIBUTING.md) · **Değişiklikler:** [CHANGELOG.md](CHANGELOG.md)

EnsWright (EnsStudios — eski adlarıyla `EnsLab` ve `RedstoneTest`), bir eklentiyi/modpack'i
elle sunucu kurup elle tıklayarak test etme eziyetini tek bir CLI'a indirir:
Python DSL'de test yazarsınız, EnsWright mock ortamda ya da gerçek sunucuda koşar,
envanter/mesaj/izin/scheduler davranışını doğrular, isterseniz 23 sunucu ailesinde
1.8.8'den en güncel sürüme kadar matris koşar, 3D sahneleri PNG + interaktif HTML'e çevirir
ve yayına çıkmadan önce güvenlik denetimi raporlar.

## Özellikler

| Yetenek | Komut | Açıklama |
|---|---|---|
| Playwright tarzı Python testi | `enswright run` | Tek dosyada `EnsWright.mock(...)`, `mc.player(...)`, `expect(...)` — envanter, mesaj, izin, scheduler testleri |
| Çok sürümlü smoke + matris | `enswright smoke` / `matrix` | 1.8 → en son sürüm, 23 sunucu ailesi; `--fast` ile flat dünya + şablon önbelleği + hardlink |
| 3D / Block Display önizleme | `enswright preview3d` | `.mcfunction`, `/summon block_display`, `.bbmodel`, Resource Pack JSON → 4 açılı PNG + anomali analizi + interaktif 3D HTML |
| Yayın öncesi denetim | `enswright audit` / `lint` | Statik lint, JAR bytecode güvenlik sinyalleri, `folia-supported` kontrolü, mock yetki sızıntısı probu |
| Kalıcı sıcak sunucu | `enswright server start\|exec\|stop` | Sunucuyu bir kez açın, peş peşe komut/bot koşun |
| Protokol botları | `enswright bot` | Gerçek Minecraft protokolünden bağlanan botlar (Mineflayer) |
| Profil ve izleme | `enswright profile` / `trace` / `spark` | spark + JFR analizi, tick-spike, leak dedektörü, Playwright tarzı trace ZIP |
| Yerel web paneli | `enswright ui` | SSE canlı ajan akışı, test/matris sonuçları, 9×6 GUI önizleyici, 360° 3D Canvas, konsol (`127.0.0.1`) |
| MCP sunucusu | `enswright mcp` | 37 araç ile AI ajanlarına tam kontrol (stdio) |
| Derin test / fuzz / deney | `enswright deep` / `fuzz` / `experiment` | Paralel DeepTest, minimize edici, mutasyon, bisect |

Desteklenen sunucu aileleri: Paper, Folia, Purpur, Spigot, CraftBukkit, Leaf, Pufferfish,
Vanilla, Fabric, Forge, NeoForge, Quilt, Mohist, Arclight, SpongeVanilla, Velocity,
BungeeCord, Waterfall ve diğerleri. Ayrıntılar: [docs/COMPATIBILITY-0.8.md](docs/COMPATIBILITY-0.8.md)

## Hızlı Başlangıç

### Gereksinimler

- **Python 3.11+**
- **Java 21** (gerçek sunucu çalıştırmak için; JDK'yı `enswright doctor` ile kontrol edin ya da `enswright java` ile indirin)
- **Node.js 22+** (bot runtime için isteğe bağlı)

### Kurulum

```sh
git clone https://github.com/ensisdev/EnsWright.git
cd EnsWright

python -m pip install -e ".[test,content,visual]"
python scripts/build.py     # JVM bridge/agent JAR'larını derler (dist/)
```

### Kullanım

```sh
# 1. AI ajanları & geliştiriciler için tüm komut özeti
enswright guide

# 2. Tek komutla Playwright tarzı Python testi çalıştır
enswright run examples/demo_enswright.py

# 3. Block Display / 3D modeli PNG + interaktif 3D olarak önizle
enswright preview3d examples/block_display_demo.mcfunction --out .enswright/demo-3d --render-png

# 4. Plugin yayın öncesi QA & güvenlik denetimi
enswright audit dist/EnsWright-Reference.jar --out .enswright/demo-audit

# 5. Gerçek sunucuda hızlı smoke ve çoklu sürüm/yazılım matrisi
enswright smoke dist/EnsWright-Reference.jar --family paper --version 1.21.4 --fast --accept-eula
enswright matrix dist/EnsWright-Reference.jar --targets paper:1.8.8,paper:1.21.4,folia:1.21.4 --fast --accept-eula

# 6. Botlar kendi başına dolaşıp tuhaf durumları arasın (docs/EXPLORER.md)
enswright explore MyPlugin.jar
enswright explore ./sunucum --accept-eula --minutes 30

# 7. Yerel web panelini aç (http://127.0.0.1:4173)
enswright ui --port 4173
```

Örnek test (`examples/demo_enswright.py`):

```python
from enswright import EnsWright, expect

with EnsWright.mock(["dist/EnsWright-Reference.jar"]) as mc:
    alex = mc.player("Alex")
    alex.command("rtref menu")
    expect(alex.inventory()).to_have_title("EnsWright Reference")
    alex.click(13)
    expect(alex.messages()).to_contain("balance:90")
```

## Mimari

```
python/enswright/     Python DSL, CLI, MCP, audit, preview3d, studio sunucusu
bridge-core/          RPC köprüsü (Kotlin)
mock-runtime/         MockBukkit tabanlı sahte sunucu runtime'ı
paper-bridge/         Gerçek Paper sunucusunda çalışan köprü
jvm-agent/            Bytecode hook / profiler ajanı
method-runtime/       Ayrı JVM'de metot keşfi/çalıştırma
bot-runtime/          Mineflayer protokol botları (Node)
studio-web/           EnsWright Studio Next.js paneli
client-bridge/        Fabric istemci köprüsü (isteğe bağlı, withClient)
scripts/              build + acceptance/validate betikleri
tests/                Python birim testleri (23 dosya)
verification/         Kabul kayıtları ve kanıtlar
```

## Kaynaktan Derleme ve Test

```sh
python scripts/build.py
python -m pytest tests -q
```

Katkı kuralları için [CONTRIBUTING.md](CONTRIBUTING.md), sürüm notları için
[CHANGELOG.md](CHANGELOG.md), üçüncü taraf lisansları için
[docs/THIRD_PARTY.md](docs/THIRD_PARTY.md) dosyalarına bakın.

## Lisans

EnsWright kaynak kodu **MIT** lisanslıdır ([LICENSE](LICENSE)).
Üçüncü taraf bileşenler kendi lisanslarına tabidir; ayrıntılar
[docs/THIRD_PARTY.md](docs/THIRD_PARTY.md) içindedir. Minecraft yazılımı ve
varlıkları bu depoda dağıtılmaz; build araçları gerektiğinde bunları upstream'den çeker.

---

<div align="center">

EnsStudios tarafından geliştirildi · Eski adlar: `EnsLab`, `RedstoneTest`

</div>
