# Paket Yayınlama Rehberi

EnsWright iki kanaldan yayınlanır: **PyPI** (`enswright`) ve **npm** (`enswright-bot-runtime`).
İsimlerin ikisi de 2026-12-16 itibarıyla boşta doğrulandı.

## PyPI — `pip install enswright`

Paket: kökteki `pyproject.toml` (Python paketi `python/enswright/`).
`enswright` CLI'sı, `guide`/`lint`/`audit`/`preview3d` vb. jarsız komutlar wheel ile çalışır;
mock/gerçek sunucu koşuları JVM JAR'ları ister (`python scripts/build.py`).

### 1. Bir kez: PyPI hesabı + Trusted Publishing

1. https://pypi.org/account/register — hesap açın (2FA önerilir).
2. Giriş yapın → **Account settings → Pending publishers → Add a pending publisher**:
   - PyPI Project Name: `enswright`
   - Owner: `ensisdev`
   - Repository name: `EnsWright`
   - Workflow filename: `publish-pypi.yml`
   - Environment name: `pypi`
3. GitHub repo → Settings → Environments → `pypi` ortamını oluşturun (gerekirse).

### 2. Yayınlama

```sh
# sürümü pyproject.toml'de yükseltin, CHANGELOG'a not düşün
git tag v1.0.1
git push origin v1.0.1
```

`publish-pypi.yml` build alıp Trusted Publishing ile yayınlar. İsterseniz elle de:

```sh
python -m pip install build twine
python -m build
python -m twine check dist/*
python -m twine upload dist/*   # PYPI_API_TOKEN gerekir
```

Yerel doğrulama (2026-12-16): wheel+sdist derlendi, `twine check` PASSED,
temiz venv'de `pip install` edilmiş wheel ile `enswright guide`/`--help` çalışıyor.

## npm — `npm install enswright-bot-runtime`

Paket: `bot-runtime/` (Mineflayer tabanlı protokol botu adapter'ı).
Ana EnsWright CLI'ı bunu stdio üzerinden sürer; bağımsız paket olarak da kullanılabilir.

### 1. Bir kez: npm hesabı

1. https://www.npmjs.com/signup — hesap açın.
2. npmjs.com → **Access Tokens → Generate New Token → Automation** → token'ı kopyalayın.
3. GitHub repo → Settings → Secrets and variables → Actions → `NODE_AUTH_TOKEN` secret'ı ekleyin.

### 2. Yayınlama

```sh
cd bot-runtime
npm version 1.0.1   # package.json + lock güncellenir
git push            # ayrıca v1.0.1 tag'i push'larsanız workflow da yayınlar
npm publish --access public --provenance
```

veya sadece tag:

```sh
git tag v1.0.1 && git push origin v1.0.1
```

## Faz 6 — Uzak İstemci Varlıkları (assets_remote)

`enswright doctor` çıktısındaki `assets` / `client_bridge` bölümleri ve
`python/enswright/assets_remote.py`, kurulu (wheel) kopyada iki JAR'ı ilk
gerektiğinde indirir:

- **Bridge JAR**: GitHub Release varlığı
  `https://github.com/ensisdev/EnsWright/releases/download/v<release>/EnsWright-ClientBridge-<mc>.jar`
  (`ASSET_MANIFEST`'teki `release` = EnsWright sürümü, örn. `1.0.0`).
- **Fabric API JAR**: Fabric Maven
  (`provision.FABRIC_API_MAVEN`), sürümü `provision.FABRIC_API_RELEASES`'tan pinli.

**Neden wheel'e gömme değil:** bridge bytecode'u Minecraft sürümüne bağlıdır,
Fabric API üçüncü taraf bir bağımlılıktır; gömme wheel boyutunu şişirir ve
lisans/yeniden dağıtım yüzeyini büyütür. Mevcut ilke zaten "oyun binary'leri
kullanıcı cache'inde kalır" (`provision.py` başlığı). İndirilenler
`<cache>/assets-remote/<mc>/` altına, yanındaki `<jar>.sha256` marker'ıyla
konur; doğrulama `provision.fetch` + `.sha256` özeti (Fabric Maven her zaman
sağlar; bridge için release'e `.sha256` yan dosyası da yüklenir) ile yapılır.
`download=False` / ağsız sorgularda `asset_status()` durum sözlüğünü döner
(`missing`/`invalid`/`ready`), istisna fırlatmaz.

### Release varlığı yükleme

```sh
# 1) Bridge'i JDK 21 ile derleyin (shot dahil istemci atışları için önkoşul budur:
#    JDK 21 + `dist/EnsWright-ClientBridge-1.21.4.jar` build edilmiş olmalı)
python scripts/build.py --with-client        # veya scripts/build_client_portable.py --java-home <JDK21>

# 2) Özet yan dosyasını üretin ve release'e yükleyin
python -c "import hashlib,pathlib; p=pathlib.Path('dist/EnsWright-ClientBridge-1.21.4.jar'); pathlib.Path(str(p)+'.sha256').write_text(hashlib.sha256(p.read_bytes()).hexdigest()+'\n')"
gh release upload v1.0.0 dist/EnsWright-ClientBridge-1.21.4.jar dist/EnsWright-ClientBridge-1.21.4.jar.sha256 --clobber
```

Yeni sürümde `ASSET_MANIFEST["<mc>"]["bridge"]["release"]` alanını yeni
EnsWright sürümüyle güncelleyin; URL doğrudan bu manifestten üretilir.

> npm notu: `npm publish` için hesapta 2FA etkin olmalıdır (web girişi);
> provenance kullanan otomasyon token'larında 2FA istisnası ayrıca doğrulanır.

## Sürüm Senkronu

- `pyproject.toml` version, `bot-runtime/package.json` version ve git tag'i **aynı** tutun.
- Her yayında `CHANGELOG.md`'ye not düşün.
