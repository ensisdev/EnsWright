# EnsWright DeepTest 0.9

DeepTest, mevcut EnsWright araçlarını ayrı süreçlerde çalıştıran kalıcı deney
koordinatörüdür. CLI, Python ve MCP aynı iş kuyruğunu kullanır. Kaynak/JAR keşfi,
sürüm/platform/senaryo matrisi, uzman işçiler, bağımsız tekrar, sınırlı hata
küçültme, araştırma görevleri ve JSON/HTML kanıt raporu bir aradadır.

**Her hatayı bulma veya bütün Minecraft davranışlarını taklit etme garantisi
vermez.** Bir komutun çalışması, iş kuralının doğru olduğu anlamına gelmez.
Senaryolarda açık oracle/assertion ve gözlemler gerekir. Henüz çalıştırılmayan,
uygunsuz veya desteklenmeyen işler başarılı sayılmaz.

## Başlangıç

```python
from enswright import DeepTest

lab = DeepTest('.enswright-deep')
lab.submit({
    'schema': 'enswright.deep-plan/v1',
    'jobs': [{
        'id': 'project-inspection', 'kind': 'inspect',
        'payload': {'jar': 'my-plugin.jar', 'source': 'my-plugin'},
        'resources': {'cpu': 1, 'memory_mb': 512, 'clients': 0}
    }]
})
result = lab.run(max_workers=4,
                 capacity={'cpu': 4, 'memory_mb': 8192, 'clients': 4})
print(result['counts'], result['findings'], result['pending'])
lab.close()
```

```sh
python -m pip install -e '.[visual]'
npm ci --ignore-scripts --no-audit --no-fund --prefix bot-runtime
enswright --root .enswright deep examples/deep-catalog.json
enswright --root .enswright deep examples/deep-submit.json
enswright --root .enswright deep examples/deep-run.json
enswright --root .enswright deep examples/deep-report.json
```

CLI eylem dosyaları `{action, arguments}` biçimindedir. `Lab.deep.call(...)`
ve MCP `enswright_deep` aynı 22 eylemi sunar. MCP toplam 25 araçtır. SDK doğrudan
`DeepTest` kullanılmasını da destekler. `server.start` uzun yaşayan SDK/MCP
oturumunda kullanılmalıdır; CLI işlem kapanınca sahip olduğu sunucuyu kapatır.

## İş modeli

| Tür | Gerçek yürütme |
|---|---|
| inspect | JAR descriptor/bytecode ve sınırlı kaynak davranış haritası |
| scenario | Yeni mock/method/Paper/runtime/network ortamı; declarative senaryo ve oracle |
| workbench | Mevcut discovery, actor, fault, heap, ekonomi, kayıt, görsel ve repair araçları |
| profiler | Mevcut spark/JFR/JMH ve profiler araçları |
| command | Shell kullanmadan argv; ayrı çalışma kopyası; isteğe bağlı Docker |
| performance | Ayrı zamanlanmış ortamlar, ısınma koşuları, tekrarlar, ham örnekler ve bütçe puanları |
| minimize | Aynı hata imzasını arayan, her adayda yeni ortam açan bounded ddmin |
| compare | Kaydedilmiş gözlemler arasında ignore alanlı yapısal fark |
| repair | SHA-256 önkoşullu açık editler, ayrı çalışma kopyası, regresyon komutları, diff |
| research | Harici akıl yürütme ajanının lease ile aldığı araştırma görevi |

İşler `id`, `kind`, `payload`, `depends`, `resources`, `timeout`, `labels`,
`max_attempts`, `feature`, `role` ve isteğe bağlı `target_label` taşır.
`depends` varsayılan olarak bağımlılığın geçmesini bekler. `after_any=true`
terminal hata sonrası teşhis işleri içindir. Döngüler ve bulunmayan bağımlılıklar
kuyruğa kabul edilmez. Aynı ID/aynı içerik yeniden gönderilebilir; farklı içerik
eski işi sessizce değiştiremez.

Durumlar: queued, running, passed, failed, error, unsupported, cancelled, blocked.
`failed` gözlenen test/oracle hatası; `error` süreç/fixture/geçersiz senaryo gibi
çalıştırma sorunudur. Araştırma ajanının yazdığı hipotezler plugin kusuru diye
onaylanmaz. Hiç iş yoksa veya sonuç eksikse genel `passed=null` olur.

