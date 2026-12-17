# EnsWright Yol Haritası: Gerçek İstemci, Ekran Görüntüsü ve Canlı Görüntü

> Amaç: "Playwright for Minecraft" iddiasını, mock sunucu testlerinden öteye taşıyıp
> **gerçek Minecraft istemcisinden görüntü alabilen, bunu tek komutla ve Python DSL'inden
> yapabilen, Studio panelinde canlı gösterebilen** bir araca dönüştürmek.

Bu doküman mevcut kod tabanının gerçek durumunu, eksikleri ve faz faz uygulanacak işleri
kabul kriterleriyle birlikte verir. Fazlar birbirine bağımlı olduğu için sırayla ilerlenir;
her faz sonunda testler (`python -m pytest tests -q`) ve ilgili kabul scriptleri yeşil olmalıdır.

---

## 0. Mevcut Durum (envarter)

| Parça | Durum | Konum |
|---|---|---|
| Python CLI (`enswright`) | ✅ 31 alt komut: `run, smoke, matrix, preview3d, audit, server, bot, ui, mcp, lint, profile, ...` | `python/enswright/cli.py` |
| Python DSL | ⚠️ Sadece mock + server (dict) bağlamı var; gerçek istemci bağlamı yok | `python/enswright/api.py` |
| Gerçek Paper sunucu | ✅ `EnsWright.server(...)`, bridge JAR, fast boot | `api.py`, `runtimes.py`, `paper-bridge/` |
| Protokol botları | ✅ Mineflayer runtime, envanter/mesaj/komut (görüntüsüz) | `bot-runtime/index.mjs` |
| **Gerçek istemci köprüsü** | ✅ Fabric mod; HTTP RPC: connect, state, screen, mouse/key/text, inventory, **screenshot (framebuffer→PNG)** | `client-bridge/.../EnsClient.java:216` |
| İstemci kurulumu | ⚠️ `fabric_client()` indirir ve launch JSON yazar ama köprü JAR'ını oyun dizinine **koymaz** | `python/enswright/provision.py:84` |
| İstemci başlatma | ⚠️ `Lab.launch_client()` var; zinciri (kurulum→mod kopyalama→başlat→bağlan→çek) tek yerden yapan komut yok | `python/enswright/lab.py:181` |
| Kanıt | ✅ `scripts/validate_game.py` zinciri uçtan uca koşmuş; `verification/game/market.png` mevcut | `scripts/validate_game.py:49` |
| Görsel karşılaştırma | ⚠️ `visual_matrix.py` baseline/diff hesaplıyor ama CLI/DLS'e bağlı değil | `python/enswright/visual_matrix.py` |
| Studio paneli | ⚠️ Kendi statik 3D/GUI önizlemeleri var; gerçek istemciden canlı kare **yok** | `studio-web/`, `python/enswright/studio.py` |
| Sürüm kapsama | 🔒 İstemci köprüsü sadece **1.21.4** (Yarn/Fabric API/loader sabitleri) | `scripts/build_client_portable.py` |
| pip paketi | ⚠️ Wheel'de JVM JAR'ları yok; mock/gerçek koşular kaynaktan derleme ister | `pyproject.toml`, `scripts/build.py` |

**Sonuç:** Zor kısım (headless/Xvfb altında gerçek istemciden framebuffer PNG almak) kanıtlanmış
durumda. Eksik olan ürünleştirme: tek komutluk akış, DSL yüzeyi, Studio akışı, çok sürüm, paketleme.

---

## Faz 1 — `enswright shot` komutu (tek komutla gerçek ekran görüntüsü)

Hedef: kullanıcının tek komutla gerçek sunucu + gerçek Fabric istemcisinden PNG alması.

### Tasarım

```sh
enswright shot dist/MyPlugin.jar \
  --family paper --version 1.21.4 \
  --command "tp 0 100 0" --command "time set day" \
  --out .enswright/shot.png \
  --accept-eula --fast
```

Akış:

1. `runtimes.prepare()` ile sunucuyu kur (mevcut `smoke` yolu), Paper bridge + plugin'leri yükle.
2. `provision.fabric_client()` ile istemciyi kur; `EnsWright-ClientBridge-1.21.4.jar` ve
   Fabric API'yi `client-game/mods/` altına kopyala (bugün `validate_game.py:51` elle yapıyor).
