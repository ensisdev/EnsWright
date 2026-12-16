# Güncel durum: 0.9.0

[DEEPTEST-0.9.md](DEEPTEST-0.9.md): 22 DeepTest eylemi, 25 MCP aracı,
11 EnsWright JAR'ı. 193 Python testi; atlama yok. Kalıcı/leased paralel iş yönetimi,
matris, bağımsız tekrar, bounded minimizer, dış araştırma ajanı, kaynak bütçesi,
çok node'lu ağ, hash korumalı repair ve rapor/export katmanı eklendi.

Gerçek kabul: Paper 1.8.8 / 1.12.2 ve Spigot 1.8.8 market hatası/fixed karşılaştırması,
3 bağımsız hata tekrarı, bir küçültme ve bir performance işi; toplam 11 iş.
Bilerek hatalı altı sonuç beklenir. Yeni network target ile 2 proxy akışı geçti.
Chromium rapor kabulü geçti. Sonuçlar verification/v0.9/ altında.

Docker komut yolu hazır fakat bu ortamda Docker yok; gerçek container kabulü yok.
Uzak worker aynı makinede broker üzerinden doğrulandı; fiziksel uzak host/SSH,
yeni grafik client ve tüm Folia sürüm hücreleri doğrulanmadı. Mock/grafik bridge
1.21.4 ve güncel 26.3 bot protokol sınırları korunur. Otomatik bir işçi LLM'si
pakete gömülmez; harici ajan MCP lease ve araştırma araçlarını kullanır.

# Önceki sürüm: 0.8.0

[COMPATIBILITY-0.8.md](COMPATIBILITY-0.8.md): 1.8–26.3 aralığında 75 oyun sürümü,
8 istenen aile için 600 kullanılabilirlik hücresi. Toplam 16 aile tanımı,
47 profiler işlemi, 24 MCP aracı. 168 Python testi geçti; atlama yok.
Java 8 bridge/fixture, Leaf API, BungeeCord Jenkins, Spigot/CraftBukkit resmî
BuildTools ve altı gerçek proxy/backend menü rotası eklendi.

Kesin build/hash ve akışlar `verification/v0.8/result.json` içindedir. Matris
her sürümün her fork'ta var olduğunu veya koşulduğunu iddia etmez. 26.3 native
JFR koşuları Java 25 ile yapıldı; bot kütüphanesinin son açıkladığı protokol 26.1.
Folia için tam Bukkit RPC, çok sürümlü mock ve grafik client genişletmesi yoktur.
Java 8 kontrolünde JFR/agent ölçümü üretilmez. Dağıtımda dokuz EnsWright JAR'ı vardır;
sunucu/proxy JAR'ları paketlenmez.

# Önceki sürüm: 0.7.0

Çok sürüm/sunucu: [RUNTIMES-0.7.md](RUNTIMES-0.7.md). 14 tür tanımı,
50 profil, 44 profiler işlemi ve 24 MCP aracı. 154 Python testi geçti; atlama yok. `verification/v0.7/servers/result.json`
içinde 12 gerçek kabul var: Paper 1.20.4/1.21.1/1.21.8; Purpur
1.20.6/1.21.4/1.21.8/1.21.11; Folia 1.21.8; Velocity 3.4.0-SNAPSHOT;
Vanilla 1.20.4/1.21.8; Fabric server 1.21.8 (loader 0.17.2).
Bridge, agent ve native JFR yolları ayrıdır. Exact build/hash/scope kabul indeksinde.
Java25, Waterfall, harici dağıtım build'leri/modpack'ler ve yeni grafik istemci
kabulü yapılmadı. Native JFR Java17 fixture ve Java21 Vanilla ile doğrulandı.
Java/Fabric runtime JAR'ları değişmedi: Agent 0.6, diğer altı JAR 0.2.

# Önceki sürüm: 0.6.0

