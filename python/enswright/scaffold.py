"""Automatic Playwright-style test & GitHub Actions CI generator from plugin descriptors."""
from __future__ import annotations
from pathlib import Path
import re
import zipfile


def _read_descriptor(source: Path) -> tuple[dict, str | None]:
    raw_text = None
    if source.is_file() and zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as z:
            for name in ("plugin.yml", "paper-plugin.yml"):
                if name in z.namelist():
                    raw_text = z.read(name).decode("utf-8", errors="replace")
                    break
    elif source.is_dir():
        for rel in ("plugin.yml", "paper-plugin.yml", "src/main/resources/plugin.yml", "src/main/resources/paper-plugin.yml"):
            p = source / rel
            if p.is_file():
                raw_text = p.read_text(encoding="utf-8", errors="replace")
                break
    elif source.is_file() and source.suffix.lower() in (".yml", ".yaml"):
        raw_text = source.read_text(encoding="utf-8", errors="replace")

    if not raw_text:
        return {"name": source.stem or "MyPlugin", "commands": {}, "permissions": {}}, None

    try:
        import yaml
        parsed = yaml.safe_load(raw_text) or {}
        if isinstance(parsed, dict):
            return parsed, raw_text
    except Exception:
        pass

    name_m = re.search(r"(?m)^name:\s*['\"]?([^'\"\n#]+)", raw_text)
    cmds: dict[str, dict] = {}
    in_cmds = False
    for line in raw_text.splitlines():
        if line.strip() == "commands:":
            in_cmds = True
            continue
        if in_cmds:
            if line and not line.startswith(" "):
                break
            if line.startswith("  ") and not line.startswith("   ") and ":" in line:
                cmds[line.strip().split(":", 1)[0]] = {}
    return {"name": name_m.group(1).strip() if name_m else (source.stem or "MyPlugin"), "commands": cmds, "permissions": {}}, raw_text


def init_tests(source: str | Path, out_dir: str | Path = "tests") -> dict:
    """Inspect a plugin JAR or directory and scaffold a Playwright-style EnsWright test file."""
    src = Path(source).resolve()
    desc, _ = _read_descriptor(src)
    plugin_name = str(desc.get("name") or src.stem or "MyPlugin")
    slug = re.sub(r"[^a-z0-9_]+", "_", plugin_name.lower()).strip("_") or "plugin"
    cmds = list((desc.get("commands") or {}).keys()) if isinstance(desc.get("commands"), dict) else []
    first_cmd = cmds[0] if cmds else "help"

    out_root = Path(out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    out_file = out_root / f"test_{slug}.py"
    jar_hint = str(src).replace("\\", "/") if src.suffix == ".jar" else "build/libs/MyPlugin.jar"

    content = f'''"""Auto-generated EnsWright Playwright-style tests for {plugin_name}."""
from pathlib import Path
from enswright import EnsWright, expect
from enswright.audit import audit_artifact
from enswright.fuzzer import fuzz_artifact

PLUGIN_JAR = Path({jar_hint!r})


def test_{slug}_loads_and_responds():
    ew = EnsWright()
    with ew.mock(plugins=[PLUGIN_JAR]) as mc:
        player = mc.player("Tester1")
        mc.tick(2)
        player.command("{first_cmd}")
        mc.tick(1)
        expect(player.name).to_equal("Tester1")


def test_{slug}_audit_and_fuzz():
    audit = audit_artifact(PLUGIN_JAR, mock_probe=True)
    assert "lint" in audit
    fuzz = fuzz_artifact(PLUGIN_JAR, commands={cmds or [first_cmd]!r}, max_payloads=5)
    assert fuzz["passed"], fuzz["findings"]
'''
    out_file.write_text(content, encoding="utf-8")
    return {
        "schema": "enswright.init/v1",
        "plugin": plugin_name,
        "generated": str(out_file.resolve()),
        "commands": cmds,
    }


def init_ci(
    out_path: str | Path = ".github/workflows/enswright.yml",
    *,
    targets: tuple[str, ...] | list[str] = ("paper:1.20.4", "paper:1.21.4", "paper:26.3"),
    artifact: str = "build/libs/*.jar",
) -> dict:
    """Generate a GitHub Actions CI workflow running audit, fuzz, matrix, and pytest."""
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    targets_csv = ",".join(str(t).strip() for t in targets if str(t).strip())
    workflow = f"""name: EnsWright Minecraft QA
on:
  push:
    branches: [main, master]
  pull_request:

jobs:
  enswright-qa:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-java@v4
        with:
          distribution: temurin
          java-version: 21
      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'
      - name: Build Plugin
        run: ./gradlew build || true
      - name: Install EnsWright
        run: pip install -e .
      - name: Pre-Release Security Audit & Fuzz
        run: |
          JAR=$(ls {artifact} | head -n 1)
          enswright audit "$JAR" --out .enswright/ci-audit
          enswright fuzz "$JAR" --out .enswright/ci-fuzz
      - name: Multi-Version Matrix Smoke
        run: |
          JAR=$(ls {artifact} | head -n 1)
          enswright matrix "$JAR" --targets {targets_csv} --fast --accept-eula --out .enswright/ci-matrix
      - name: Run Python Test Suite
        run: enswright test -q
"""
    target.write_text(workflow, encoding="utf-8")
    return {
        "schema": "enswright.ci-init/v1",
        "path": str(target.resolve()),
        "targets": list(targets),
        "artifact": artifact,
    }
