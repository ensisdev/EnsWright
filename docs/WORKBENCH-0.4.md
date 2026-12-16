# EnsWright 0.4 — ajan çalışma ortamı

Python SDK/CLI/MCP 0.4.0; yedi Java/Fabric runtime JAR'ı değişmeyen 0.2.0'dır.
Bu sürüm önceki 36 fikri ortak bir işlem yüzeyine bağlayan çalışma motorlarını
getirir. Gömülü LLM yoktur: MCP'yi kullanan kodlama ajanı amaç yorumlama, oracle
seçimi ve aday kod üretimini yapar. Motor deneyleri çalıştırır ve kanıt üretir.

**Yeni kabul:** 85 Python testi geçti. Gerçek Kotlin JAR analizi, Java 17 heap
fixture'ı, TCP proxy, SQLite WAL yedeği, Git/subprocess ve süreç sonlandırma
kontrolleri yapıldı. Yeni Paper/Fabric/Folia kabulü ve OCI çalıştırması yapılmadı.
Daha önceki 1.21.4 gerçek oyun kanıtları `verification/game/` altındadır.

## Başlatma

```sh
python -m pip install -e '.[visual]'
enswright workbench examples/workbench-catalog.json
enswright workbench examples/workbench-analyze.json --output behavior.json
enswright workbench examples/workbench-menu.json --output learned-menu.json
```

Son komut JDK 21 ve dağıtım JAR'larını gerektirir. İlk iki komut JAR'ı çalıştırmadan
analiz yapar. CLI planı `{ "action": "...", "arguments": {...} }` şeklindedir.
`workflow` birden fazla adımı yürütür; `save` ile kaydedilen sonuçlara
`$server.session` gibi referans verilir. Hatalı sonuçta workflow durur; Lab
kapanırken sahip olunan oturumlar kapatılır.

MCP:

```json
{"name":"enswright_workbench","arguments":{"action":"catalog"}}
```

60 Workbench işlemi, 23 MCP aracının altında erişilebilirdir. Eski SDK/CLI/MCP
özellikleri korunur. SDK'da `lab.workbench.call(action, **arguments)` kullanılır.

## 36 maddenin kod karşılığı ve kabul sınırı

