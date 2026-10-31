#!/usr/bin/env python3
"""Portable release assembly; uses the checked-in Gradle wrapper and caller's JDK."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--with-client", action="store_true")
args = parser.parse_args()
wrapper = ROOT / ("gradlew.bat" if os.name == "nt" else "gradlew")
command = [str(wrapper), ":mock-runtime:jar", ":paper-bridge:jar", ":fixture-plugin:jar", ":jvm-agent:jar", ":benchmark:jar", ":method-runtime:jar", ":bridge-core:test"]
if args.with_client: command += ["-PwithClient=true", ":client-bridge:remapJar"]
subprocess.run(command, cwd=ROOT, check=True)
dist = ROOT / "dist"
dist.mkdir(exist_ok=True)
for module, filename in {"mock-runtime": "EnsLab-MockRuntime.jar", "paper-bridge": "EnsLab-PaperBridge.jar",
    "fixture-plugin": "EnsLab-Fixture.jar", "jvm-agent": "EnsLab-Agent.jar", "benchmark": "EnsLab-Benchmark.jar",
    "method-runtime": "EnsLab-MethodRuntime.jar", **({"client-bridge": "EnsLab-ClientBridge-1.21.4.jar"} if args.with_client else {})}.items():
    shutil.copy2(ROOT / module / "build/libs" / filename, dist / filename)
subprocess.run([sys.executable,str(ROOT/"scripts/build_legacy.py")],cwd=ROOT,check=True)
subprocess.run([sys.executable,str(ROOT/"scripts/build_deep_fixture.py")],cwd=ROOT,check=True)
manifest = {}
for file in sorted(dist.glob("*.jar")):
    with file.open("rb") as stream: manifest[file.name] = hashlib.file_digest(stream, "sha256").hexdigest()
(dist / "SHA256.json").write_text(json.dumps(manifest, indent=2) + "\n")
print("Artifacts:", dist)
