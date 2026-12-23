# Değişiklik Günlüğü

Tüm önemli değişiklikler bu dosyada belgelenir. Biçim
[Keep a Changelog](https://keepachangelog.com/tr/1.1.0/) standardını izler,
sürümleme [SemVer](https://semver.org/) kullanır.

## [Unreleased]

### Eklendi

- **Sunucu kâşifi:** `enswright explore` — botlar sunucu klasörü, eklenti, mod, datapack ya da Skript üzerinde kendi
  başına dener; çökme, konsol hatası, kalıcı yavaşlama, kontrolsüz çoğalma, oyuncu zararı ve yoktan eşya/para
  bulgularını temiz ortamda tekrar edip en kısa adımlara indirir. JSON/HTML rapor, `--replay`, `--known`,
  `EnsWright.explore(...)`, `expect(...).to_have_no_confirmed_bugs()` ve MCP `enswright_explore_server`.
  Ayrıntı ve denenmemiş olanlar: [docs/EXPLORER.md](docs/EXPLORER.md).
- **Bot runtime:** `player.drop`, `player.interact`, `commands.list`, `entities.census`; `player.state` içinde `worldAge`.
- **Köprü/mock:** `explore.*` işlemleri; `discover`, sunucunun veremediği listeyi `unavailable` altında bildirir.
- **Gerçek istemci ekran görüntüsü:** `enswright shot` — sunucu + Fabric istemcisini tek komutta başlatır,
  framebuffer PNG ve aşama aşama JSON raporu üretir (boş/siyah kare denetimi dahil).
- **Python DSL:** `EnsWright.client(...)` / `RealClientContext` (`command`, `chat`, `teleport`, `look`,
  `move`, `inventory`, `click`, `screenshot`, `wait_for_frames`) ve
  `expect(...).to_have_screenshot(baseline, ...)` görsel assertion'ı.
- **Studio canlı görüntü:** `live.py` polling servisi, `/api/live/*` uçları ve Live View sekmesi;
  DSL `screenshot()` çağrıları `live.frame` olayı yayar.
- **Görsel doğrulama ve video:** `shot --baseline/--threshold/--pixel-threshold/--diff`,
  tekrarlanabilir `--camera x,y,z,yaw,pitch[=baseline.png]`, `--video out.mp4|out.gif --fps --duration`
  (ffmpeg yoksa GIF'e düşer), `matrix --shot` çok sürümlü görsel matris.
- **Çok sürümlü istemci:** `client_versions.py` tablosu (1.21.4 supported; 1.20.4, 1.21.8 experimental),
  `build_client_portable.py --version`, köprüye `player.chat` RPC'si.
- **Paketleme:** `assets_remote.py` ilk-kullanımda indirme + SHA-256 doğrulama, `doctor` asset/istemci durumu.

## [1.0.0] - 2026

### Eklendi

- **Playwright tarzı Python DSL & runner:** `enswright run`, `EnsWright.mock(...)`,
  `expect(...)` ile envanter/mesaj/izin/scheduler/saat testleri.
- **Çok sürümlü smoke & matris:** 1.8 → en son sürüm, 23 sunucu ailesi
  (Paper, Folia, Purpur, Spigot, CraftBukkit, Leaf, Pufferfish, Vanilla, Fabric,
  Forge, NeoForge, Quilt, Mohist, Arclight, SpongeVanilla, Velocity, BungeeCord, Waterfall).
- **`--fast` hızlı açılış:** Flat dünya, dünya şablonu önbelleği, hardlink artifact
  paylaşımı, kalıcı sıcak sunucu (`enswright server`).
- **`enswright preview3d`:** `.mcfunction`, `/summon block_display`, Resource Pack JSON,
  `.bbmodel` ve canlı sahnelerden 4 açılı PNG, geometri anomali analizi, interaktif 3D HTML.
- **`enswright audit`:** Yayın öncesi QA — statik lint, JAR bytecode güvenlik sinyalleri,
  `folia-supported` kontrolü, mock otomatik yetki sızıntısı probu, opsiyonel çok sürümlü smoke.
- **EnsWright Studio:** Yerel web paneli (`enswright ui`) — SSE canlı ajan akışı,
  test/matris sonuçları, 9×6 GUI önizleyici, 360° 3D Canvas, konsol ve audit raporu.
- **Protokol botları & MCP:** Mineflayer botları ve 37 araçlı MCP sunucusu (`enswright mcp`).

### Notlar

- Paket adı `enslab`/`redstonetest` yerine `enswright` olarak yeniden adlandırıldı;
  Python paketi `python/enswright/`, JVM grupları `dev.ensisdev.enswright`.
- Proje geçmişi: 0.2.0 kabul profili → 0.8 uyumluluk matrisi → 0.9 DeepTest →
  1.0 Playwright tarzı katman. Ayrıntılar `docs/` altında sürüm belgelerinde.

## [0.11.0] ve öncesi

- 0.11 World etkileşimli botlar, metin sunucu seçenekleri.
- 0.10 RedstoneTest sürüm belgeleri ve matris genişletmeleri.
- 0.9 DeepTest: 22 DeepTest eylemi, kalıcı/paralel iş yönetimi, kanıt raporları.
- 0.8 Uyumluluk: 1.8–26.3 aralığında 75 oyun sürümü, 600 kullanılabilirlik hücresi.
- 0.7 Runtime'lar: 14 tür tanımı, gerçek kabul koşuları.
- 0.6 Profiler: Otomatik ölçüm, bootstrap köprüsü, JVM süreç kontrolü.
- 0.5 Profiler SDK/CLI/MCP ve yerel web çalışma alanı.
- 0.4 Workbench: heap/bytecode/TCP/SQLite kabulü.
- 0.3 Python CLI/MCP katmanı.
- 0.2 İlk tamamlanan profil: Paper/Fabric 1.21.4, JDK 21 gerçek kabul kaydı.
