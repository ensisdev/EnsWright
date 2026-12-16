"""Automated command & GUI dupe/exploit fuzzer for Minecraft plugins."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import time
import zipfile
from .fastboot import default_dist_jar
from .telemetry_bus import StudioBus

FUZZ_PAYLOADS: tuple[str, ...] = (
    "",
    "-1",
    "0",
    "2147483647",
    "999999999999999",
    "NaN",
    "Infinity",
    "../../etc/passwd",
    "' OR 1=1--",
    "A" * 256,
)

GUI_DUPE_STRATEGIES: tuple[str, ...] = (
    "shift_click",
    "hotbar_swap",
    "offhand_swap",
    "double_click",
    "drop_outside",
    "close_during_click",
    "concurrent_race",
)


def _discover_plugin_commands(artifact: Path) -> list[str]:
    cmds: list[str] = []
    if not artifact.is_file() or not zipfile.is_zipfile(artifact):
        return cmds
    with zipfile.ZipFile(artifact) as z:
        for yml_name in ("plugin.yml", "paper-plugin.yml"):
            if yml_name not in z.namelist():
                continue
            txt = z.read(yml_name).decode("utf-8", errors="replace")
            try:
                import yaml
                data = yaml.safe_load(txt) or {}
                if isinstance(data.get("commands"), dict):
                    cmds.extend(str(k) for k in data["commands"].keys())
            except Exception:
                in_cmds = False
                for line in txt.splitlines():
                    if line.strip() == "commands:":
                        in_cmds = True
                        continue
                    if in_cmds:
                        if line and not line.startswith(" "):
                            break
                        if line.startswith("  ") and not line.startswith("   ") and ":" in line:
                            cmds.append(line.strip().split(":", 1)[0])
    return list(dict.fromkeys(c for c in cmds if c))


def _item_totals(snapshot: dict | None) -> int:
    if not isinstance(snapshot, dict):
        return 0
    return sum(int(item.get("amount", 1)) for item in snapshot.get("items", []) if isinstance(item, dict))


def _safe_inventory_totals(bot) -> int:
    try:
        return _item_totals(bot.inventory())
    except Exception:
        return 0


def fuzz_artifact(
    artifact: str | Path,
    *,
    commands: tuple[str, ...] | list[str] = (),
    gui_command: str | None = None,
    max_payloads: int = 10,
    output: str | Path | None = None,
    studio_root: str | Path = ".enswright",
) -> dict:
    """Boot a fast local MockRuntime session and fuzz commands + GUI dupe strategies."""
    from .api import EnsWright
    from .errors import LabError

    t0 = time.monotonic()
    art_path = Path(artifact).resolve()
    runtime = default_dist_jar("EnsWright-MockRuntime.jar")
    if not runtime.is_file():
        raise FileNotFoundError(f"Missing {runtime}; run scripts/build.py first")

    target_cmds = [str(c).lstrip("/") for c in commands if str(c).strip()] or _discover_plugin_commands(art_path)
    payloads = list(FUZZ_PAYLOADS[: max(1, min(int(max_payloads), len(FUZZ_PAYLOADS)))])
    findings: list[dict] = []
    cases_run = 0
    gui_checks: list[dict] = []

    with EnsWright.mock(plugins=[art_path], runtime_jar=runtime, root=studio_root) as mc:
        bot = mc.player("FuzzBot1")
        bot2 = mc.player("FuzzBot2")
        for cmd in target_cmds:
            for payload in payloads:
                cases_run += 1
                line = f"{cmd} {payload}".strip()
                try:
                    bot.command(line)
                    mc.tick(1)
                except LabError as exc:
                    findings.append({
                        "code": "COMMAND_CRASH",
                        "severity": "high",
                        "command": cmd,
                        "payload": payload,
                        "message": f"{exc.code}: {exc.message}",
                    })
                except Exception as exc:
                    findings.append({
                        "code": "COMMAND_EXCEPTION",
                        "severity": "medium",
                        "command": cmd,
                        "payload": payload,
                        "message": str(exc),
                    })

        if gui_command:
            gcmd = gui_command.lstrip("/")
            for strategy in GUI_DUPE_STRATEGIES:
                cases_run += 1
                before_total = _safe_inventory_totals(bot)
                try:
                    bot.command(gcmd)
                    mc.tick(1)
                    if strategy == "shift_click":
                        bot.click(0, action="MOVE_TO_OTHER_INVENTORY")
                    elif strategy == "hotbar_swap":
                        bot.click(0, button=0, action="HOTBAR_SWAP")
                    elif strategy == "offhand_swap":
                        bot.click(0, button=40, action="HOTBAR_SWAP")
                    elif strategy == "double_click":
                        bot.click(0)
                        bot.click(0)
                    elif strategy == "drop_outside":
                        bot.click(0, action="DROP_ONE_SLOT")
                    elif strategy == "close_during_click":
                        bot.click(0)
                        bot.close_inventory()
                        mc.tick(1)
                    elif strategy == "concurrent_race":
                        bot2.command(gcmd)
                        with ThreadPoolExecutor(max_workers=2) as pool:
                            f1 = pool.submit(bot.click, 0)
                            f2 = pool.submit(bot2.click, 0)
                            f1.result()
                            f2.result()
                    mc.tick(2)
                    after_total = _safe_inventory_totals(bot)
                    if after_total > before_total + 64:
                        findings.append({
                            "code": "POTENTIAL_ITEM_DUPE",
                            "severity": "critical",
                            "strategy": strategy,
                            "before_items": before_total,
                            "after_items": after_total,
                            "message": f"Inventory count increased from {before_total} to {after_total} during {strategy}",
                        })
                    gui_checks.append({
                        "strategy": strategy,
                        "status": "checked",
                        "before_items": before_total,
                        "after_items": after_total,
                    })
                except Exception as exc:
                    gui_checks.append({"strategy": strategy, "status": "no-gui-or-rejected", "detail": str(exc)[:200]})

    dur = round((time.monotonic() - t0) * 1000, 1)
    report = {
        "schema": "enswright.fuzz/v1",
        "artifact": str(art_path),
        "passed": len(findings) == 0,
        "duration_ms": dur,
        "commands_tested": target_cmds,
        "cases_run": cases_run,
        "findings": findings,
        "gui_checks": gui_checks,
        "strategies": list(GUI_DUPE_STRATEGIES),
    }
    if output:
        out_path = Path(output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    StudioBus(studio_root).save_run(
        None,
        {
            "kind": "fuzz",
            "title": f"Fuzz {art_path.name}",
            "status": "passed" if report["passed"] else "failed",
            "duration_ms": dur,
            "summary": {"commands": len(target_cmds), "cases": cases_run, "findings": len(findings)},
            "findings": findings,
        },
    )
    return report
