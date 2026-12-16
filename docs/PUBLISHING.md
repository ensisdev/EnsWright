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

## Sürüm Senkronu

- `pyproject.toml` version, `bot-runtime/package.json` version ve git tag'i **aynı** tutun.
- Her yayında `CHANGELOG.md`'ye not düşün.