3. `Lab.launch_client(argv, cwd)` ile istemciyi başlat (token/port otomatik, `lab.py:181`).
4. `client.wait_for("client.state", overlay=="" and screen!="")` → `client.connect` → oyuna girildiğini bekle.
5. Verilen komutları sırayla koş (`player.command` / konsol), `renderedFrames`in arttığını bekle
   (kare gerçekten çizildi kanıtı — `validate_game.py:62` deseni).
6. `client.screenshot` → PNG'yi `--out` yoluna kopyala; yanına aynı isimli `.json` rapor
   (sunucu, sürüm, komutlar, kare sayısı, zaman) yaz.
7. İstemciyi ve sunucuyu temiz kapat; logları `.enswright/shot-<ts>/` altına bırak.

### İşler

- [ ] `provision.fabric_client()` içine `install_bridge=True` parametresi: köprü JAR + Fabric API kopyalama, hash doğrulama.
- [ ] `python/enswright/shot.py`: yukarıdaki akışın gövdesi (sunucu+istemci yaşam döngüsü, zaman aşımları, hata raporu).
- [ ] `cli.py`'ye `shot` alt komutu (`--family --version --command ... --out --width --height --username --keep-open`).
- [ ] `scripts/build.py --with-client` yolunu `shot` önkoşulu olarak dokümante et; JAR yoksa anlamlı hata mesajı.
- [ ] Headless davranış: ekran yoksa (Linux) Xvfb otomatik başlatma ipucu/hata mesajı; Windows'ta normal pencere.

### Kabul kriterleri

- [ ] Temiz makinede `enswright shot <plugin> --out shot.png --accept-eula` tek komutla ≥1 gerçek PNG üretir.
- [ ] PNG, `client.state.renderedFrames` artışıyla birlikte raporlanır (boş/siyah kare yakalanırsa fail).
- [ ] Hata durumunda adım adım hangi aşamada takıldığını gösteren rapor JSON'u yazılır.

---

## Faz 2 — Python DSL: `EnsWright.client(...)`

Hedef: Playwright tarzı, tek dosyada gerçek istemci testi.

```python
from enswright import EnsWright, expect

with EnsWright.client("dist/MyPlugin.jar", accept_eula=True) as mc:
    mc.command("gamemode creative")
    mc.teleport(0, 100, 0, yaw=90)
    mc.wait_for_frames(3)
    mc.screenshot(".enswright/shot.png")
    expect(mc.inventory()).to_have_title("Shop")
    mc.click(13)
    expect(mc.messages()).to_contain("Purchase accepted")
```

### İşler

- [ ] `api.py`: `RealClientContext` — `command()`, `chat()`, `teleport()`, `look()`, `move()`, `inventory()`, `click()`, `close_inventory()`, `messages()`, `screen()`, `screenshot(path)`, `wait_for_frames(n)`, `wait_for(method, predicate)`.
- [ ] `EnsWright.client(plugins, ...)` context manager: Faz 1'in yaşam döngüsünü paylaşır (kod tekrarı yok — `shot.py` gövdesi buraya taşınır).
- [ ] `expect(...).to_have_screenshot(baseline_path, threshold=...)` görsel assertion'ı (Faz 4'ün çekirdeği).
- [ ] `examples/demo_real_client.py` örneği + `tests/test_real_client.py` birim testleri (mock transport ile).

### Kabul kriterleri

- [ ] Örnek script, Xvfb altında gerçek istemciyle koşup PNG + assertion'ları geçirir.
- [ ] DSL hataları (istemci açılmadı, oyuna girilemedi, kare çizilmedi) ayrı ayrı anlaşılır mesajlarla raise eder.

---

## Faz 3 — Studio canlı görüntü akışı

Hedef: `enswright ui` panelinde gerçek istemcinin canlı görüntüsü ve geçmiş kareler.

### Tasarım

- Köprü tarafı: `client.screenshot`'a ek olarak, istenen FPS'de (örn. 5-10 fps) küçük PNG/JPEG karelerini
  HTTP ile sun;
  veya Python tarafında periyodik `client.screenshot` polling'i (ilk sürümde daha basit) → base64/SSE ile panele.
- Panel: "Live View" sekmesi; kare zaman çizelgesi (trace adımlarıyla senkron), tıklayınca tam ekran.

### İşler

- [ ] Köprüde `client.stream` ayarı (fps, çözünürlük ölçeği) veya Python polling katmanı (`studio.py`).
- [ ] `studio-web`: Live View bileşeni (img dizisi + SSE), kare geçmişi, "screenshot al" butonu.
- [ ] Karelerin test adımlarıyla eşlenmesi: her DSL komutu sonrası otomatik kare yakalama (opsiyonel bayrak).