## Kaynaklar ve izolasyon

CPU, memory_mb ve clients kabul bütçeleridir. Aynı `host` altındaki aktif işler
birlikte hesaplanır. `max_workers` yerel süreç sayısını sınırlar. Performance
işleri otomatik exclusive olur; aynı host'taki başka işlerle üst üste başlamaz.
Farklı makineler için farklı host etiketleri kullanılmalıdır.

Her işin ayrı klasörü, Lab'ı, dünya/veri dosyaları ve sunucu portu vardır. Süre
sınırı süreç grubunu durdurur; disk büyümesi `disk_mb` ile denetlenir. Yerel
süreçler güvenlik sandbox'ı değildir. Kötücül biçimde ayrılmış çocuk süreçler,
RAM/CPU'nun sert sınırlandırılması ve güvenilmeyen JAR için gerçek sandbox gerekir.

`command` payload'ında `isolation=docker`, `image`, `argv`, isteğe bağlı `source`
verilebilir. Konteynerde network=none, read-only root, cap-drop=ALL,
no-new-privileges, pids/CPU/memory sınırları ve ayrı yazılabilir /work bulunur.
Docker yoksa unsupported döner; yerel çalıştırmaya sessiz geçilmez.
`containers/Dockerfile.deep` JDK21/Python/Node test imajı içindir. İmaj oluşturma
ve dağıtma otomatik yapılmaz. Tekrarlanabilir CI için base/image digest'ini
sabitleyin; farklı Java bantları için ayrı imaj/worker gerekir. Bu sürümde gerçek
Docker koşusu yapılmadı.

## Sürüm, platform ve bağımlılık matrisi

`deep.plan(targets, scenarios, dependency_sets=..., seed=42)` hedef ve senaryoların
çarpımını, ayrıca bağımlılık kümelerini üretir. `max_jobs` çoğalmayı sınırlar.
Farklı Paper/Purpur/Leaf/Spigot/Folia/Java hedefleri ayrı target girdileridir.
`runtime.coverage` yayımlanmış hedefleri seçmek için kullanılır; yok sürüm
başka yazılımla doldurulmaz. 0.8'in 600 hücresi 0.9'da yeniden koşulmuş değildir.

Runtime hedef örneği:

```python
target = {
    'id': 'paper-1.8.8', 'backend': 'runtime', 'family': 'paper',
    'version': '1.8.8', 'cache': '.enslab-downloads', 'java': '/jdk8/bin/java',
    'resources': {'cpu': 1, 'memory_mb': 1536, 'clients': 1},
    'options': {'accept_eula': True, 'plugins': ['my-plugin.jar']},
    'start': {'mode': 'legacy', 'legacy_bridge': 'dist/EnsWright-LegacyBridge.jar',
              'ready_timeout': 120},
    'bots': {'runtime': 'bot-runtime/index.mjs', 'players': [
        {'name': 'EnsDeepBot', 'port': '${port}', 'version': '1.8.8'}]}
}
```

`scenario` biçimi mevcut `enswright.scenario/v1`'dir. Bot adımları `target=bot`,
sunucu adımları varsayılan `server` kullanır. `setup` her yeni ortamda tekrar
çalışır. `probes` gözlem toplar; `rules` mevcut check_rule dilini kullanır.
Setup hatası plugin davranış hatasıyla karıştırılmaz. Yerel yolların worker
makinesinde var olması gerekir.

## Çok sunuculu hedef

`backend=network`, `nodes`, `primary`, `connect` verilir. Node'lar sırayla
hazırlanır. Sonraki node ayarlarında `127.0.0.1:${backend.port}` gibi referanslar
çözülür. Primary bridge işlemlerini, connect botun giriş portunu belirler.
Her node kendi JDK/Lab'ına sahiptir. Bridge sunucuları senaryoda node adıyla da
çağrılabilir. Proxy kimlik aktarımı/premium auth ayrıca test edilmelidir.
Çalışan örnek üreticisi: `scripts/validate_deep_network.py`.

## Araştırma ve ajan döngüsü

