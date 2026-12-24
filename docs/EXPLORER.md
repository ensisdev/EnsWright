# Sunucu Kâşifi

Botlar sunucuda kendi başına dolaşır: komut dener, menü açar, saçma sayılar yazar, eşya kullanır, uzak
koordinatlara gider, çıkıp girer. Tuhaf bir şey olursa temiz bir ortamda tekrar eder, en kısa adımlara
indirir ve raporlar. Neyin bozuk olabileceğini önceden anlatmanız gerekmez.

> **Boş liste "hata yok" demek değildir.** Yalnızca bu süre ve adım sayısında bir şey bulunmadığını söyler.

## Hızlı başlangıç

```bash
# Tek eklenti; Minecraft sunucusu gerekmez, EULA istemez
enswright explore Eklentim.jar

# Datapack; yine sunucusuz
enswright explore paketim.zip

# Sunucunun tamamı: klasör kopyalanır, asıl klasöre yazılmaz
enswright explore ./sunucum --accept-eula --minutes 30 --output kesif1

# Mod, Skript ya da karışık içerik: uygun bir sunucu kurulur
enswright explore modum.jar --family fabric --server-version 1.21.4 --accept-eula
enswright explore script.sk --accept-eula

# Bulunan bir sorunu düzelttikten sonra aynı adımları tekrarla
enswright explore Eklentim.jar --replay kesif1/replays/gain-0123456789ab.json
```

`--accept-eula`, Minecraft EULA'sını **sizin** kabul ettiğiniz anlamına gelir. Bu seçenek olmadan gerçek
sunucu başlatılmaz. Bot gerektiren kullanımda önce `bot-runtime` içinde `npm ci` çalıştırın.

Çıkış kodu: `0` doğrulanmış sorun yok, `1` en az bir doğrulanmış sorun var, `2` araç çalışamadı.

## Hangi ortam neyi görür

| Ortam | Ne çalışır | Ne görülmez |
|---|---|---|
| `mock` | Eklentinin gerçek kodu, sahte sunucuda | Fizik, mob davranışı, redstone, dünya üretimi |
| `datapack` | Sık kullanılan komutların modeli | Bloklar, NBT, predicate, makro; raporda "Not simulated" diye yazar |
| `server` + köprü | Gerçek sunucu, gerçek protokol botları | Botlar uzak yere ışınlanır; yürüyerek gitme denenmez |
| `server`, köprüsüz | Aynısı, Fabric/Forge/Vanilla dahil | Yalnızca botların gördüğü varlıklar sayılır; TPS tahminidir; OP değişimi görünmez |

Köprü yalnızca Paper ailesi ve Spigot/CraftBukkit 1.13+ içindir. Kullanılamadığında keşif durmaz, nedeni
raporun notlarına yazılır. Vault ve köprü yoksa para için `--balance-command money` verilebilir.

## Neyi şüpheli sayar

Kurallar hiçbir eklentiyi, mobu ya da eşyayı tanımaz; genel değişmezlere bakar.

| Tür | Soru |
|---|---|
| `crash` | Sunucu kapandı ya da yanıt vermeyi kesti mi? |
| `error` | Konsolda yeni bir hata var mı? (Boştayken de görülenler sayılmaz) |
| `growth` | Varlık sayısı, kimse dokunmazken de artıyor mu? |
| `lag` | Sunucu, kimse bir şey yapmazken de yavaş mı? |
| `gain` | Hiçbir şey vermeden eşya ya da para kazanılıyor ve bu **tekrarlanabiliyor** mu? |
| `harm`, `loss` | Oyuncu sebepsiz öldü, atıldı ya da eşyasını kaybetti mi? |
| `privilege`, `balance` | Sıradan oyuncu yetki kazandı mı, para eksiye ya da sonsuza gitti mi? |

**Olay ile hatayı ayıran şey toparlanmadır.** Bin zombi doğuran bir istila sonra temizleniyorsa "gözlem"dir.
Kimse dokunmazken artmaya devam ediyorsa sorundur. Aynı biçimde tek seferlik ödül sorun sayılmaz;
menüyü kapatınca, çıkıp girince ya da eksi sayı yazınca tekrar tekrar gelen ödül sayılır.

Puan 0–100 arasıdır ve nedenleri raporda yazar: 70+ büyük olasılıkla hata, 35–69 gözden geçirin,
altı bilgi amaçlıdır. `confirmed` yalnızca temiz başlangıçta yeniden görülen bulgulara verilir.

## Bilinen olaylar

Sunucuda bilerek yapılan bir şey raporlanıyorsa:

```json
[
  {"kind": "growth", "subject": "ZOMBIE", "reason": "Hafta sonu istilası"},
  {"id": "3f2a9c1b7d04", "reason": "Başlangıç kiti bilerek sınırsız"}
]
```

```bash
enswright explore ./sunucum --accept-eula --known bilinen.json
```

