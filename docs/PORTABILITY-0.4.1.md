# EnsWright 0.4.1 — saha geri bildirimi düzeltmeleri

0.3 üzerinde Windows/Türkçe locale ile bildirilen iki kusur güncel SDK'ya
uyarlandı. Bu bir taşınabilirlik/diagnostics düzeltmesidir; 1.21.11 veya Folia
adapter'ı eklenmiş sayılmaz. Java runtime JAR'ları değişmedi.

## Düzeltilenler

- `Lab.mock`, `Lab.method`, `Lab.paper` ve doğrudan Java ile client başlatma ortak
  locale/UTF-8 varsayılanları kullanır. Fabric provisioning de aynı ayarları üretir.
- Varsayılan JVM locale `en-US`; file/stdout/stderr UTF-8 olarak seçilir. JDK17 ve
  modern JDK stdout/stderr property adları birlikte verilir.
- `OwnedProcess` stdin/stdout/stderr kodlamasını Python/Windows varsayılanına
  bırakmaz. Tanı loglarında bozuk byte'lar replacement ile okunur; okuma thread'i
  sessizce düşmez. RPC stdout strict UTF-8'dir.
- Bozuk RPC byte dizisi açık `ENCODING_ERROR` üretir ve StdioTransport session'ı
  poison eder; sonraki mutasyon körlemesine denenmez.
- Plugin yükleme hatası özgün hata kodunu korur; JAR hash/API/bytecode ipucu ve
  bounded log bağlamı ekler. Somut NoSuchMethod/NoClassDef/class-version işareti
  yoksa tanı `unresolved` kalır.
- `inspect`: `api_version_hint`, `folia_supported_hint`, sampled
  `base_class_major_hint` eklendi. Bunlar binary API uyumluluk sertifikası değildir.
- `enswright doctor` / Workbench `doctor`: seçilen Java, sürüm, varsayılanlar ve
  plugin ipuçları. `passed` yalnız Java>=21 gereksinimini değerlendirir.
- Windows/Linux + JDK21 portability CI job'ı eklendi. Bu oturumda uzak CI veya
  Windows host çalıştırıldığı iddia edilmez.

Client komutu bir `.bat`/shell wrapper ise bu script'in JVM ayarları otomatik
olarak düzenlenmez. Sağlanan doğrudan Java/Fabric argv'si normalize edilir.

## Saha raporunun yorumu

1. `PluginLoadException`, tek başına 1.21.11 API uyumsuzluğunu kanıtlamaz. Yanlış
   bağımlılık sürümü, eksik sınıf, mock'ta eksik API veya plugin başlangıç hatası
   da olabilir. Nested cause/log ve gerçek çağrı bilgisi gerekir.
2. Mock runtime 1.21.4 API'sine sabittir. 1.21.11 üzerinde derlenmiş bir plugin'in
   aynı JVM bytecode hedefini kullanması API uyumlu olduğu anlamına gelmez.
3. `Lab.paper` verilen `server_jar` dosyasını çalıştırır; kodda yalnız 1.21.4'e
   izin veren sürüm kilidi yoktur. **Doğrulanmış gerçek oyun profili 1.21.4**'tür.
   Başka Paper sürümünü seçebilmek onun kabul edildiğini göstermez.
4. `Popen(env=None)` parent ortamını miras alır. Eski mock/method başlatmaları
   ortamı bilinçli silmiyordu. `JAVA_TOOL_OPTIONS` uygulanmadıysa hangi process ve
   shell'de ayarlandığını ayrıca incelemek gerekir.
5. Locale ayarını en-US yapmak üçüncü taraf MockBukkit enum başlangıç sorununa
   karşı tutarlı test zemini sağlar. Plugin'in kendisinin Türkçe locale altında
   doğru çalıştığını kanıtlamaz. Parsing kodunda Locale.ROOT hâlâ gerekir.

## Kullanım

```sh
python -m pip install -e '.[visual]'
enswright --java /path/to/jdk21/bin/java doctor --plugin /path/to/plugin.jar
enswright run examples/market.json --runtime-jar dist/EnsWright-MockRuntime.jar --plugin dist/EnsWright-Fixture.jar
```

Windows'ta yolları çift tırnak içine al. JVM elle başlatılacaksa aynı
`-Duser.language=en -Duser.country=US -Dfile.encoding=UTF-8` ayarları kullanılabilir;
SDK ek stdout/stderr seçeneklerini de verir.

Locale hassasiyetini özellikle sınamak için açık override:

```python
lab = Lab(java="/path/to/java", jvm_args=["-Duser.language=tr", "-Duser.country=TR"])
# veya yalnız bir method/mock çağrısında jvm_args=[...] kullan.
```

Override varsayılanlardan sonra gelir. MockBukkit'in bilinen Turkish startup
hatası böyle bir mock testinde tekrar ortaya çıkabilir; plugin'e özel locale
kontrolleri için uygun method/gerçek sunucu fixture'ı seçilmelidir. Bu ayarlar
projenin veya işletim sisteminin global ortamını değiştirmez.

## Doğrulama

`verification/v0.4.1/jvm-locale.json`: gerçek Java17 sürecinde Türkçe control ve
normalize edilmiş varsayılanlar, enum karakter kodları ve Unicode çıktıları.
`tests/test_portability.py`: gerçek UTF-8 log/bozuk byte/RPC hata kontrolleri,
mock/method/Paper/client başlatma ayarları, environment inheritance, load context
ve doctor davranışı.

Toplam 95 test bu hostta geçti; önceki üç Java21 runtime testi bu suite'e dahil
edilmedi. Windows CI konfigürasyonu eklendi, henüz koşulduğu söylenmez. Yeni
Paper/Fabric/EnsSmpCore/Canvas/Folia kabulü yapılmadı; önceki kanıtlar korunur.

Kaynaklar: [Python subprocess](https://docs.python.org/3/library/subprocess.html),
[JEP400](https://openjdk.org/jeps/400). Tüm Minecraft iş kurallarına veya hedef
plugin uyumluluğuna dair genel garanti verilmez.
