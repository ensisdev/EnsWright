# ZIP onarım notu

Önceki indirilebilir ZIP eksik kalmıştı: dosya arşivin ortasında kesildiği için
merkezi dosya dizini ve sonlandırma kaydı yoktu. Bu paket yerel ZIP kayıtlarından
CRC-32 doğrulamasıyla kurtarılan içerikten yeniden oluşturuldu.

- Kaynak kodu, belgeler, örnekler, Python wheel ve 11 EnsWright JAR'ı korunmuştur.
- JAR'ların tamamı dist/SHA256.json ile karşılaştırılmış ve iç ZIP CRC'leri test edilmiştir.
- Python kaynakları paketli 0.9.0 wheel ile bayt düzeyinde karşılaştırılmıştır.
- Arşivin son bölümündeki bazı geçmiş verification kayıtları kurtarılamamıştır.
- İndirme boyutunu azaltmak için kurtarılmış verification dosyalarının 1 MiB'den
  büyük olanları da bu pakete alınmamıştır. Yazılım kaynakları/JAR'ları çıkarılmamıştır.
- Bu onarımda oyun kabul testleri yeniden koşulmamıştır. Önceki test iddiaları
  geçmiş sürüme aittir; bu onarımın kontrolleri arşiv ve içerik bütünlüğüdür.
- EnsWright framework ve sonraki referans plugin çalışması bu sürüme dahil değildir.

ZIP standart DEFLATE ile, şifreleme ve ZIP64 kullanılmadan yeniden yazılmıştır.
Dosyayı kısa bir yola (ör. C:\EnsWright) çıkartabilirsiniz.
