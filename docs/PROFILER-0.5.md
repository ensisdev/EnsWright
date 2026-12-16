# EnsWright 0.5 — optimizasyon çalışma alanı

Bu sürüm kaydıdır. Güncel otomatik hook ve gerçek oyun kabulü: [PROFILER-0.6.md](PROFILER-0.6.md).

SDK, CLI ve `enswright_profiler` MCP aracı aynı 28 işlemi kullanır. Yerel web arayüzü
flame graph, call tree, sıcak metotlar, süre dağılımları, thread, allocation/GC,
özel sistem olayları, bölge görünümü, benchmark, karşılaştırma ve notlar sunar.
Bu bir gözlem ve kontrollü deney katmanıdır. Her plugin için otomatik teşhis veya
hatasız optimizasyon sözü vermez; patch kabulü davranış oracle'ı gerektirir.

## Başlangıç

Proje dizininde `python -m pip install -e .` ardından:

```sh
enswright profiler examples/profiler-import-jfr.json
enswright profiler examples/profiler-import-spark.json
enswright --root .enswright profiler serve
```

Terminalin yazdığı yerel URL'yi açın. Sunucu loopback üzerinde bearer token,
Host/Origin kontrolü ve CSP kullanır; kullanıcılar arası hesap/rol sistemi değildir.
Ctrl+C kapatır. CLI planı `{ "action": "...", "arguments": {...} }` biçimindedir.
`examples/profiler-catalog.json` tüm işlemleri listeler. Kök dizini her çağrıda aynı
tutun; SQLite deposu bu kökün profiler çalışma alanıdır.

İlk örnekler paketteki **önceki gerçek Paper 1.21.4** kayıtlarını analiz eder.
Yeni sunucu başlatmazlar. Kendi `.jfr`, `.sparkprofile`, JMH JSON veya canonical
JSON dosyanızı web arayüzünden ya da SDK üzerinden içe aktarabilirsiniz.

```python
from enswright import Lab

lab = Lab('.enswright')
try:
    p = lab.profiler
    imported = p.call('import', kind='jfr', path='recording.jfr')
    ident = imported['id']
    print(p.call('query', profile=ident, view='hotspots',
                 filters={'metric': 'execution-samples', 'unit': 'samples'}))
    print(p.call('summary', profile=ident))
    p.call('source.link', profile=ident, root='plugin-source')
    p.call('annotate', profile=ident, note={'text': 'Market senaryosu sonrasında'})
    p.call('export', profile=ident, path='profile.html')
    p.call('bundle', profile=ident, path='evidence.zip')  # yeni hedef dosya
finally:
    lab.close()
```

`import` türleri: `jfr`, `spark`, `trace`, `jmh`, `canonical`.
JFR dönüştürücü JDK'nin RecordingFile API'sini kullanır (JDK 17+);
Minecraft runtime'ları hâlâ **JDK 21** gerektirir.
JMH kayıtları benchmark tablosunda kalır; stack örneğine dönüştürülmez.
`benchmarks.compare` iki JMH profilini mevcut JMH kapısından geçirir.

## Canlı kayıt ve senaryo işaretleri

Açık Lab oturumuyla `live.start(session=env.id, plan=...)` kullanın. Oturum kimliğini
kendi oturumunuzdan alın; SDK nesnesinin kimlik alanını `lab.sessions` üzerinden de
bulabilirsiniz. `capture.presets` örnek sınırlı planlar döndürür. Plan örneği:

```json
{
  "interval_seconds": 1,
  "duration_seconds": 60,
  "max_samples": 1000,
  "thread_dump": true,
  "jfr_seconds": 15,
  "cooldown_seconds": 30,
  "triggers": [{"probe": "heap.used", "op": "gt", "threshold": 536870912}]
}
```

Heap eşiği yalnızca örnektir. Kayıt heap/thread sayaçlarını ve RPC maliyetini toplar;
önceki ölçümleri sınırlı halka tamponunda tutup olay anında dondurur. Thread dump
ve kendi başlattığı JFR kaydı capability kontrolüne bağlıdır. Mevcut kullanıcı
JFR kaydını devralmaz. `live.status` ve `live.stop` capture kimliği kullanır.
Lab kapanırken monitör oturumlardan önce kapanır. Örnekleme aralığı MSPT değildir.

