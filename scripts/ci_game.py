"""Opt-in CI game test; caller must provide a display and accept the EULA."""
import os
from pathlib import Path
import subprocess
import sys
from enswright import Lab
from enswright.provision import paper, fabric_client, fetch

if os.environ.get("ENSWRIGHT_ACCEPT_EULA") != "true":
    raise SystemExit("Set ENSWRIGHT_ACCEPT_EULA=true only if you accept the Minecraft EULA")
root = Path(__file__).resolve().parents[1]
cache = root / ".enslab-downloads"
server = paper(cache)
client = fabric_client(cache, java=Lab().java, assets="visual")
api = fetch("https://maven.fabricmc.net/net/fabricmc/fabric-api/fabric-api/0.119.3+1.21.4/fabric-api-0.119.3+1.21.4.jar", cache / "fabric-api.jar")
subprocess.run([sys.executable, str(root / "scripts/validate_game.py"), "--paper", server["server_jar"],
    "--runs", str(root / ".enslab-game-runs"), "--output", str(root / "verification/game"),
    "--bot-driver", str(root / "bot-runtime/index.mjs"), "--client-launch", str(cache / "client-launch.json"),
    "--fabric-api", str(api), "--accept-eula"], check=True)
