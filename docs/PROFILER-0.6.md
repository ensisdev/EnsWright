# EnsWright 0.6 — otomatik ölçüm ve gerçek runtime kabulü

0.5'in profil okuyucusuna otomatik üretici hook'lar, bridge gerektirmeyen JVM süreç
kontrolü ve çevrimdışı API metot kontrolü eklendi. 37 profiler işlemi, 24 MCP aracı.
Java agent 0.6 olarak yeniden derlendi; diğer altı runtime JAR'ı 0.2.0'dır.
Mevcut analiz ve 36 optimizasyon başlığı için [PROFILER-0.5.md](PROFILER-0.5.md).
Bu belge önceki sürümün otomatik hook ve doğrulama sınırlarını günceller.

## Kullanım

```sh
python -m pip install -e .
enswright profiler examples/profiler-hooks-plan.json
enswright profiler examples/profiler-import-jfr.json
enswright --root .enswright profiler serve
```

`hooks.plan` yalnızca JVM argümanlarını hazırlar, süreç başlatmaz. Planın her
argümanını ayrı bir argv öğesi olarak kullanın; shell komutuna birleştirmeyin.
`hooks.status` gerçek agent raporunu okur. `hooks.import` JFR ile bu raporu birlikte
kaydeder; viewer'ın Hooks sekmesi eşleşmeyen/ölçülmeyen kategorileri gösterir.

Paper SDK:

```python
from enswright import Lab
lab = Lab('.enswright')
try:
    server = lab.paper('paper.jar', 'dist/EnsWright-PaperBridge.jar', ['MyPlugin.jar'],
        accept_eula=True,  # yalnızca EULA'yı kabul ettiyseniz
        agent_jar='dist/EnsWright-Agent.jar',
        hooks=['jdbc', 'cache', 'listener', 'task', 'packet', 'world'],
        bootstrap_cache='.enslab-downloads/bootstrap')
    # Senaryonuzu burada çalıştırın.
    server.close()
    result = lab.profiler.call('hooks.import', path=str(server.directory/'hooks.jfr'),
                               status=str(server.directory/'hooks-status.json'))
    print(result['coverage'])
finally:
    lab.close()
```

Opt-in `bootstrap_cache`, sunucu JAR'ındaki Paperclip download-context dosyasından
Mojang girdisini HTTPS ile indirip SHA-256 doğrular. Python transport/proxy ayarları
kullanılır; Java'nın doğrudan indirme erişimi gerekmeyebilir. EULA'yı kabul etmez,
JVM çalıştırmaz veya sertifika kontrolünü kapatmaz. Verilen JAR'daki URL kullanılır.

Folia veya bağımsız bir JVM için Paper bridge yüklemeyin:

```python
from enswright import Lab
lab = Lab('.enswright')
try:
    p = lab.profiler
    started = p.call('process.start', agent='dist/EnsWright-Agent.jar',
        argv=['-Xmx1G', '-jar', '/absolute/path/folia.jar', '--nogui'],
        cwd='/absolute/path/prepared-server', categories=['region', 'packet'],
        stop_command='stop')
    capture = started['capture']
    print(p.call('process.status', capture=capture))
    # Hazır olma koşulunu loglardan doğrulayın, ardından senaryonuzu çalıştırın.
    p.call('process.send', capture=capture, text='list')
    p.call('process.stop', capture=capture)
    print(p.call('process.collect', capture=capture))
finally:
    lab.close()
```

Bu yol verilen komutu çalıştırır, bounded log tutar, konsol satırı yollar, kapatır
ve son JFR/coverage raporunu içe aktarır. Hazır sunucu dizini, bağımlılıklar, EULA
ve istemci hesapları çağıranın sorumluluğundadır. Süreç başlangıcı hazır sunucu
anlamına gelmez. Normal kapatma komutu zamanında bitmezse süreç grubu sonlandırılır;
zorla sonlandırmada kanıt eksik kalabilir. `process.collect` çalışan süreci kabul
etmez; tekrarlanan başarılı collection aynı profile döner. Capture kapatma ve
collection ayrı işlemlerdir. Lab kapanması kanıtı otomatik içe aktarmaz.