Otomatik ölçüm, bootstrap classloader köprüsü, JVM süreç kontrolü ve static API metot
denetimi: [PROFILER-0.6.md](PROFILER-0.6.md). 37 profiler işlemi, 24 MCP aracı. 138 Python testi (atlama yok).
Gerçek Paper 1.21.4 ve 1.21.11 bot-menü + hook kabulü; Folia 1.21.11 agent-only
region/packet ölçümü; H2/Caffeine ve Chromium testleri geçti. Kayıtlar
`verification/v0.6/` altında. Agent JAR yeniden derlendi; diğer altı JAR korunuyor.
Tam Folia Bukkit/reflection RPC, 1.21.11 mock runtime, Canvas build kabulü ve yeni
grafik Fabric istemci kabulü tamamlanmış sayılmıyor. Ayrıntılı sınırlar sürüm belgesinde.

# Önceki sürüm: 0.5.0

Profiler SDK/CLI/MCP ve yerel web çalışma alanı eklendi: [PROFILER-0.5.md](PROFILER-0.5.md).
28 profiler işlemi, 24 MCP aracı. `verification/v0.5/` bu sürümün kayıtlarını tutar.
124 seçili Python testi geçti; önceki gerçek spark/JFR/JMH kayıtlarının yeniden analizi;
yeni Java JFR fixture'ında özel cache/paket/bölge olayları doğrulandı.
Yeni Paper/Fabric/Folia/Canvas çalıştırma veya tarayıcı görsel kabulü yapılmadı.
Java runtime JAR'ları 0.2.0 olarak korundu. Mevcut 1.21.4 desteği genişletilmedi.
Özel olay okuyucusu, otomatik Minecraft API hook'u anlamına gelmez.

# Önceki sürüm: 0.4.1

Türkçe locale, UTF-8 süreç kanalları ve yükleme diagnostics düzeltmeleri:
[PORTABILITY-0.4.1.md](PORTABILITY-0.4.1.md). 95 test; gerçek JVM locale fixture
kaydı var. Yeni hedef plugin/Windows/oyun uyumluluğu kabulü yapılmadı.

# Önceki sürüm: 0.4.0

Workbench: [WORKBENCH-0.4.md](WORKBENCH-0.4.md). 85 Python testi geçti;
60 Workbench işlemi ve 23 MCP aracı. Gerçek JVM heap/bytecode/TCP/SQLite kabulü
var; yeni Paper/Fabric/Folia/OCI kabulü yok. Java runtime JAR'ları değişmedi.
36 maddenin her birinin çalışma ve doğrulama sınırı Workbench tablosunda.

# Önceki sürüm: 0.3.0

Yeni Python/CLI/MCP katmanı ve test kaydı: [RELEASE-0.3.md](RELEASE-0.3.md).
43 Python testi bu turda geçti. Aşağıdaki gerçek oyun kabul kaydı **önceki 0.2.0**
çalışmasına aittir; Java runtime'ları bu sürümde değişmedi.

# EnsWright 0.2.0 kabul kaydı

EnsWright, kodlama ajanlarının kontrol ettiği bir Minecraft çalıştırma ve deney
kitidir. İlk tamamlanan ve gerçek oyunla doğrulanan profil **Paper/Fabric 1.21.4,
JDK 21**'dir. Simülasyon, gerçek Paper, protokol oyuncusu ve grafik istemcisi aynı
SDK/MCP arayüzünde birlikte kullanılabilir.

