# İstenen kapsamın karşılığı

| İstenen yetenek | EnsWright'daki karşılığı |
|---|---|
| Ajan terminalinde kod çalıştırsın | Python SDK, CLI ve MCP; ayrı JVM çalışma süreçleri |
| Direkt JAR alıp içindekileri bulsun | Descriptor/sınıf/resource keşfi; runtime komut/listener/task keşfi |
| Sunucusuz metot çalıştırıp değerlendirsin | MethodRuntime, açık Java imzaları ve JMH fixture'ları |
| Menü nasıl görünüyor JSON'a aktarsın | Gerçek inventory durumu, item bileşenleri, semantik HTML |
| Kapandıktan sonra çıkan mesajı görsün | Mock mesaj kuyruğu ve gerçek istemciden alınan mesajlar |
| Paper ortamını taklit etsin | MockBukkit adapter'ı ve canlı nesne API erişimi |
| Gerektiğinde Paper ve client açsın | Checksum'lı hazırlama, süreç yönetimi, Fabric köprüsü |
| Minecraft'ta etkileşime geçsin | Oyuncu/world/inventory komutları, geniş API handle'ları, UI girişleri |
| Rapor sunucudan gelsin | ServerObserver, event/metric/snapshot raporu, thread dump, JFR |
| spark thread'lerini ajan okusun | DOM gerektirmeyen JSON/protobuf/gzip okuyucu ve sıcak metot sıralaması |
| Senaryoları ajana bırakalım | Deklaratif senaryolar, wait/repeat/parallel, menü keşfi, seeded properties |
| Puanlayıp geliştirsin | Açık bütçe puanları, aday patch deneyleri, davranış kapısı ve JMH karşılaştırması |
| Değişiklik bozulma yaratmasın | Aynı oracle'lar, mutasyon deneyi, görsel diff ve izole kaynak kopyaları |

Burada "Minecraft'taki her şey" için tek tek binlerce özel komut yazmak yerine,
canlı public API nesnelerine erişim ve gerçek Minecraft çalışma ortamları
sağlanır. Ajan desteklenen hazır eylemleri kullanabilir; daha özel API'leri
keşfedip çağırabilir veya adapter geliştirebilir. Bunun tüm kapalı/internal
metotları otomatik çözümleyen evrensel bir emülatör olduğu ileri sürülmez.

## 0.3.0 genişlemesi

| Alan | Durum |
|---|---|
| Çoklu plugin matrisi | Uygulandı; yeni JVM başına kombinasyon; workflow fixture testleri |
| Ekonomi/eşya durum modeli | Uygulandı; açık delta ve gözlem oracle'ları; dupe fixture'ı yakalanır |
| Git ilk regresyon araması | Uygulandı; gerçek geçici Git deposuyla test edildi |
| JMH CI kapısı | Uygulandı; pass/regression/inconclusive ayrımı |
| Görsel profil matrisi | Uygulandı; temiz client klasörü; workflow/PNG fixture testi |
| Uzun süreli ölçüm | Uygulandı; JSONL, eğim ve bütçeler; leak kanıtı değildir |
| Sürüm kabul kataloğu | Uygulandı; gerçek kabul 1.21.4; 1.21.11 doğrulanmadı |
| Folia çalıştırma köprüsü | Desteklenmiyor; scheduler/ownership adapter'ı gerekli |

Yeni parçaların kullanımı, bu turdaki test sınırı ve sonraki geliştirmeler
[RELEASE-0.3.md](RELEASE-0.3.md) içinde. Tüm Minecraft API'si ve tüm platformlar
bitmiş gibi sunulmaz.

## 0.4 genişlemesi

Önceki 36 fikir [WORKBENCH-0.4.md](WORKBENCH-0.4.md) içinde tek tek kod
giriş noktası ve kabul sınırıyla eşlenir. Özellikle ham input/fizik kaydı, tam
görsel anlama, Folia ve gerçek OCI kabulü tamamlanmış sayılmaz. Profiler UI
başlatılmadı; ortak telemetry/collector/provenance sözleşmesi hazırlandı.