İstemci/diğer JVM komutları da aynı argv/cwd yolu ile çalıştırılabilir; bu işlem
Minecraft hesabı sağlamaz ve native grafik gereksinimlerini ortadan kaldırmaz.

## Hook kapsamı

Hook'lar JVM başlangıcında açıkça etkinleştirilir. Çalışan JVM'ye attach/retransform
yapılmaz. Yardımcı sınıflar bağımlılıksız bootstrap JAR'ından yüklenir; Paperclip ve
izole driver/plugin classloader'larında aynı ölçüm durumu kullanılır.

| Kategori | Ölçülen giriş | Sınır |
|---|---|---|
| jdbc | Statement uygulamalarında execute* | En dış aynı-kategori çağrı; SQL/bind değerleri kaydedilmez; async tamamlanma süresi değil |
| cache | Caffeine/Guava getIfPresent(Object) | null/non-null hit/miss; loading get, bulk veya async oranı tahmin edilmez; shaded paket eşleşmeyebilir |
| listener | RegisteredListener.callEvent | Dispatch wrapper süresi; filtrelenmiş callback çağrılmamış olabilir |
| task | CraftTask.run; ScheduledTask run/accept | Eşleşen somut entry point; diğer scheduler iç yolları otomatik kapsanmaz |
| packet | Mojang PacketEncoder/Decoder | Codec body byte/packet; player unknown, görünmeyen framing/encryption hariç |
| world | Mojang ServerLevel.tick(BooleanSupplier) | Dünya tick gövdesi; tüm chunk/entity maliyetleri ayrı ayrı ölçülmez |
| region | Folia ConcreteRegionTickHandle.tickRegion | JVM içi handle kimliği; koordinat uydurulmaz, split/merge ilişkisi bilinmez |
| client | GameRenderer render; 1.21.4 Yarn/intermediary adları | CPU/wall gövde süresi; GPU süresi değil; yeni grafik kabulü yok |

JDBC/cache iç içe listener/task bağlamındaysa owner mevcut senkron bağlamdan
aktarılır. Async işlere owner otomatik taşınmaz. Thread başına aynı kategorinin
nested çağrıları tek dış span olarak sayılır; farklı kategori süreleri örtüşebilir.
Farklı kategori sürelerini toplayıp toplam CPU maliyeti diye sunmayın.

`hooks.status` her kategori için disabled, unmatched, transformed-unobserved veya
measured döndürür. Eşleşmiş sınıf olay üretmediyse sıfır maliyet sonucu çıkarılmaz.
Agent varsayılan 200 bin, en fazla 500 bin hook girişini kabul eder; sınıra takılan
olaylar ayrı sayılır ve profile partial işlenir. Hook kayıtları hassas argümanları
almamayı amaçlar; stack/sınıf/plugin adları hâlâ özel bilgi içerebilir.

JFR **en fazla 64 MiB / 5 dakika** rolling retention kullanır. Coverage sayaçları
süreç yaşamını, JFR dağılımları dosyada kalan olayları anlatır. Tüm yaşamın eksiksiz
olay arşivi olduğu iddia edilmez. Ölçüm hook'larının kendi maliyeti vardır; bağımsız
control koşusuyla karşılaştırılmalıdır. JFR kapanışında JVM ile yarışan hook sırası
setDestination/dumpOnExit ile tek yazıcıya bırakılır; agent shutdown hook’u ayrıca stop/close/dump yapmaz; zorla kill her zaman kurtarılamaz.
Owned süreç/Session kapatılmadan önce agent’ın token korumalı loopback snapshot
ucundan ayrıca `hooks-checkpoint.jfr` alınır. Çıkış dosyası yok/boş/geçersizse bu
checkpoint kullanılabilir; kaynak dosyası ve `pre_shutdown_checkpoint=true` açıkça
kaydedilir, sonraki kapanış olayları dahilmiş gibi gösterilmez. Doğal çıkışı erken
biten bir JVM için önceden checkpoint alınamamış olabilir. Control token export
coverage nesnesine kopyalanmaz. Status dosyası değişimindeki geçici okuma boşluğu
için sınırlı tekrar yapılır; kalıcı bozuk veri başarılı sayılmaz.