| # | Yetenek | Giriş noktası | Doğrulama / sınır |
|---|---|---|---|
| 1 | Amaçtan senaryo | `goal.plan`, `goal.generate`, `goal.search` | Gözlenen menülerden normal/çift/sağ/shift tıklama yolları üretilir; bağımsız oracle gerekir. Serbest dil yorumunu dış ajan yapar. |
| 2 | Plugin kullanımını öğren | `learn` | Komut/izin/listener keşfi; açık komut listesi çalıştırılır, menü sonuçları kaydedilir. |
| 3 | Davranış haritası | `analyze.behavior` | Gerçek Kotlin bytecode çağrı noktaları + kaynak satırı ipuçları. Dinamik dispatch için runtime kanıtı gerekir. |
| 4 | JAR'dan deney hazırlama | `analyze.jar`, `dependencies`, `goal.plan` | Descriptor, metot, invoke-site, string ve line table; çalıştırmadan keşif. |
| 5 | Bağımlılık tamamlama | `dependencies.resolve` | Açık yerel katalogdan doğru plugin kimliği doğrulanarak transitif bağımlılıklar tamamlanır. Eksik adapter sessizce taklit edilmez. |
| 6 | Birleşik durum | `state` | Capabilities, metrik, event, discovery, oyuncu ve inventory; desteklenmeyen bölümler listelenir. |
| 7 | Ortam seçimi/yükseltme | `backend.choose`, `backend.escalate` | Gerçek capability yanıtı kullanılır; yalnız unsupported durumunda temiz fixture'da yeniden başlar. |
| 8 | İşlem konsolu | `console`, `workflow`, `scenario` | RPC ve kayıtlı SDK extension işlemleri; Python kodu `eval` edilmez. |
| 9 | Dünya keşfi | `world`, `entities`, `targeted-block` | Bounded public-API reflection; handle'lar bırakılır. Paper çağrıları yeni gerçek oyun koşusunda doğrulanmadı; Folia desteklenmez. |
| 10 | Oyuncu kaydı | `record.start`, `record.stop`, `record.calls`, `record.events`, `replay` | Komut/envanter/controller eylemleri ve opsiyonel XYZ örnekleri kaydedilir; hareket teleport olarak replay edilir. Ham input/fizik replay'i değildir. |
| 11 | Davranış karakterleri | `persona`, `roles`, `network.start` | Normal, double, impatient, right, shift; yetki/ağ varyasyonları diğer araçlarla birleştirilir. |
| 12 | Oyuncu grupları | `actors` | Bağımsız client/session başlangıç bariyeri; takım/takas gibi iş adımları plugin senaryosuyla verilir. Aynı Session çağrıları seri kalır. |
| 13 | Zamanlama hataları | `timing.crash`, `workloads.timing_sweep` | Farklı gecikmelerde fault callback; kesin JVM thread replay'i yoktur. SDK callback bağımsız fault kanalı kullanmalıdır. |
| 14 | Ağ sorunları | `network.start`, `network.stop` | Gerçek loopback TCP delay, hız sınırı, byte eşiğinde kopma. TCP retransmission/paket kaybı simülasyonu değildir. |
| 15 | Çökme/veri tutarlılığı | `process.crash`, `process.restart`, `checkpoints.crash_consistency` | Owned process zorla sonlandırılır; Paper restart yolu mevcut. Süreç öldürme gerçek test edildi; yeni Paper crash recovery kabulü yapılmadı. |
| 16 | Checkpoint/geri dönüş | `checkpoint.create`, `checkpoint.restore` | Offline kopya, SHA256, atomik yayın, yeni dizine restore; SQLite backup. JVM heap'i taşınmaz. |
| 17 | Senaryo küçültme | `minimize`, `testing.minimize` | Temiz fixture, bağımsız reproduction oracle, bounded ddmin. Global en kısa sıra iddiası yoktur. |
| 18 | İş kuralı önerileri | `rules.suggest` | Korunum, yetki ve lifecycle hipotezleri; öneriler doğrulanmış kural sayılmaz. |
| 19 | Metamorfik test | `metamorphic` | Temiz iki koşu, probe normalization ve equals/gte/lte ilişkileri. |
| 20 | İki sürümü karşılaştır | `differential` | Aynı senaryo, ayrı factory, yapılandırılmış diff; aynı yanlış sonucu paylaşabilirler. |
| 21 | Config/veri göçü | `sqlite.inspect`, `migration`, checkpoint | JSON veri karşılaştırması ve açık migration kuralları; SQL integrity/schema/count/bounded row sample. |
| 22 | Yetki sınırı | `roles` | Fresh role fixture, op/permission ayarı, korunmuş durum öncesi/sonrası. |
| 23 | Yaşam döngüsü | `lifecycle` | Plugin sahibiyle task/listener sayımı; beklenen büyüme bütçesi. Referans salındığının tek başına kanıtı değildir. |
| 24 | Bellek referansları | `heap.analyze` | Gerçek HPROF histogram ve GC root yolu. Referent zayıf bağlantıları ayrılır; dominator hesabı yoktur. |
| 25 | Neden araştırma | `workloads.causal_experiments` | Control/intervention koşuları ve farkları. Hipotez, müdahale ve tekrar sayısını dış ajan belirler. |
| 26 | Gerçekçi yük | `actors`, `scenario`, `persona` | Hareket/menu/takas/savaş gibi kullanıcı senaryoları adapter'ın desteklediği işlemlerle verilir. Kendiliğinden insan oyuncu zekâsı yoktur. |
| 27 | Kapasite sınırı | `capacity`, `workloads.capacity` | Artan yük seviyeleri, ölçümler ve açık bütçeler; eksik ölçüm geçmez. Donanıma/iş yüküne özeldir. |
| 28 | Görsel kullanılabilirlik | `layout.client`, `layout.audit`, görsel matris | Bbox taşması, overlap, verilen renk kontrastı ve text-width bütçesi. OCR veya tam otomatik estetik yargı yoktur. |
| 29 | Resource-pack bağları | `resources.audit` | Model/texture/item/font referans grafı; missing/invalid/vanilla external ayrımı. Sürüm/model predicate kabulü gerçek istemci gerektirir. |
| 30 | Kabul kapsamı | `coverage` | Açık feature → operation/event/method eşlemesi; unmapped alanlar puanlanmaz. Branch coverage değildir. |
| 31 | Taşınabilir repro | `reproduction.create/verify/restore/run` | Hash'li açık dosya listesi, senaryo, metadata ve temiz backend'de replay. Uyumlu runtime/bağımlılık gerekir. |
| 32 | Sonucu çürütme | `repair` adversarial gate | Reproducer dışında bağımsız karşı test zorunludur. Test üretimini dış ajan yapar. |
| 33 | Düzeltme döngüsü | `repair` | Hatalı baseline tekrar üretimi, izole adaylar, overfit reddi, review patch'i. Otomatik merge yoktur. |
| 34 | Test hafızası | `memory.add`, `memory.search` | SQLite casebook, içerik hash'i ile dedup, etiket/arama; kalıcı regresyon senaryoları. |
| 35 | Yetenek sistemi | `AdapterRegistry`, `Operation` | Açık handler/required args/mutation/scope metadata; SDK extension ve Workbench console. |
| 36 | İzole çalıştırma | `isolate`, `isolation.container_command` | Docker/Podman: cap-drop, limits, read-only root, isolated network, timeout sonrası container cleanup. Engine bulunmazsa host fallback yoktur. Bu hostta OCI çalıştırılmadı. |