`clock.calibrate` uzak `System.nanoTime` saatini RTT belirsizliğiyle eşler.
`journal.import` runtime journal olaylarını bu kalibrasyonla işaretlere ekler.
Kalibrasyonsuz trace zamanı JFR zamanına otomatik yapıştırılmaz.

Python işlemleri veya harici adapter için açık enstrümantasyon:

```python
from enswright.profiler_live import Probe
from enswright.profile import write_profile

probe = Probe()
with probe.operation('market-load', kind='enswright.database.query', owner='MyPlugin'):
    load_market_data()  # uygulamanızın gerçek çağrısı
probe.gauge('queue.depth', 3, unit='items', scope='market-worker')
write_profile(probe.profile, 'instrumented.json')
```

Java adapter'ları aynı ad alanında özel JFR olayları üretebilir. Fixture örneği:
`scripts/fixtures/EnsWrightProfilerFixture.java`. Bu fixture gerçek Minecraft hook'u
kurmaz. Cache için hits/misses ve `counter_mode=delta|cumulative`, paket için
bytes/direction/player, bölge için region/x/z ve süre açıkça sağlanmalıdır.

## 36 başlığın karşılığı ve sınırı

| No | Başlık | Uygulama ve sınır |
|---|---|---|
| P1 | Canlı çalışma alanı | SQLite + canlı HTTP görünümü; yerel tek kullanıcı |
| P2 | Flame/call tree | Filtreleme, zoom, arama; kaynak profil çözünürlüğüyle sınırlı |
| P3 | Senaryo korelasyonu | Kalibre journal ve özel işaretler; belirsizlik korunur |
| P4 | Tetikleyiciler | Sayısal probe eşiği ve cooldown |
| P5 | Olay dondurma | Sınırlı prelude + thread/JFR olay kaydı |
| P6 | Plugin maliyeti | Prefix veya gerçek JAR sınıf kataloğu; ortak sınıf belirsiz kalır |
| P7 | İşlem süreleri | Ölçülen span p50/p95/p99; nested süreler toplanıp CPU sayılmaz |
| P8 | Thread | Stack filtreleri ve dump analizi |
| P9 | Lock/deadlock | JVM dump wait-for döngüsü; her async bekleme ilişkisi bilinmez |
| P10 | Allocation | Sample tahmini, TLAB rezervi ve outside-TLAB ayrı metrikler |
| P11 | GC | JFR GC süreleri ve heap serisi |
| P12 | Heap referansları | Mevcut HPROF rootpaths ve iki histogram farkı; tek başına leak kanıtı değil |
| P13 | Task maliyeti | Ölçülen trace/span ve Workbench gözlemleri; otomatik tüm task hook'u yok |
| P14 | Event maliyeti | Açık event adapter span'ları; otomatik tüm listener hook'u yok |
| P15 | Dünya maliyeti | World/region etiketli özel span'lar; tüm chunk/entity maliyeti otomatik ölçülmez |
| P16 | Folia bölgeleri | Bölge haritası ve süre dağılımı; Folia scheduler runtime kabulü yok |
| P17 | Veritabanı | Özel query span grupları; SQL driver otomatik yakalama yok |
| P18 | Cache | Delta/cumulative sayaçları, hit oranı; cache adapter'ı gerekir |
| P19 | Ağ | Özel paket sayısı/byte; protokolün tamamını otomatik yakalamaz |
| P20 | Client | Özel client span'ları ve mevcut Fabric gözlemleri; tam GPU profiler değil |
| P21 | Özellik yükü | Mevcut senaryo/soak/matrix runner; gerçek iş yükünü kullanıcı tanımlar |
| P22 | Kapasite | Mevcut load/soak ve bütçe kapıları; evrensel oyuncu kapasitesi tahmin edilmez |
| P23 | Nedensel deney | Seed'li randomize tekrarlar; reset/eşdeğerlik runner sorumluluğunda |
| P24 | Profil farkı | Aynı metrik/birimle ham ağırlık farkı; tek başına hızlanma hükmü yok |
| P25 | Aday önceliği | Ölçüme dayalı sıcak nokta hipotezleri; kök neden kanıtlandı denmez |
| P26 | Kod deneyi | Mevcut izole edit/build/behavior/JMH runner; otomatik merge yok |
| P27 | Config taraması | En fazla 64 kombinasyon; açık exact-edit şablonları |
| P28 | Bütçeler | Açık metrik bütçeleri ve mevcut score/gate |
| P29 | Ölçüm güveni | Seed'li bootstrap, min. tekrar, yön seçimi; confounder'ları silmez |
| P30 | Gözlem maliyeti | RPC süreleri ve kayıt limitleri; gerçek overhead için control koşusu gerekir |
| P31 | Kaynak bağlantısı | Açık kaynak kökü ve sınıf adından snippet; generated/relocated kaynak kontrol edilmeli |
| P32 | Ajan sorguları | 28 typed işlem; CLI/SDK/MCP; eval veya gömülü LLM yok |
| P33 | Ortak inceleme | Profil notları ve paylaşılabilir export; eşzamanlı hesap/RBAC sistemi yok |
| P34 | Geçmiş/regresyon | Profil deposu, JMH karşılaştırma ve mevcut bisect; immutable revision sistemi yok |
| P35 | Paylaşım | Bağımsız HTML + hash manifestli ZIP; çevrimdışı viewer canonical JSON alır |
| P36 | Kanıt | Birim/ham kaynak/provenance/uyarı içeren rapor; eksik ölçüm açık kalır |

