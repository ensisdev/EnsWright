#!/usr/bin/env python3
"""Compile the EnsWright Reference plugin (clean + faulty variants) against Java 8."""
import argparse
import hashlib
import json
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--javac", default="javac")
args = parser.parse_args()

api_candidates = [
    root / ".enslab-downloads/legacy-api/spigot-api-1.8.8-shaded.jar",
    root / ".enslab-downloads/spigot-api.jar",
]
api = next((p for p in api_candidates if p.exists()), api_candidates[0])
api.parent.mkdir(parents=True, exist_ok=True)
if not api.exists():
    urllib.request.urlretrieve(
        "https://hub.spigotmc.org/nexus/content/repositories/snapshots/org/spigotmc/spigot-api/1.8.8-R0.1-SNAPSHOT/spigot-api-1.8.8-R0.1-20160221.082514-43-shaded.jar",
        api,
    )
assert hashlib.sha256(api.read_bytes()).hexdigest() == "2e192832b9ddb70d89b376559282969371d9b062110d5b93aa698ae9784f8608"

dist = root / "dist"
dist.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    subprocess.run(
        [args.javac, "--release", "8", "-encoding", "UTF-8", "-cp", str(api), "-d", tmp,
         *map(str, (root / "reference-plugin/src/main/java").rglob("*.java"))],
        check=True,
    )
    for fault in (False, True):
        dest = dist / ("EnsWright-Reference" + ("-Faulty" if fault else "") + ".jar")
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            for p in Path(tmp).rglob("*.class"):
                z.write(p, p.relative_to(tmp))
            z.writestr(
                "plugin.yml",
                "name: EnsWrightReference\nversion: 1.0.0\napi-version: 1.13\n"
                "main: dev.ensisdev.enswright.reference.ReferencePlugin\n"
                "commands:\n  rtref:\n    description: Reference laboratory\n"
                "permissions:\n  enswright.admin:\n    default: false\n",
            )
            z.writestr(
                "config.yml",
                "double-charge: " + str(fault).lower() + "\nslow-work: false\nretain-player: false\n",
            )

(dist / "SHA256.json").write_text(
    json.dumps({p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(dist.glob("*.jar"))}, indent=2) + "\n",
    encoding="utf-8",
)
