# Ajan çalışma sözleşmesi

1. JAR'ı önce `enswright_inspect` ile incele. Statik keşif, çalışma kapsamı değildir.
2. Gereken ortamı seç: saf metot → method; Bukkit mantığı → mock; gerçek
   scheduler/NMS/dünya → paper; görünüş/ağ/tıklama → client.
3. Başlattığın oturumun `capabilities` yanıtını oku. Desteklenmeyen çağrıları
   başarılı sayma. Gerçek sunucu ve istemci gerektiğinde yeni ortamı açıkça kur.
4. `scenario.begin` ile senaryo adını bildir. Kaynak sürümü, JAR SHA256'ları,
   girdiler ve beklenen davranışı kaydet.
5. Menü ve mesaj akışlarını eklentiyi çalıştırarak gözle. Kaynak koda bakıp
   uydurulmuş JSON üretme. Semantik önizlemeyi gerçek ekran görüntüsü diye sunma.
6. Object bridge metotlarında tam Java imzasını kullan. Özel API'ler için önce
   `object.methods` sorgula. Yapılandırılmamış bir world/player nesnesini rastgele
   metoda verip sonucu geçerli oyun senaryosu sayma.
7. Bekleme için gerçek ortamda `wait_for`, mock ortamda kontrollü tick ilerletme
   kullan. Mutasyon çağrılarını timeout sonrasında körlemesine tekrarlama:
   timeout, işlemin uygulanmadığını kanıtlamaz.
8. Optimizasyon öncesinde davranış kurallarını sabitle. Eski ve yeni kodun
   sonuçlarını aynı girdilerle karşılaştır. Aynı hatayı paylaşan iki sürümün
   aynı çıktıyı vermesi tek başına doğruluk kanıtı değildir.
9. Ölçümde JIT ısınması, JVM fork'ları ve aynı donanım koşullarını koru.
   Instrumentation ve transport sürelerini saf metot süresiyle karıştırma.
10. Raporu topla, eksik kapsamı belirt ve sahip olduğun oturumları kapat.

EnsWright bir LLM çalıştırmaz veya kodu kendi başına düzenlemez. MCP/SDK'yi
kullanan ajan deneyi yönetir; çalışma motoru gerçek veriyi üretir.

## 0.3 deney araçları

- `enswright_model`: probe kapsamını ve doğru deltaları önce tanımla; altyapı
  hatasını ekonomik çoğaltma sayma. Replay'i temiz fixture'da çalıştır.
- `enswright_matrix`: plugin requires kapanışını belirt; her kombinasyona yeni JVM.
- `enswright_bisect`: monoton first-parent regresyon ve açık good/bad oracle'ı.
- `enswright_gate`: kararsız sonucu başarılı CI kabulü yapma.
- `enswright_soak`: ısıtma örneklerini çıkar; heap eğimini leak kanıtı sayma.
- `enswright_visual_matrix`: baseline'sız ekran görüntüsüne puan verme.
- `enswright_profiles`: catalog'daki unverified/unsupported durumunu koru.

SDK/CLI/MCP 0.3.0, değiştirilmemiş runtime JAR'ları 0.2.0'dır.

## Workbench 0.4

Önce `enswright_workbench(action="catalog")` çağır. İşlemler workflow içinde
`save`/`$variable.path` referanslarıyla birleştirilebilir. Yeni analizleri
`observed`/`inferred`/`asserted` kanıt ayrımıyla raporla. Gerçek oyun kabulü
olmadan adapter fixture testini oyun doğrulaması sayma. Her başlığın
sınırları [WORKBENCH-0.4.md](WORKBENCH-0.4.md) içindedir.