Bu tablo, tüm üçüncü taraf plugin'lerle uçtan uca kabul edildiği anlamına gelmez.
Özellikle ham input/fizik kaydı, tam otomatik görsel anlama, Folia adapter'ı ve
gerçek oyun/container kabulü hâlâ ayrı çalışma gerektirir. Motorun bir giriş
noktası sunması, bu platformların tamamlandığı şeklinde raporlanmaz.

## Goal search: keşiften deneye

1. Temiz mock/Paper oturumu aç ve `capabilities` yanıtını oku.
2. `learn` ile açık komut allowlist'ini çalıştır.
3. `goal.generate` ile gözlenen slotlardan bounded aksiyon yolları çıkar.
4. `goal.search` planına setup, probe ve bağımsız `rules` ekle.
5. İlk ihlali temiz fixture'da tekrar üret; `minimize` ile küçült.
6. `memory.add` ile sakla; `reproduction.create` ile paketle.

Örnek goal planı:

```json
{
  "schema":"enswright.goal/v1",
  "goal":"purchase-stock-consistency",
  "seed":42,
  "max_runs":20,
  "setup":{"schema":"enswright.scenario/v1","steps":[
    {"method":"player.create","params":{"name":"EnsWrightLearner"}}
  ]},
  "paths":[
    [{"method":"player.command","params":{"player":"EnsWrightLearner","command":"labmenu"}},
     {"method":"inventory.click","params":{"player":"EnsWrightLearner","slot":13}}]
  ],
  "probe":{"method":"inventory.snapshot","params":{"player":"EnsWrightLearner"}},
  "rules":[{"path":"title","op":"equals","value":"EnsWright Market"}]
}
```

Bu örnekte yalnız menü başlığı doğrulanır; ekonomi kuralı eklenmiş sayılmaz.
Ekonomi için `model` modülünün tam delta ve korunmuş toplam oracle'ları kullanılır.
Komut çalıştırmak test dünyasında veri değiştirebilir; keşif factory'si temiz ve
sahip olunan bir ortam olmalıdır.

## Canlı oyuncu kaydı

```json
{"action":"record.start","arguments":{"session":"SESSION_ID","player":"EnsisDev",
 "movement":true,"interval":0.1,"max_seconds":300}}
```

Dönen `recording` kimliğiyle `record.stop` çağrılır. Hareket opsiyonel XYZ
örneklemesidir ve `player.teleport` + bounded `sleep` adımlarına dönüştürülür.
Olaylar polling aralığı düzeyinde sıralanır; özgün fizik/input zamanlaması
korunmuş sayılmaz. Journal taşması açık kayıt hatasıdır. Yeni replay fixture'ı
oyuncuyu ve başlangıç dünyasını ayrıca hazırlamalıdır.

