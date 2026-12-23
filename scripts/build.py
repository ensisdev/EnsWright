#!/usr/bin/env python3
"""Portable release assembly; uses the checked-in Gradle wrapper and caller's or cached JDK 21."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def find_jdk21():
    java_home = os.environ.get("JAVA_HOME")
    if java_home and (Path(java_home) / "bin").exists():
        rel = Path(java_home) / "release"
        if rel.exists() and 'JAVA_VERSION="21.' in rel.read_text(encoding="utf-8", errors="ignore"):
            return Path(java_home)
    for base in (ROOT / ".enswright-cache" / "jdks", ROOT / ".enslab-downloads" / "jdks"):
        if base.exists():
            matches = sorted(base.glob("jdk-21*"), reverse=True)
            if matches:
                return matches[0]
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-client", action="store_true")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()

    env = dict(os.environ)
    jdk21 = find_jdk21()
    if jdk21:
        env["JAVA_HOME"] = str(jdk21)
        env["PATH"] = str(jdk21 / "bin") + os.pathsep + env.get("PATH", "")
    javac = str(jdk21 / "bin" / ("javac.exe" if os.name == "nt" else "javac")) if jdk21 else "javac"

    wrapper = ROOT / ("gradlew.bat" if os.name == "nt" else "gradlew")
    command = [
        str(wrapper),
        "--no-daemon",
        *(["-Dorg.gradle.java.home=" + str(jdk21)] if jdk21 else []),
        *(["--offline"] if args.offline else []),
        ":mock-runtime:jar",
        ":paper-bridge:jar",
        ":fixture-plugin:jar",
        ":jvm-agent:jar",
        ":benchmark:jar",
        ":method-runtime:jar",
        ":explorer-fixtures:fixtureJars",
        ":bridge-core:test",
    ]
    if args.with_client:
        command += ["-PwithClient=true", ":client-bridge:remapJar"]
    subprocess.run(command, cwd=ROOT, env=env, check=True)

    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    for legacy_jar in (*dist.glob("EnsLab-*.jar"), *dist.glob("RedstoneReference*.jar")):
        legacy_jar.unlink(missing_ok=True)

    outputs = {
        "mock-runtime": "EnsWright-MockRuntime.jar",
        "paper-bridge": "EnsWright-PaperBridge.jar",
        "fixture-plugin": "EnsWright-Fixture.jar",
        "jvm-agent": "EnsWright-Agent.jar",
        "benchmark": "EnsWright-Benchmark.jar",
        "method-runtime": "EnsWright-MethodRuntime.jar",
        **({"client-bridge": "EnsWright-ClientBridge-1.21.4.jar"} if args.with_client else {}),
    }
    for module, filename in outputs.items():
        shutil.copy2(ROOT / module / "build/libs" / filename, dist / filename)

    laboratory = dist / "explorer-fixtures"
    laboratory.mkdir(exist_ok=True)
    for jar in sorted((ROOT / "explorer-fixtures/build/fixtures").glob("*.jar")):
        shutil.copy2(jar, laboratory / jar.name)

    subprocess.run([sys.executable, str(ROOT / "scripts/build_legacy.py"), "--javac", javac], cwd=ROOT, env=env, check=True)
    subprocess.run([sys.executable, str(ROOT / "scripts/build_deep_fixture.py"), "--javac", javac], cwd=ROOT, env=env, check=True)
    subprocess.run([sys.executable, str(ROOT / "scripts/build_reference.py"), "--javac", javac], cwd=ROOT, env=env, check=True)

    manifest = {}
    for file in sorted(dist.glob("*.jar")):
        with file.open("rb") as stream:
            manifest[file.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    (dist / "SHA256.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print("Artifacts:", dist)


if __name__ == "__main__":
    main()