## Güvenilir karşılaştırma

`trials.compare` bağımsız tekrarları karşılaştırır. En az beş pozitif ölçüm gerekir;
az tekrarda sonuç inconclusive kalır. `lower_is_better=False` throughput içindir.
`profiler_experiments.repeated_trials` varyant sırasını seed ile randomize eder;
runner fixture'ı resetlemeli, davranışı ve yükü eşdeğer tutmalıdır.
`tune` açık kaynak/config edit kombinasyonlarını mevcut izolasyon ve davranış/JMH
kapısına yollar. Tek bir profil veya düşük p95 otomatik patch kabulü değildir.

## Veri doğruluğu ve limitler

Canonical şema `enswright.profile/v1`: frames, samples, spans, series, markers,
sources, environment, warnings, complete; ayrıca benchmark ve source_links.
CPU örneği, spark native ağırlığı, allocation tahmini ve byte rezervi karıştırılmaz.
Spark zaman penceresi eşlemesi çözülmediği için stack zaman damgası **null** kalır;
zaman filtresi bu örnekleri hariç tutar. Plugin sınıf sahipliği çağıranın sorumluluğu
anlamına gelmez. Aynı sınıf birden çok JAR'daysa belirsizlik korunur.

Sınırlı girişler: 500 bin canonical kayıt, 200 bin frame, 512 stack derinliği;
JFR 256 MiB ve dönüştürülmüş çıktı 128 MiB; HTTP import 32 MiB; live kayıt bir saat
ve 10 bin poll ile sınırlıdır. Daha büyük yerel girişler ilgili parser limitine
tabidir. Bu araç güvenilmeyen JAR çalıştırma sandbox'ı değildir.
Kaynak snippet, stack, özel olay etiketi ve kullanıcı notları hassas veri içerebilir;
export paylaşırken içeriği inceleyin. Otomatik scrub her türlü sırrı tanımaz.

## Bu sürümün doğrulaması

`verification/v0.5/tests.txt`: 124 seçili Python testi geçti; `test_runtime.py` içindeki
üç JDK21 entegrasyon testi bu JDK17 ortamında yeniden çalıştırılmadı.
`verification/v0.5/acceptance/`: önceki gerçek Paper spark/JFR kayıtlarının yeniden
analizi, yeni Java17 JFR fixture'ı, MCP, kaynak/not/export/bundle kabulü.
Fixture cache hit oranı %75, paket toplamı 1024 byte, bölge tick olayı 8.
Bunlar üretim Minecraft SQL/cache/packet/Folia hook kabulü değildir.
HTTP token/Origin kontrolleri, JavaScript syntax ve analiz çekirdeği test edildi;
tarayıcıda render/piksel kabulü yapılmadı. Yeni Paper/Fabric veya farklı API sürümü
kabulü yok; 1.21.11/Folia/Canvas uyumluluğu bu sürümün iddiası değildir.
