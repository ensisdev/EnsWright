# Katkı Rehberi

EnsWright'a katkı hoş geldiniz. Bu dosya geliştirme ortamını kurmayı ve
değişikliklerin kabul kriterlerini özetler.

## Geliştirme Kurulumu

```sh
git clone https://github.com/ensisdev/EnsWright.git
cd EnsWright

python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS/Linux

python -m pip install -e ".[test,content,visual]"
python scripts/build.py       # JVM köprü/ajan JAR'larını derler (dist/)
```

Gerekli araçlar: Python 3.11+, Java 21, Node.js 22+ (bot runtime için).
`enswright doctor` ortamın hazır olup olmadığını kontrol eder.

## Testleri Çalıştırma

```sh
python -m pytest tests -q
```

- Yeni davranışlar için ilgili `tests/test_*.py` dosyasına test ekleyin.
- Gerçek sunucu testleri (`smoke`, `matrix`) EULA kabulü ve indirme gerektirir;
  CI'da yalnızca `workflow_dispatch` ile, açık onay bayraklarıyla koşulur.

## Değişiklik Kuralları

1. **Küçük, odaklı PR'lar:** Her PR tek bir konuyu ele alsın.
2. **Kod stili:** Mevcut dosyanın stilini koruyun; yeni bağımlılık eklemeden önce
   [docs/THIRD_PARTY.md](docs/THIRD_PARTY.md) lisans notunu güncelleyin.
3. **Commit mesajları:** Kısa, emir kipinde, özetleyici (örn. `Fix Folia agent hook ordering`).
4. **Dokümantasyon:** Kullanıcıya görünen değişikliklerde `README.md` ve/veya
   `docs/ENSWRIGHT-GUIDE.md` güncelleyin, `CHANGELOG.md`'ye not düşün.
5. **Gitignore'a uyun:** Çalışma çıktılarını (`.enswright/`, `dist/`, `node_modules/`,
   sunucu JAR'ları, `world/`) asla commitlemeyin.

## Sorun Bildirme

- Hata raporlarında komut, sürüm bilgisi (`enswright guide` çıktısı) ve varsa
  trace/audit çıktısını ekleyin.
- Güvenlik açığı şüpheniz varsa herkese açık issue açmayın;
  [SECURITY.md](SECURITY.md) içindeki süreci izleyin.

## Lisans

Katkılarınız MIT lisansı altında yayımlanır ([LICENSE](LICENSE)).