## API sürüm hatasını çalıştırmadan bulma

```python
report = lab.profiler.call('compatibility', plugin='MyPlugin.jar',
    classpath=['target-paper-api.jar', 'Vault.jar', 'PlaceholderAPI.jar'], java_release=21)
print(report['status'], report['missing_methods'])
```

Verilen gerçek classpath üzerinde static method descriptor'ları ve superclass /
interface kalıtımı kontrol edilir. Eksik metot ve Java bytecode uyuşmazlığı ayrı
raporlanır. Eksik classpath/duplicate sınıf/dynamic çağrı inconclusive bırakılır.
Multi-release JAR manifest'i ve hedef Java sürümü dikkate alınır. Bu denetim
reflection, field linkage, erişim/modül kuralları veya gerçek plugin loader'ını
kanıtlamaz. `no-static-method-conflict-found` uyumluluk sertifikası değildir.

## Kanıtlar ve mevcut sınırlar

- `verification/v0.6/tests.txt`: JDK21 runtime entegrasyonları dahil 138 Python testi, atlama yok.
- `hooks/`: normal ve izole classloader, sekiz kategori, orijinal dönüş/exception,
  olay limiti ve bootstrap köprüsü; gerçek -javaagent/JFR koşuları.
- `libraries/`: gerçek **H2 2.3.232**, **Caffeine 3.2.3**; üç hit, bir miss,
  hata davranışı ve SQL/cache değerlerinin rapora alınmaması.
- `servers/`: gerçek **Paper 1.21.4 build 232**, **1.21.11 build 132**;
  bridge, bot, menü açma/tıklama/kapatma ve mesajlar; listener/task/packet/world.
- `folia/`: gerçek **Folia 1.21.11**, agent-only süreç, bot bağlantısı/konsol,
  gerçek region ve packet olayları. `world.tick` bu Folia koşusunda eşleşmedi;
  region gövdesi ölçüldü. Bu, tam Bukkit RPC bridge kabulü değildir.
- `browser.json`: Chromium; 13 görünüm, desktop/mobile, authenticated HTTP,
  çevrimdışı file viewer ve not kaydetme. Görsel piksel regresyonu iddiası yok.
- `profiler/`: gerçek geçmiş spark/JFR + yeni custom-event fixture analizi/MCP.

**Tamamlanmış sayılmayanlar:** Folia için region/entity/global sahipliğine göre
genel Bukkit nesne/reflection RPC; 1.21.11 MockBukkit runtime'ı; Canvas'ın belirli
bir build'iyle kabul; yeni Fabric grafik istemci kabulü. Bu ortamda Xvfb yoktu ve
paket kurulumu setgroups/setegid izin kısıtıyla engellendi. Client matcher'ı fixture
ile test edildi; önceki gerçek grafik kabulü hâlâ 0.2 / 1.21.4 kaydıdır.

Bu sınırlar açıkken tüm Minecraft API'sini veya tüm fork'ları desteklediği iddia
edilmez. Yeni ortamlar `profiles` kataloğunda ayrı tutulur; eksik ölçüm fallback
sayacına dönüştürülmez. Oyun verisi, hesap, yeni H2/Caffeine test JAR'ları, JDK ve
Chromium dağıtım ZIP'ine dahil edilmez.