Bunlar silinmez, gerekçesiyle ayrı listede durur. Çökme yalnızca tam `id` ile bilinen sayılabilir.

## Sunucu klasörü güvenliği

- Klasör kopyalanır; botlar yalnızca kopyada oynar. Asıl klasörün değişmediği denetlenir.
- Her temiz başlangıç, dokunulmamış kopyadan yeniden yapılır.
- Kopya yalnızca bu bilgisayardan erişilebilir (`127.0.0.1`), çevrimdışı kipte açılır; RCON ve proxy kapatılır.
- **Ayarlarda harici veritabanı ya da servis görülürse keşif başlamaz.** Kopya sunucu bile gerçek
  veritabanına yazabilir. `localhost` da buna dahildir. Çözüm: ayarı test veritabanına çevirin,
  `--exclude-plugin Ad` ile eklentiyi çıkarın ya da riski bilerek `--allow-external` verin.
- Bağlantısını tanınmayan bir yerde saklayan eklenti gözden kaçabilir. Webhook gibi dışarıya mesaj
  gönderen eklentileri çıkarmanız önerilir.

## Python ve MCP

```python
from enswright import EnsWright, expect

rapor = EnsWright.explore("Eklentim.jar", "kesif1", settings={"seed": 3, "max_steps": 800})
expect(rapor).to_have_no_confirmed_bugs()
```

MCP aracı: `enswright_explore_server` (`paths`, `output`, `accept_eula`, `settings` ...).

`settings` içinde sık kullanılanlar: `seed`, `max_steps`, `max_seconds`, `verify_seconds`, `episode_steps`,
`growth_threshold`, `settle_ticks`, `replay_budget`. Aynı tohum aynı aramayı verir; bunun için süreye değil
adım sayısına sınır koyun. Gerçek sunucuda zamanlama değiştiği için sonuç yine de farklı olabilir.

## Nasıl arar

1. **İpucu toplar.** JAR'lar, ayarlar, datapack ve scriptlerden komut, argüman biçimi, koordinat, eşya, sayı
   ve dinlenen olaylar çıkarılır. Koca haritayı gezmek yerine önce buralar denenir.
2. **Yenilik peşinde gider.** Yeni mesaj, menü, eşya ya da varlık ortaya çıkaran adımlar daha çok denenir.
3. **Durup bakar.** Şüpheli bir şey olunca kimse dokunmadan bekler ve toparlanıp toparlanmadığını görür.
4. **Doğrular ve kısaltır.** Temiz başlangıçta tekrarlar, gereksiz adımları eler.

## Ölçüm

`python scripts/measure_explorer.py --seeds 5`, gerçek eklenti JAR'larıyla ölçer. 23 Aralık 2026, mock ortamı,
400 adım, tohum 1–5:

| Örnek eklenti | Beklenen | Sonuç |
|---|---|---|
| BrokenAltar (uzak bir sunakta çoğalan yarasalar) | sorun | 5/5 |
| RefundTrade (takas sırasında çıkınca karşılıksız iade) | sorun | 4/5 (16 tohumda 15) |
| OpenBank (eksi tutarda havale) | sorun | 5/5 |
| LeakyMenu (menüden alınabilen simge, hata veren düğme) | sorun | 5/5 |
| HeavyScan (her tick'i tıkayan görev) | sorun | 5/5 |
| MobInvasion (kendi kendine biten istila) | sorun değil | 5/5 |
| FairMarket (dürüst market, bekleme süreli ödül) | sorun değil | 5/5 |

Kaçırılan tohum, 400 adımda hatayı hiç bulamadı: önemli sunucularda birkaç farklı `--seed` ve daha çok
`--steps` kullanın. Bu örnekleri ve kuralları aynı kişi yazdı; tanınmayan bir eklentide başarı oranı **daha düşük olacaktır**.

Bağımsız bir sınama: projenin daha eski `EnsWright-Reference-Faulty.jar` eklentisindeki **çift ücret** hatası
**bulunamadı**. Doğru fiyat hiçbir yerde yazmadığı için genel bir kural bunu bilemez. Aynı eklentinin hatasız
hâlinde de menüden alınan kılıç "gözden geçirin" (45 puan) olarak listelendi; çünkü eklenti parayı kendi içinde
tutuyor ve kâşif ödemeyi göremiyor. Fiyat, oran, süre gibi **iş kuralları** için senaryo testi yazın.

## Denenmemiş olanlar

- Gerçek Minecraft sunucusunda (Paper, Fabric, Forge, Skript) keşif **henüz çalıştırılmadı**. Sunucu yolu,
  gerçek ağ protokolünü konuşan ama Minecraft kodu içermeyen bir test sunucusuyla doğrulandı.
- Köprünün `explore.*` işlemleri mock ortamında çalıştırıldı, canlı Paper'da çalıştırılmadı.
- Bir oyuncunun yürüyerek ulaşamayacağı yerler ayırt edilmez; istemci tarafı modlar denenmez.