| Kabul koşulu | Sonuç | Kanıt |
|---|---|---|
| Kaynaksız JAR incele ve mock ortamda etkinleştir | Geçti | Python runtime entegrasyon testleri |
| Public static metodu ayrı JVM'de keşfet/çalıştır | Geçti | Gerçek bytecode ile 4950 sonucu |
| Menü JSON'u, tıklama, kapanış ve mesajlar | Geçti | Mock senaryosu ve gerçek oyun koşusu |
| Canlı nesne metotları, koleksiyonlar, constructor/static çağrılar | Uygulandı | Player/inventory çağrıları test edildi; her API ayrı garanti edilmez |
| Gerçek Paper'ı hazırla, aç, gözle ve kapat | Geçti | Paper 1.21.4 build 232 ile gerçek çalışma |
| İki gerçek protokol oyuncusu bağla ve alışveriş yaptır | Geçti | `verification/game/bots.json` ve `result.json` |
| Gerçek Fabric istemcisini aç ve bağla | Geçti | Sanal X ekranı + yazılım OpenGL ile gerçek istemci |
| Menüyü görsel olarak doğrula | Geçti | `verification/game/market.png`, yükleme overlay'i kapandıktan sonra |
| Gerçek slot tıklaması ve ESC ile kapanış | Geçti | İstemci mesajları ve sunucu event raporu |
| Title/subtitle/bossbar/ses/parçacık gözlemleri | Geçti | İstemci olay kaydı; ses/parçacık için paket gelişi doğrulanır |
| Genel screen/widget okuma, mouse, key, text API'si | Uygulandı | Ekran okuma ve ESC tuşu gerçek oyunda doğrulandı |
| spark'ı yerel dosyaya kaydet ve doğrudan çözümle | Geçti | Gerçek protobuf/gzip profilinde thread ve sıcak metotlar |
| JFR kaydı | Geçti | Mock testinde FLR imzası; gerçek Paper'da `.jfr` dosyası |
| JVM metot izi | Geçti | Byte Buddy smoke kaydı |
| Seed ile girdi üretimi ve bounded shrinking | Geçti | Birim testleri; gerçek metoda 100 girdi; MCP koşusu |
| Menü dalı keşfi | Geçti | Temiz JVM'lerle üretilmiş `menu-graph.json` |
| Aday kodu izole kopyada derle/test et/ölç | Geçti | Gerçek Java projesinde JMH ve 1008 davranış kontrolü |
| Bozuk adayı reddet, özgün kaynak değişmesin | Geçti | Deney testleri ve source hash kontrolü |
| Açık kaynak mutasyonlarını test et | Geçti | Killed/survived/invalid ayrımı; Java mutasyon deneyi |
| HTTP hata ve toparlanma fixture'ı | Geçti | Gerçek loopback HTTP 503 → 200 testi |
| Piksel regresyonu ve maskeleme | Geçti | PNG karşılaştırma testi |
| MCP, terminal, Python arayüzü | Geçti | 15 MCP aracı, gerçek method/property oturumu |
| CI şablonu ve taşınabilir kanıt paketi | Eklendi | `.github/workflows/ci.yml`, evidence modülü |

## Doğrulama dosyaları

- `verification/tests.txt`: 28 Python testi, atlama olmadan.
- `verification/rpc-http-test.xml`: gerçek HTTP kimlik doğrulama/dispatcher testi.
- `verification/game/result.json`: iki bot, gerçek istemci, HUD, spark ve JFR kabulü.
- `verification/game/market.png`: incelenmiş gerçek oyun görüntüsü.
- `verification/game/profile.sparkprofile`, `spark.json`, `recording.jfr`.
- `verification/optimization.json` ve `optimization/`: adayın gerçek JMH sonuçları.
- `verification/java-mutations.json`: derlenen Java mutantının test sonucu.
- `verification/properties.json`, `menu-graph.json`, `mcp-smoke.json`.

## Sınırların anlamı

Bu sürüm Minecraft'ın bütün sürümlerini veya Paper'ın her API çağrısını
sunucusuz eksiksiz taklit etmez. Bu sınıra çözüm gerçek sunucu/istemci katmanıdır.
Desteklenmeyen mock çağrıları hata üretir; yeni gerçek ortamda senaryo yeniden
kurulur. Çalışan JVM belleği otomatik olarak başka bir ortama taşınmaz.

Gömülü LLM yoktur. Ajan iş kurallarını, test oracle'larını ve kod değişikliği
adaylarını sağlar. Motor çalıştırır, gözlemler, karşılaştırır ve raporlar.
Doğrulama, tanımlanan senaryolarla sınırlıdır; bütün hataların bulunması garanti
edilmez. JMH örneği mimariyi doğrular, bütün plugin'ler için hız iddiası oluşturmaz.

Folia, başka Minecraft sürümleri, bütün özel menü/resource pack kombinasyonları
ve production kullanımı ayrıca uyumluluk kabulü gerektirir. Sunucu JAR'ı, oyun
istemcisi, varlıkları ve üçüncü taraf node_modules release'e dahil değildir.