EnsWright içine gizli bir model/API anahtarı eklenmez. Claude Code, Codex veya başka
bir ajan MCP üzerinden `claim(kinds=['research'])`, `heartbeat`, `complete`
çağrılarını kullanabilir. Yanıtta observations, hypotheses, citations,
proposed_jobs ve remaining_unknowns alanları önerilir. Araçlar:

- `source.search`: sınırlı, literal kaynak araması ve satır kanıtları.
- `evidence.read`: run dizinindeki sınırlı metin kanıtı; token/SQLite dosyaları kapalı.
- `research.task`: bulgu için açık araştırma sözleşmesi oluşturur.
- `research.apply`: tamamlanan araştırmadaki en fazla 20 somut deneyi kuyruğa alır.

Öneri yazılması deneyi çalıştırmaz. `research.apply` açık çağrısı deneyleri başlatır.
`research_failures=true` plan seçeneği başarısız testlerden araştırma işleri üretir.
Ajan bulunmadığında bunlar pending kalır; uydurma araştırma sonucu üretilmez.
Kaynak/API/doküman araştırmasını harici ajan yapar ve kaynağını belirtir.

`verify_failures=true` başarısız hücreyi başka süreç/yeni ortamda tekrarlar.
Aynı imza tekrar ederse independently-reproduced, tekrar geçerse
intermittent-or-environment-sensitive raporlanır. Aynı oracle'ın tekrarı ikinci
bir bağımsız iş kuralı doğrulaması değildir.

`minimize_failures=true` scenario işleri için sınırlı küçültme üretir. Setup sabit
kalır; farklı assertion/actual hatası aynı bug diye sayılmaz. Budget bitince
`budget_exhausted=true` döner; en kısa senaryonun bulunduğu iddia edilmez.

## Uzak işçi, lease ve devam etme

SDK `server.start` yalnızca loopback'e bağlı, Bearer token'lı broker açar. Token
ayrı 0600 dosyaya yazılır. Uzak makineler SSH tüneli üzerinden bağlanabilir.
`remote.work(url, token, root, host, capacity, labels, path_map)` bir makinede
işleri çekip yürütür. Runtime ve plugin dosyaları imajda/worker'da hazırlanmalı
ve gerekirse path_map ile eşlenmelidir. Broker keyfi dosya senkronizasyonu yapmaz.
Küçük sonuç/log kanıtları hash'leriyle koordinatöre yüklenir.

Lease süresi dolar ve worker dönmezse attempt bütçesine göre iş yeniden alınır.
Eski token'la sonuç yazılamaz. Aynı dizinle yeni DeepTest açılması bitmiş işleri
tekrar koşmaz. `cancel` lease'i geri alır; `retry` açık hata seçimi ve kalan
attempt bütçesi gerektirir. Event journal görev geçişlerini saklar.

## Önceki 20 başlığın karşılığı

| Başlık | Karşılığı |
|---|---|
| Proje tanıma | deep.discover; descriptor, bytecode, kaynak ipuçları |
| Senaryo üretimi | deep.generate, Workbench goal.generate/search; açık oracle gerekir |
| Ortam seçimi | mevcut backend.choose/escalate ve exact runtime target |
| Hata küçültme | automatic minimize job ve mevcut Workbench minimizer |
| Kayıt/tekrar | record.*, replay işleri; seed ve sıra saklanır |
| Sürüm karşılaştırma | compare job, differential, profiler.compare |
| Oyuncu modelleri | persona, actors, capacity işlerini paralel kuyrukta yürütme |
| Arıza enjeksiyonu | network.*, timing.crash, checkpoint/lifecycle |
| Para/eşya bütünlüğü | model/roles/migration oracle'ları; gerçek market kabulü |
| Folia thread doğruluğu | region/packet ölçüm ve actor deneyleri; tam Bukkit ownership RPC yok |
| Bellek/görev sızıntısı | heap.analyze, lifecycle ve owner/probe karşılaştırmaları |
| Görsel kabul | mevcut client/layout/visual_matrix araçları; grafik bridge 1.21.4 sınırında |
| Sunucu ağı | yeni network target; Velocity/Bungee gerçek kabulü |
| Bağımlılık kombinasyonları | dependency_sets, dependencies.resolve ve matrix sınırı |
| Performans deneyleri | exclusive scheduling, tekrarlar, ham örnekler, bootstrap aralığı |
| Kanıtlı puan | ölçülen metrik/bütçe oranı; ölçülmemiş değer null |
| Düzeltme döngüsü | repair işçisi, mevcut repair_trials adversarial gate, diff |
| İzolasyon | owned processes ve isteğe bağlı Docker command işleri |
| Tek ajan arayüzü | DeepTest SDK, CLI, enswright_deep MCP |
| Kanıt merkezi | kalıcı kuyruk, feature coverage, hash'li export ve HTML/JSON |