`layout.client`, Fabric `client.screen` çıktısındaki görünür widget kutularını
okur ve geometry audit'e bağlar. Özel çizilmiş inventory texture'ları için
uygun görüntü/ölçüm adapter'ı gerekir.

## Callback tabanlı SDK deneyleri

```python
from enswright import Lab
from enswright.workloads import capacity, causal_experiments

lab = Lab(".enswright")
# factory() -> context manager Session; workload/measure -> kendi plugin adapter'ın.
report = capacity(factory, [10, 25, 50], workload, measure,
                  budgets={"purchase_p95_ms": 50, "heap_bytes": 512_000_000})
```

Callback'ler protokol botlarını, özel API'yi, veri tabanını ve yeni bağımlılıkları
kullanabilir. Hazır araç tanınmayan bir plugin'in ekonomik anlamını varsaymaz.
Eksik ölçüm, oracle ve adapter açık hata veya ungraded sonuç üretir.

## Hata düzeltme

`repair` planında `project`, `test` (reproducer komut dizileri),
`adversarial_tests`, isteğe bağlı `build` ve `candidates` kullanılır. Adaylar mevcut
experiment formatındaki exact-match edit'lerdir. Baseline reproducer'da başarısız
olmalıdır; timeout başlangıçtaki hatayı kanıtlamaz. Her aday bütün testlerden geçer.
İzolasyon kaynak kopyası düzeyindedir; test komutlarının OS sınırı için OCI adapter'ı
ayrıca kullanılmalıdır. Patch otomatik asıl kaynağa uygulanmaz.

## Heap analizi

```sh
java --source 17 scripts/fixtures/EnsWrightHeapFixture.java /tmp/fixture.hprof
```

Fixture, HotSpot diagnostic API ile gerçek dump üretir. `heap.analyze` en fazla
256MiB/1M nesne varsayılan sınırla okur; büyük dump'lar özel heap araçları ister.
HPROF graph root path ve shallow histogram verir. VM header overhead'i tam boyut
hesabına dahil değildir. Root erişimi tek başına sızıntı değildir; şüpheli nesnenin
yaşam döngüsündeki beklenen bitişi ayrıca gösterilmelidir.

Teknik referans: Oracle HPROF araç açıklaması ve JVM class-file specification.
`THIRD_PARTY.md` kaynak bağlantılarını içerir.

## Optimizasyon katmanı için hazırlanan zemin

- Ortak `experiment_id`, UUID event/span kimliği ve parent bağlantısı.
- SQLite zaman çizelgesi + sayfalı sorgu + JSONL export.
- `observed`, `inferred`, `asserted` kanıt sınıfları.
- Monotonic süre / Unix wall timestamp ayrımı; runtime saatleri eşit varsayılmaz.
- Collector kayıtları: ad, birim, scope ve collector elapsed cost zorunluluğu.
- Session RPC kayıtlarında kaynak/timing scope; controller süresi metot benchmark'ı değildir.
- `experiment.manifest`: SDK, OS/mimari/CPU sayısı, seed ve artifact checksum'ları.
- `mark`: senaryo/müdahale işaretleri; `collect`: açık collector örnekleri.
- Bilinen hassas anahtarların redaksiyonu. Serbest metin/log içindeki sırların
  otomatik temizlendiği ileri sürülmez.

Flame graph, profiler UI ve P1–P36 performans katmanı bu sürümün kapsamı değildir.
Mevcut spark/JFR/JMH araçları korunmuştur.

## Doğrulamayı tekrarla

JDK 21 kurulu geliştirme ortamında:

```sh
python -m unittest discover -s tests -v
python scripts/validate_workbench.py
python scripts/validate_orchestration.py
```

Bu hostta Java 17 ile JVM bağımsız suite seçilerek 85 test çalıştırıldı; üç eski
JDK21 runtime testi yeniden çalıştırılmadı. `validate_workbench.py` gerçek Java17
heap fixture'ını kullanır. Yeni kabul kayıtları `verification/v0.4/` altında;
eski gerçek Paper/Fabric kanıtları ayrı korunur.