### Kabul kriterleri

- [ ] Panelde istemci görüntüsü ≤ ~500ms gecikmeyle akar; kare geçmişinden eski kareler tıklanabilir.
- [ ] Akış kapalıyken panel performansı etkilenmez (polling durur).

---

## Faz 4 — Görsel doğrulama ve video

Hedef: ekran görüntüsünden fazlası — regresyon testi ve kanıt videosu.

### İşler

- [ ] `visual.py` karşılaştırmasını `enswright shot --baseline base.png --threshold 0.02` bayrağına ve `expect().to_have_screenshot()`'a bağla; diff PNG + yüzde raporu üret (`visual_matrix.py` mantığını paylaş).
- [ ] Çoklu açı: aynı sahne için birden çok kamera konumu (`--camera x,y,z,yaw,pitch` tekrarlanabilir).
- [ ] Video: kare dizisinden GIF/MP4 çıktısı (`enswright shot --video out.mp4 --fps 10 --duration 5`); ffmpeg yoksa GIF'e düş.
- [ ] Matris: aynı plugin'in N sürümde görsel kabulü (`matrix` ile birleştir).

### Kabul kriterleri

- [ ] Baseline ile yüklenen sahnede 1 piksellik değişiklik diff'te görünür; eşik altı gürültü fail vermez.
- [ ] Video çıktısı hem Studio'da hem dosya olarak izlenebilir.

---

## Faz 5 — Çok sürümlü istemci köprüsü

Hedef: 1.21.4 sabitliğini kaldırmak.

### İşler

- [ ] `scripts/build_client_portable.py` ve `provision.fabric_client()`'daki sabitleri (MC sürümü, Yarn, loader, Fabric API) parametreleştir.
- [ ] Sürüm tablosu: her MC sürümü için uyumlu Yarn/loader/Fabric API kombinasyonları (hash'leriyle).
- [ ] 1.21.4 dışı en az 2 sürümde (örn. 1.20.4 ve 1.21.8) kabul koşusu; köprü API uyumsuzluklarını (mapping farkları) düzelt.
- [ ] CI: Xvfb altında gecelik `validate_game` benzeri istemci kabulü (workflow_dispatch + zamanlanmış).

### Kabul kriterleri

- [ ] `--version 1.20.4` ile `enswright shot` PNG üretir; sürüm tablosundaki her hücre ya ✅ ya da açık "desteklenmiyor" hatası verir.

---

## Faz 6 — Paketleme ve dağıtım

Hedef: Kaynaktan derlemeden çalışan kurulum.

### İşler

- [ ] pip wheel'ine JAR'ların dahil edilmesi seçenekleri: (a) hepsini göm (~60-70 MB, MockRuntime şişkin), (b) ilk kullanımda indirme/önbellek + hash doğrulama (önerilen), (c) `[game]` extra'sı ile ayrı büyük wheel.
- [ ] `enswright doctor` çıktısına istemci köprüsü/asset durumu ekle.
- [ ] npm `enswright-bot-runtime` yayını (2FA bypass token) ve PyPI Windows/macOS/Linux smoke kabulü.
- [ ] `docs/PUBLISHING.md` bu akışlarla güncelle.

### Kabul kriterleri

- [ ] `pip install enswright` sonrası `enswright shot` (assets indirme adımıyla) kaynaksız çalışır.

---

## Sıralama ve bağımlılıklar

```
Faz 1 (shot komutu) ──► Faz 2 (DSL) ──► Faz 4 (görsel doğrulama/video)
        │                    │
        └────────► Faz 3 (Studio canlı görüntü)
Faz 5 (çok sürüm) Faz 1-4'ten bağımsız paralel ilerleyebilir
Faz 6 (paketleme) Faz 1 sonrası her an; nihai doğrulama Faz 5 sonrası
```

Tahmini efor (tek geliştirici): Faz 1 ≈ 1-2 gün, Faz 2 ≈ 1 gün, Faz 3 ≈ 1-2 gün,
Faz 4 ≈ 1 gün, Faz 5 ≈ 2-4 gün (sürüm başına köprü sürprizlerine bağlı), Faz 6 ≈ 1 gün.

## Açık sorular

- İstemci sürümü varsayılanı 1.21.4 kalacak mı, yoksa en güncel Fabric sürümü mü?
- Görüntü akışı protokol botlarıyla da (görüntüsüz) senkron mu, sadece gerçek istemcide mi?
- Video için ffmpeg'e bağımlılık kabul mü, yoksa salt GIF yeterli mi?