Bu eşleme her başlığın her plugin/sürümde tam otomatik kabul gördüğü anlamına
gelmez. İş kuralı, uyumlu istemci, Folia ownership veya özel bağımlılık adapter'ı
olmadan sistem bu eksikleri aşılmış gibi raporlamaz.

## Performans ve düzeltme anlamı

Performance en az üç ölçüm tekrarı ister; her tekrarda temiz ortam açar.
Controller scenario_elapsed_ms, plugin method CPU veya MSPT değildir. Yeni JVM
her koşuda açıldığından ısınma koşuları JIT steady-state kanıtı sayılmaz.
Gerçek CPU/allocation/GC/region ölçümü için agent/native profiler/JMH işi kullanın.
Mean/median/min/max, ham örnekler ve bootstrap mean 95% aralığı saklanır.
Puan yalnızca açık bütçeye uyumdur; evrensel optimizasyon notu değildir.
Ölçülmeyen bütçe geçmez, unsupported/inconclusive kalır.

Repair yalnızca ajanın verdiği editleri, beklenen preimage SHA-256 eşleşirse
kopyaya uygular. Regresyon komutları zorunludur. Asıl kaynak değiştirilmez;
birleştirme veya yayın yoktur. Daha güçlü baseline/reproducer/adversarial
karşılaştırması mevcut Workbench repair_trials aracındadır.

## 0.9'da gerçekten test edilenler

- 193 Python testi; kuyruk yarışları, lease fencing, DAG, kaynak/exclusive,
  süreç paralelliği, timeout/çocuk süreç grubu, iptal, retry/resume, broker auth,
  uzak işçi protokolü, artifact hash, repair guard ve HTML escaping dahil.
- Paper 1.8.8, Paper 1.12.2 ve resmî derlenmiş Spigot 1.8.8 üzerinde botla gerçek
  menü satın alma: bilerek duplicate-charge açılmış üç hata ve düzeltilmiş üç geçiş.
- Hatalı üç hücrenin ayrı süreçlerde yeniden üretimi; bir hata için 8 deney bütçeli
  küçültme: 5 adımdan 4'e, bütçe tükendi; global minimum iddiası yok.
- Bir warmup + üç ölçüm tekrarıyla ayrı zamanlanan gerçek market performans işi.
- Yeni network target ile Velocity ve BungeeCord üzerinden iki gerçek menü akışı.
- Loopback broker üzerinden ayrı worker çalışma dizini ve sonuç/kanıt aktarımı.
  Başka fiziksel makinede/SSH üzerinde koşulmadı.
- Chromium ile 11 satırlı rapor, filtre ve bağımsız tekrar bulgusu doğrulandı.

Gerçek testi yeniden çalıştırmak için:

```sh
python scripts/validate_deep.py --java8 /jdk8/bin/java --cache .enslab-downloads --runs .enslab-game-runs/my-deep-test --output verification/my-deep-test --accept-eula
```

İsteğe bağlı CI `deep_tests` + `accept_eula` girdileriyle aynı kabulü Paper
hedeflerinde koşar; release'in Spigot hedefi ayrıca resmî BuildTools çıktısıyla
`--spigot` verilerek çalıştırılmıştır.

`verification/v0.9/result.json` toplu kabul kaydıdır. Bilerek hatalı fixture'ın
`deep-report.json` sonucu false olması beklenir; harness kabulü bu hataların
bulunmasını ve fixed sürümlerin geçmesini doğrular. Docker, yeni grafik Minecraft
istemci koşusu ve bütün Folia/sürüm hücreleri bu sürümde kabul görmüş sayılmaz.
Sunucu JAR'ları dağıtımda yoktur; 11 EnsWright JAR'ı ve Python wheel dahildir.
