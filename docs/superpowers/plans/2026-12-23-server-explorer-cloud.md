# Sunucu Kâşifi: uygulama planı (bulut)

> **Not.** Özgün tasarım (`docs/superpowers/specs/2026-12-23-server-explorer-design.md`,
> `feat/server-explorer` dalı) yalnızca geliştiricinin bilgisayarında ve GitHub'a
> gönderilmemiş. Bu plan, devir özetindeki kararlardan yeniden kuruldu ve `main`
> (`d983666`) üzerine yazıldı. 1.0.0 düzeltmeleri bu dalda **yok**; çakışmayı azaltmak
> için kod olabildiğince yeni dosyalarda.

## Amaç

Botlar, önceden tarif edilmemiş tuhaf durumları deneyerek arasın. Bulduklarını temiz
ortamda tekrar etsin, en kısa adımlara indirsin ve kanıtıyla raporlasın.

## Kararlar

1. **Tek sözleşme, çok hedef.** Motor yalnızca `Target` tanır: `fresh`, `perform`,
   `observe`, `close`. Mock JVM, gerçek sunucu, datapack simülatörü ve test
   simülasyonu aynı sözleşmeyi uygular.
2. **Senaryoya özel kural yok.** Dedektörler genel değişmezlere bakar: süreç ayakta mı,
   tick süresi, varlık sayısı *ve ayarı geri dönüyor mu*, oyuncu zararı, eşya/para korunumu.
3. **Olay ile hata ayrımı = toparlanma.** Şüpheli durumda motor durup bekler. Kendi kendine
   sönen artış "olay", sönmeyen "kaçak" sayılır.
4. **Her eylemin beklenen etkisi var.** Menü kapatmak, çıkıp girmek ya da eşya atmak servet
   üretmemelidir; komutlar üretebilir. Aynı artış bu yüzden farklı puan alır.
5. **Hiçbir şey sessizce silinmez.** Bilinen olaylar ayrı listede, gerekçesiyle durur.
6. **Asıl sunucuya yazılmaz.** Kopya alınır, öncesi/sonrası parmak izi karşılaştırılır.
   Harici veritabanı varsa açık izin olmadan durulur (`localhost` da haricidir).

## Adımlar

| # | İş | Dosya |
|---|---|---|
| 1 | Sunucu klasörü: tanıma, kopya, DB reddi | `explorer/workspace.py` |
| 2 | İpuçları: komut, menü, dinleyici, ayar, bytecode, datapack, Skript, mod | `explorer/hints.py` |
| 3 | Eylem modeli ve tohumlu üretici | `explorer/actions.py` |
| 4 | Hedefler: mock/Paper köprüsü, bot, yalnız konsol, simülasyon | `explorer/targets.py` |
| 5 | Dedektörler, puan, bilinen olaylar | `explorer/detectors.py` |
| 6 | Yenilik güdümlü arama, tekrar, küçültme | `explorer/engine.py` |
| 7 | JSON/HTML rapor, tekrar dosyası | `explorer/report.py` |
| 8 | Datapack simülatörü | `explorer/datapack.py` |
| 9 | Sunucuyu her seferinde temiz kopyadan başlatma | `explorer/launch.py` |
| 10 | Ortak giriş, CLI, Python DSL, MCP, belge | `explorer/run.py`, `cli.py`, `api.py`, `mcp.py`, `docs/EXPLORER.md` |

## Ölçüm

Hatalı ve zararsız örnekler birlikte koşulur; hem yakalama hem yanlış alarm raporlanır.
Gerçek sunucu testleri `--accept-eula` arkasındadır ve bu ortamda **koşulmamıştır**.
