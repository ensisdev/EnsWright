"""EnsWright Demo: real Minecraft client testi (server + Fabric client).

Calisma notlari:
- Bu ornek GERCEK bir Paper sunucusu ve GERCEK bir Fabric client baslatir;
  ilk calismada Minecraft surumu/EULA indirmeleri nedeniyle dakikalar surebilir
  ve grafik ortami (X11/Wayland veya xvfb) gerekir.
- `accept_eula=True` yalnizca Mojang EULA'sini kabul ettiginizi onaylarsaniz
  gecer; kendi ortaminizin sartlarini kontrol edin.
- Baseline PNG yoksa ekran gorseli karsilastirmasi atlanir (asagidaki guard).
"""
from pathlib import Path

from enswright import EnsWright, expect

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "dist" / "EnsWright-Reference.jar"
BASELINE = ROOT / ".enswright" / "baseline.png"
SHOT = ROOT / ".enswright" / "real-client.png"

with EnsWright.client(
    [PLUGIN] if PLUGIN.is_file() else [],
    accept_eula=True,  # Yalnizca EULA'yi kabul ediyorsaniz True yapin.
    root=ROOT / ".enswright",
) as client:
    # 1. Sunucu konsolu komutu ve oyuncu komutu
    client.command("say EnsWright real-client demo")
    client.player_command("gamemode survival")

    # 2. Isinlanma + bakis + bekleme
    client.teleport(0, 100, 0, yaw=90, pitch=0)
    client.look(yaw=90, pitch=0)
    client.wait_for_frames(10)
    client.wait_for("client.state", lambda s: bool(s.get("connected")), timeout=30)

    # 3. Durum sorgulari
    state = client.state()
    print("client.state:", state)
    messages = client.messages()
    print("player.messages:", messages)
    inv = client.inventory()
    expect(inv).to_be_truthy()

    # 4. Ekran goruntusu ve (baseline varsa) gorsel karsilastirma
    info = client.screenshot(SHOT)
    print("screenshot:", info)
    if BASELINE.is_file():
        expect(SHOT).to_have_screenshot(BASELINE, threshold=16, max_changed_ratio=0.02)
        print("screenshot baseline ile eslesti")
    else:
        print(f"Baseline yok ({BASELINE}); gorsel karsilastirma atlandi. Ilk kosuda bu PNG'yi baseline olarak saklayin.")

print("EnsWright real-client demo tamamlandi.")
