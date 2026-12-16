# Güvenlik Politikası

## Desteklenen Sürümler

| Sürüm | Destek |
|---|---|
| 1.0.x | ✅ Aktif |
| < 1.0.0 | ❌ Destek yok (yükseltin) |

## Açık Bildirme

Güvenlik açığı şüpheniz varsa **herkese açık issue açmayın**. Bunun yerine:

- GitHub üzerinden [güvenlik tavsiyesi](https://github.com/ensisdev/EnsWright/security/advisories/new)
  ile gizli bildirim gönderin, **veya**
- Depo sahibine özel mesaj yoluyla iletin.

Bildirimde şunları ekleyin: etkilenen sürüm/komut, tekrar üretme adımları,
beklenen/gözlenen davranış ve varsa kanıt (audit/trace çıktısı).

## Süreç

1. Bildirimin alındısı 72 saat içinde onaylanır.
2. Sorun doğrulanırsa düzeltme sürümü yayımlanır; kamuya açıklama,
   düzeltme yayınlandıktan sonra yapılır.
3. Katkıcının adı, aksi istenmedikçe, düzeltme notlarında belirtilir.

## Kapsam Notları

- EnsWright, test ettiği plugin/modların güvenliğini garanti etmez;
  `enswright audit` bir ön taramadır, mutlak güvence değildir.
- Gerçek oyun kabulü Minecraft EULA kabulü gerektirir; sunucu JAR'ları
  ve oyun varlıkları bu depoda dağıtılmaz, upstream'den çekilir.
- Kimlik bilgileri (token, parola, özel anahtar) içeren dosyaları
  depoya asla eklemeyin; `.gitignore` bu çıktıları dışlar.
