"""EnsWright CLI — Playwright for Minecraft (testing, multi-version smoke, 3D preview, audit, studio UI, MCP)."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import subprocess
import sys
from .discovery import inspect_jar
from .errors import LabError
from .fastboot import default_cache, default_dist_jar, default_java
from .lab import Lab


def guide_payload() -> dict:
    from .runtimes import FAMILIES
    return {
        "schema": "enswright.guide/v1",
        "name": "EnsWright",
        "tagline": "Playwright for Minecraft — observable execution, multi-version testing, 3D Block Display preview, security audit, and profiling for AI agents and studios.",
        "version": "1.0.0",
        "server_families": sorted(FAMILIES.keys()),
        "version_span": "1.8 -> latest Mojang release (e.g. 26.3)",
        "quick_commands": {
            "run_python_test": "enswright run my_test.py",
            "pytest_suite": "enswright test tests/",
            "static_lint": "enswright lint MyPlugin.jar --version 1.21.4 --family paper",
            "fast_smoke": "enswright smoke MyPlugin.jar --family paper --version 1.21.4 --fast --accept-eula",
            "real_client_screenshot": "enswright shot MyPlugin.jar --family paper --version 1.21.4 --out .enswright/shot.png --accept-eula --fast",
            "real_client_baseline": "enswright shot MyPlugin.jar --camera 0,100,0,90,0 --baseline baseline.png --threshold 0.02 --diff diff.png --accept-eula",
            "multi_version_matrix": "enswright matrix MyPlugin.jar --targets paper:1.8.8,paper:1.21.4,folia:1.21.4,purpur:1.21.4 --fast --accept-eula",
            "preview_3d_block_display": "enswright preview3d model.mcfunction --out .enswright/3d --render-png",
            "security_and_qa_audit": "enswright audit MyPlugin.jar --targets paper:1.21.4,folia:1.21.4 --accept-eula",
            "live_web_panel": "enswright ui --port 4173",
            "warm_server": "enswright server start --family paper --version 1.21.4 --plugin MyPlugin.jar --accept-eula",
            "protocol_bot": "enswright bot command --port 25565 --player Bot1 --command 'shop'",
            "fuzz_plugin": "enswright fuzz MyPlugin.jar --gui-command shop --out .enswright/fuzz.json",
            "explore_plugin": "enswright explore MyPlugin.jar --output .enswright/explore1",
            "explore_whole_server": "enswright explore ./my-server --accept-eula --minutes 30 --output .enswright/explore2",
            "explore_replay": "enswright explore MyPlugin.jar --replay .enswright/explore1/replays/gain-0123.json",
            "init_tests": "enswright init MyPlugin.jar --out-dir tests",
            "init_ci": "enswright ci-init",
            "dev_watch": "enswright dev tests/test_plugin.py --watch src",
            "spark_plus_profile": "enswright profile analyze profile.sparkprofile --only-ticks-over 50",
            "trace_viewer": "enswright trace inspect trace.zip",
            "proxy_network": "enswright network --proxy velocity --accept-eula",
            "crash_recovery": "enswright crash-test --family paper --version 1.21.4 --accept-eula",
            "mcp_server": "enswright mcp",
        },
        "python_dsl_example": (
            "from enswright import EnsWright, expect\n"
            "with EnsWright.mock(['MyPlugin.jar']) as mc:\n"
            "    p = mc.player('Alex')\n"
            "    p.command('shop')\n"
            "    expect(p.inventory()).to_have_title('Shop')\n"
            "    p.click(13)\n"
            "    expect(p.messages()).to_contain('Purchased')\n"
        ),
        "mcp_tools": [
            "enswright_guide", "enswright_inspect", "enswright_lint", "enswright_smoke",
            "enswright_matrix", "enswright_preview3d", "enswright_audit",
            "enswright_start", "enswright_call", "enswright_client", "enswright_report", "enswright_stop",
            "enswright_profiler", "enswright_deep", "enswright_workbench", "enswright_profiles",
            "enswright_model", "enswright_bisect", "enswright_soak", "enswright_visual_matrix",
            "enswright_gate", "enswright_scenario", "enswright_fuzz", "enswright_experiment",
            "enswright_mutations", "enswright_spark", "enswright_provision", "enswright_explore", "enswright_explore_server",
            "enswright_visual", "enswright_http_fixture", "enswright_java",
        ],
    }


def _parse_command_specs(items: list[str]) -> list[dict]:
    out = []
    for raw in items:
        if ":" in raw:
            cmd, _, expect = raw.partition(":")
            out.append({"command": cmd.strip(), "expect": expect.strip() or None})
        else:
            out.append({"command": raw.strip()})
    return out


def _classify_content(paths: list[str]) -> dict:
    plugins, mods, datapacks, scripts = [], [], [], []
    for raw in paths:
        p = Path(raw)
        name = p.name.lower()
        if name.endswith(".sk"):
            scripts.append(str(p))
        elif name.endswith(".zip") or (p.is_dir() and (p / "pack.mcmeta").is_file()):
            datapacks.append(str(p))
        elif name.endswith(".jar"):
            import zipfile
            is_mod = False
            try:
                with zipfile.ZipFile(p) as z:
                    names = set(z.namelist())
                    if any(x in names for x in ("fabric.mod.json", "quilt.mod.json", "META-INF/mods.toml", "META-INF/neoforge.mods.toml", "mcmod.info")) and not ({"plugin.yml", "paper-plugin.yml"} & names):
                        is_mod = True
            except Exception:
                pass
            (mods if is_mod else plugins).append(str(p))
        else:
            plugins.append(str(p))
    return {"plugins": plugins, "mods": mods, "datapacks": datapacks, "scripts": scripts}


def main(argv: list[str] | None = None):
    epilog = (
        "Quick Examples:\n"
        "  enswright guide                         # Full AI-agent & studio command cheat-sheet\n"
        "  enswright run examples/demo_enswright.py\n"
        "  enswright lint MyPlugin.jar --version 1.21.4 --family paper\n"
        "  enswright smoke MyPlugin.jar --family paper --version 1.21.4 --fast --accept-eula\n"
        "  enswright matrix MyPlugin.jar --targets paper:1.8.8,paper:1.21.4,folia:1.21.4 --fast --accept-eula\n"
        "  enswright preview3d examples/block_display_demo.mcfunction --out .enswright/3d --render-png\n"
        "  enswright audit MyPlugin.jar --out .enswright/audit\n"
        "  enswright ui --port 4173                # Open local EnsWright Studio web panel\n"
    )
    parser = argparse.ArgumentParser(
        prog="enswright",
        description="EnsWright — Playwright for Minecraft: test, lint, 3D preview, audit & profile.",
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--root", default=".enswright")
    parser.add_argument("--java")
    commands = parser.add_subparsers(dest="command", required=True)

    # AI Guide
    guide_cmd = commands.add_parser("guide", help="Print AI-agent & developer quickstart capabilities")
    guide_cmd.add_argument("--markdown", action="store_true")

    # Direct Python script or JSON scenario runner
    run_cmd = commands.add_parser("run", help="Run a Python test script (.py) or JSON scenario (.json)")
    run_cmd.add_argument("target")
    run_cmd.add_argument("--backend", choices=["mock", "paper"], default="mock")
    run_cmd.add_argument("--runtime-jar")
    run_cmd.add_argument("--server-jar")
    run_cmd.add_argument("--bridge-jar")
    run_cmd.add_argument("--plugin", action="append", default=[])
    run_cmd.add_argument("--accept-eula", action="store_true")

    # Pytest wrapper
    test_cmd = commands.add_parser("test", help="Run pytest suite with EnsWright Studio telemetry")
    test_cmd.add_argument("paths", nargs="*", default=["tests"])
    test_cmd.add_argument("-k", dest="expr")
    test_cmd.add_argument("-q", action="store_true")

    # Real multi-version/family smoke
    smoke_cmd = commands.add_parser("smoke", help="Boot a real server (1.8->latest, 23 families) and verify content")
    smoke_cmd.add_argument("content", nargs="*", help="Plugins (.jar), mods (.jar), datapacks (.zip/dir), or Skript (.sk)")
    smoke_cmd.add_argument("--family", default="paper")
    smoke_cmd.add_argument("--version", default="1.21.4")
    smoke_cmd.add_argument("--cache")
    smoke_cmd.add_argument("--output")
    smoke_cmd.add_argument("--command", dest="console_commands", action="append", default=[], help="Console command or 'cmd:expect_regex'")
    smoke_cmd.add_argument("--fast", action="store_true", help="Use flat world, template cache, hardlinks, and fast JVM flags")
    smoke_cmd.add_argument("--accept-eula", action="store_true")
    smoke_cmd.add_argument("--memory", default="2G")

    # Multi-version/family matrix
    matrix_smoke_cmd = commands.add_parser("matrix", help="Run smoke across multiple family:version targets or a DeepTest plan")
    matrix_smoke_cmd.add_argument("inputs", nargs="+", help="Content files OR single matrix plan.json")
    matrix_smoke_cmd.add_argument("--targets", help="Comma-separated family:version list, e.g. paper:1.8.8,paper:1.21.4,folia:1.21.4")
    matrix_smoke_cmd.add_argument("--cache")
    matrix_smoke_cmd.add_argument("--output", default=".enswright/matrix")
    matrix_smoke_cmd.add_argument("--command", dest="console_commands", action="append", default=[])
    matrix_smoke_cmd.add_argument("--parallel", type=int, default=1)
    matrix_smoke_cmd.add_argument("--shot", action="store_true", help="Capture a real-client screenshot per target instead of console smoke")
    matrix_smoke_cmd.add_argument("--shot-out", default="shot.png")
    matrix_smoke_cmd.add_argument("--fast", action="store_true", default=True)
    matrix_smoke_cmd.add_argument("--no-fast", dest="fast", action="store_false")
    matrix_smoke_cmd.add_argument("--accept-eula", action="store_true")

    # Real Fabric client screenshot (server + client in one command)
    shot_cmd = commands.add_parser("shot", help="Boot a real server + Fabric client and capture a framebuffer PNG")
    shot_cmd.add_argument("content", nargs="*", help="Plugin/mod JARs to load on the server")
    shot_cmd.add_argument("--family", default="paper")
    shot_cmd.add_argument("--version", default="1.21.4")
    shot_cmd.add_argument("--cache")
    shot_cmd.add_argument("--out", default=".enswright/shot.png")
    shot_cmd.add_argument("--accept-eula", action="store_true")
    shot_cmd.add_argument("--fast", action="store_true", default=True)
    shot_cmd.add_argument("--no-fast", dest="fast", action="store_false")
    shot_cmd.add_argument("--memory", default="2G")
    shot_cmd.add_argument("--command", dest="console_commands", action="append", default=[], help="Server console command or 'cmd:expect_regex'")
    shot_cmd.add_argument("--player-command", dest="player_commands", action="append", default=[], help="Command sent from the client player")
    shot_cmd.add_argument("--username", default="EnsWrightTest")
    shot_cmd.add_argument("--width", type=int, default=1280)
    shot_cmd.add_argument("--height", type=int, default=720)
    shot_cmd.add_argument("--camera", dest="cameras", action="append", default=[], help="x,y,z[,yaw[,pitch]][=baseline.png] (repeatable)")
    shot_cmd.add_argument("--baseline")
    shot_cmd.add_argument("--threshold", type=float, default=0.02, help="Max changed-pixel ratio vs baseline")
    shot_cmd.add_argument("--pixel-threshold", type=int, default=16)
    shot_cmd.add_argument("--diff")
    shot_cmd.add_argument("--video", help="Output .mp4 (ffmpeg) or .gif video path")
    shot_cmd.add_argument("--fps", type=int, default=10)
    shot_cmd.add_argument("--duration", type=float, default=5)
    shot_cmd.add_argument("--keep-open", action="store_true", help="Leave client/server running after capture (same process lifetime)")

    # Studio Web Panel
    ui_cmd = commands.add_parser("ui", help="Start local EnsWright Studio web panel (live timeline, 3D viewer, profiler)")
    ui_cmd.add_argument("--port", type=int, default=4173)
    ui_cmd.add_argument("--no-open", action="store_true")

    # 3D Model & Block Display preview
    p3d_cmd = commands.add_parser("preview3d", help="Render & analyze 3D models / Block Displays (PNG multi-angle + interactive HTML)")
    p3d_cmd.add_argument("source", help="Path to .mcfunction / .json / .bbmodel, or raw /summon block_display command")
    p3d_cmd.add_argument("--out", default=".enswright/preview3d")
    p3d_cmd.add_argument("--render-png", action="store_true", default=True)
    p3d_cmd.add_argument("--no-png", dest="render_png", action="store_false")

    # Security & QA audit
    audit_cmd = commands.add_parser("audit", help="Run pre-release security, lint, Folia-check, and runtime probe audit")
    audit_cmd.add_argument("artifact", help="Plugin/mod JAR or pack path")
    audit_cmd.add_argument("--targets", help="Optional comma-separated family:version targets for real server smoke")
    audit_cmd.add_argument("--family", default="paper")
    audit_cmd.add_argument("--version", default="1.21.4")
    audit_cmd.add_argument("--cache")
    audit_cmd.add_argument("--out", "--output", dest="output")
    audit_cmd.add_argument("--no-mock-probe", dest="mock_probe", action="store_false")
    audit_cmd.add_argument("--accept-eula", action="store_true")

    # Warm server controller
    srv_cmd = commands.add_parser("server", help="Manage persistent warm test servers")
    srv_sub = srv_cmd.add_subparsers(dest="server_action", required=True)
    srv_start = srv_sub.add_parser("start")
    srv_start.add_argument("--name", default="default")
    srv_start.add_argument("--family", default="paper")
    srv_start.add_argument("--version", default="1.21.4")
    srv_start.add_argument("--plugin", action="append", default=[])
    srv_start.add_argument("--cache")
    srv_start.add_argument("--memory", default="2G")
    srv_start.add_argument("--port", type=int)
    srv_start.add_argument("--fast", action="store_true", default=True)
    srv_start.add_argument("--accept-eula", action="store_true")
    srv_status = srv_sub.add_parser("status")
    srv_status.add_argument("--name", default="default")
    srv_exec = srv_sub.add_parser("exec")
    srv_exec.add_argument("cmd")
    srv_exec.add_argument("--name", default="default")
    srv_logs = srv_sub.add_parser("logs")
    srv_logs.add_argument("--name", default="default")
    srv_logs.add_argument("--lines", type=int, default=80)
    srv_stop = srv_sub.add_parser("stop")
    srv_stop.add_argument("--name", default="default")
    srv_sub.add_parser("list")

    # Protocol bot actions
    bot_cmd = commands.add_parser("bot", help="Connect real Minecraft protocol bots and run actions")
    bot_cmd.add_argument("bot_action", choices=["command", "chat", "inventory", "dig", "place", "stress"])
    bot_cmd.add_argument("--host", default="127.0.0.1")
    bot_cmd.add_argument("--port", type=int, default=25565)
    bot_cmd.add_argument("--version", default="1.21.4")
    bot_cmd.add_argument("--player", default="EnsBot1")
    bot_cmd.add_argument("--command", dest="bot_command")
    bot_cmd.add_argument("--message")
    bot_cmd.add_argument("--count", type=int, default=5)
    bot_cmd.add_argument("--x", type=int, default=0)
    bot_cmd.add_argument("--y", type=int, default=64)
    bot_cmd.add_argument("--z", type=int, default=0)

    # Faz A: Fuzzer, Test/CI Scaffold, Dev Watch
    fuzz_cmd = commands.add_parser("fuzz", help="Fuzz plugin commands & GUI dupe strategies in MockRuntime")
    fuzz_cmd.add_argument("artifact")
    fuzz_cmd.add_argument("--cmd", dest="fuzz_commands", action="append", default=[])
    fuzz_cmd.add_argument("--gui-command")
    fuzz_cmd.add_argument("--max-payloads", type=int, default=10)
    fuzz_cmd.add_argument("--out", "--output", dest="output")

    init_cmd = commands.add_parser("init", help="Auto-generate Playwright-style tests from plugin JAR or directory")
    init_cmd.add_argument("source")
    init_cmd.add_argument("--out-dir", default="tests")

    ci_cmd = commands.add_parser("ci-init", help="Generate GitHub Actions QA workflow for EnsWright")
    ci_cmd.add_argument("--out", default=".github/workflows/enswright.yml")
    ci_cmd.add_argument("--targets", default="paper:1.20.4,paper:1.21.4,paper:26.3")
    ci_cmd.add_argument("--artifact", default="build/libs/*.jar")

    dev_cmd = commands.add_parser("dev", help="Hot-reload build & test watch runner")
    dev_cmd.add_argument("target", help="Test .py file or scenario .json")
    dev_cmd.add_argument("--watch", action="append", default=["."])
    dev_cmd.add_argument("--build", dest="build_cmd")
    dev_cmd.add_argument("--interval", type=float, default=1.0)
    dev_cmd.add_argument("--once", action="store_true")
    dev_cmd.add_argument("--plugin", action="append", default=[])

    # Faz B: Spark+ Profiler & Trace Viewer
    prof_cmd = commands.add_parser("profile", help="Spark+ profiler: health, tick-spike analysis, blocking guard, leak detector, diff, HTML")
    prof_sub = prof_cmd.add_subparsers(dest="profile_action", required=True)
    prof_sub.add_parser("health")
    prof_an = prof_sub.add_parser("analyze")
    prof_an.add_argument("source")
    prof_an.add_argument("--only-ticks-over", type=float)
    prof_an.add_argument("--thread")
    prof_an.add_argument("--package-prefix")
    prof_an.add_argument("--html")
    prof_diff = prof_sub.add_parser("diff")
    prof_diff.add_argument("before")
    prof_diff.add_argument("after")
    prof_diff.add_argument("--max-regression", type=float, default=0.25)
    prof_leak = prof_sub.add_parser("leak")
    prof_leak.add_argument("snapshots", help="JSON list of heap histograms")
    prof_leak.add_argument("--min-growth", type=int, default=1048576)

    trace_cmd = commands.add_parser("trace", help="Inspect or export Playwright-style Trace Viewer ZIPs")
    trace_sub = trace_cmd.add_subparsers(dest="trace_action", required=True)
    tr_in = trace_sub.add_parser("inspect")
    tr_in.add_argument("zip_path")
    tr_html = trace_sub.add_parser("html")
    tr_html.add_argument("zip_path")
    tr_html.add_argument("--out", default=".enswright/trace.html")

    # Faz C: Proxy Network & Crash Recovery
    net_cmd = commands.add_parser("network", help="Boot & verify multi-server Velocity/BungeeCord + backend network")
    net_cmd.add_argument("--proxy", default="velocity")
    net_cmd.add_argument("--proxy-version", default="3.4.0-SNAPSHOT")
    net_cmd.add_argument("--forwarding", choices=["modern", "legacy", "none"], default="modern")
    net_cmd.add_argument("--backend-family", default="paper")
    net_cmd.add_argument("--backend-version", default="1.21.4")
    net_cmd.add_argument("--plugin", action="append", default=[])
    net_cmd.add_argument("--cache")
    net_cmd.add_argument("--output", default=".enswright/network")
    net_cmd.add_argument("--fast", action="store_true", default=True)
    net_cmd.add_argument("--accept-eula", action="store_true")

    crash_cmd = commands.add_parser("crash-test", help="Kill server mid-flight and verify clean reboot recovery")
    crash_cmd.add_argument("--family", default="paper")
    crash_cmd.add_argument("--version", default="1.21.4")
    crash_cmd.add_argument("--plugin", action="append", default=[])
    crash_cmd.add_argument("--cache")
    crash_cmd.add_argument("--output", default=".enswright/crash-recovery")
    crash_cmd.add_argument("--fast", action="store_true", default=True)
    crash_cmd.add_argument("--accept-eula", action="store_true")

    # Classic EnsWright commands preserved
    inspect = commands.add_parser("inspect", help="Inspect plugin/mod JAR descriptors, classes and signatures")
    inspect.add_argument("jar")
    commands.add_parser("mcp", help="Start stdio MCP server for AI coding agents")
    lint_cmd = commands.add_parser("lint", help="Static checks for plugins, mods, data/resource packs, Skript, functions, YAML and JSON")
    lint_cmd.add_argument("path", nargs="+")
    lint_cmd.add_argument("--version", help="Target Minecraft version, e.g. 1.21.4 or 1.8.8")
    lint_cmd.add_argument("--family", help="Target server family; selects which mod metadata is binding")
    lint_cmd.add_argument("--cache", help="Download cache for official pack formats (Mojang server JAR)")
    java_cmd = commands.add_parser("java", help="Download a checksum-verified Eclipse Temurin JDK")
    java_cmd.add_argument("major", type=int, nargs="+")
    java_cmd.add_argument("--cache")
    workbench = commands.add_parser("workbench", help="Execute low-level Workbench research action")
    workbench.add_argument("plan", help="JSON {action, arguments}; use catalog to list actions")
    workbench.add_argument("--output")
    profiler = commands.add_parser("profiler", help="Run profiler analysis or serve profiler UI")
    profiler.add_argument("plan", help="JSON {action, arguments} or serve")
    profiler.add_argument("--port", type=int, default=0)
    profiler.add_argument("--output")
    deep = commands.add_parser("deep", help="Run DeepTest orchestrator action")
    deep.add_argument("plan", help="JSON {action, arguments}; use catalog for actions")
    deep.add_argument("--output")
    profiles_cmd = commands.add_parser("profiles", help="List supported server/version compatibility profiles")
    profiles_cmd.add_argument("--family")
    profiles_cmd.add_argument("--game-version")
    profiles_cmd.add_argument("--limit", type=int, default=100)
    profiles_cmd.add_argument("--offset", type=int, default=0)
    doctor = commands.add_parser("doctor", help="Check local Java, Node, and environment readiness")
    doctor.add_argument("--plugin", action="append", default=[])
    for name in ("experiment", "mutate", "bisect"):
        item = commands.add_parser(name)
        item.add_argument("plan")
        item.add_argument("--output", required=True)
    ex = commands.add_parser("explore", help="Let bots try things on a whole server, plugin, mod, data pack or script and report what looks wrong")
    ex.add_argument("content", nargs="+", help="A server folder (it is copied, never changed), or plugin/mod JARs, data packs and .sk scripts")
    ex.add_argument("--output", help="Empty folder for the report, the copy and the replays")
    ex.add_argument("--backend", choices=["auto", "mock", "datapack", "server"], default="auto")
    ex.add_argument("--accept-eula", action="store_true", help="You accept Minecraft's EULA; needed to start a real server")
    ex.add_argument("--family", default="paper", help="Server software for loose content")
    ex.add_argument("--server-version", help="Minecraft version (default: detected from the folder, else 1.21.4)")
    ex.add_argument("--start", nargs=argparse.REMAINDER, help="Last option: your own start command; {port} is replaced")
    ex.add_argument("--allow-external", action="store_true", help="Run although settings point to a database or service outside the copy")
    ex.add_argument("--exclude-plugin", action="append", default=[])
    ex.add_argument("--bridge", default="auto", help="Bridge JAR, 'auto' or 'none'")
    ex.add_argument("--balance-command", help="Command that prints a player's money, for servers without the bridge or Vault")
    ex.add_argument("--known", help="JSON file with events that are meant to happen")
    ex.add_argument("--replay", help="Repeat the steps of one saved finding instead of searching")
    ex.add_argument("--seed", type=int, default=1)
    ex.add_argument("--steps", type=int, default=600)
    ex.add_argument("--minutes", type=float, default=5, help="Time limit for the search")
    ex.add_argument("--verify-minutes", type=float, default=5, help="Time limit for repeating and shortening")
    ex.add_argument("--cache"); ex.add_argument("--java"); ex.add_argument("--memory", default="2G")
    ex.add_argument("--json", action="store_true", help="Print the whole report as JSON")

    spark = commands.add_parser("spark", help="Analyze spark profile")
    spark.add_argument("profile")
    spark.add_argument("--package-prefix")
    compare = commands.add_parser("compare", help="Compare two JMH benchmark JSON files")
    compare.add_argument("before")
    compare.add_argument("after")
    gate = commands.add_parser("gate", help="Statistical JMH regression gate")
    gate.add_argument("before")
    gate.add_argument("after")
    gate.add_argument("--max-regression", type=float, default=0.05)
    provision = commands.add_parser("provision", help="Download/build version-pinned server or client artifacts")
    provision.add_argument("kind", choices=["forge", "neoforge", "quilt", "pufferfish", "mohist", "arclight", "spongevanilla", "paper", "purpur", "leaf", "folia", "velocity", "bungeecord", "spigot", "craftbukkit", "bukkit", "waterfall", "vanilla", "fabric", "client"])
    provision.add_argument("--jar")
    provision.add_argument("--build-java")
    provision.add_argument("--build", default="latest")
    provision.add_argument("--allow-experimental", action="store_true")
    provision.add_argument("--cache")
    provision.add_argument("--version")
    for runtime_command in ("model", "soak"):
        rc = commands.add_parser(runtime_command)
        rc.add_argument("scenario")
        rc.add_argument("--backend", choices=["mock", "paper"], default="mock")
        rc.add_argument("--runtime-jar")
        rc.add_argument("--server-jar")
        rc.add_argument("--bridge-jar")
        rc.add_argument("--plugin", action="append", default=[])
        rc.add_argument("--accept-eula", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.command == "guide":
            info = guide_payload()
            if args.markdown:
                print(f"# {info['name']} ({info['version']})\n{info['tagline']}\n\n## Families ({len(info['server_families'])})\n" + ", ".join(info["server_families"]) + "\n\n## Commands\n" + "\n".join(f"- `{k}`: `{v}`" for k, v in info["quick_commands"].items()))
                return
            result = info
        elif args.command == "run":
            from .runner import run_target
            result = run_target(
                args.target,
                root=args.root,
                java=args.java,
                backend=args.backend,
                runtime_jar=args.runtime_jar,
                server_jar=args.server_jar,
                bridge_jar=args.bridge_jar,
                plugins=tuple(args.plugin),
                accept_eula=args.accept_eula,
            )
        elif args.command == "test":
            from .telemetry_bus import StudioBus
            import time as _t
            t0 = _t.monotonic()
            cmd = [sys.executable, "-m", "pytest", *args.paths, *(["-k", args.expr] if args.expr else []), *(["-q"] if args.q else [])]
            proc = subprocess.run(cmd, text=True)
            dur = round((_t.monotonic() - t0) * 1000, 1)
            StudioBus(args.root).save_run(None, {"kind": "pytest", "title": "pytest " + " ".join(args.paths), "status": "passed" if proc.returncode == 0 else "failed", "duration_ms": dur, "summary": {"returncode": proc.returncode}})
            sys.exit(proc.returncode)
        elif args.command == "smoke":
            from .content_runtime import smoke
            classified = _classify_content(args.content)
            result = smoke(
                args.family,
                args.version,
                args.cache,
                args.output,
                accept_eula=args.accept_eula,
                plugins=classified["plugins"],
                mods=classified["mods"],
                datapacks=classified["datapacks"],
                scripts=classified["scripts"],
                commands=_parse_command_specs(args.console_commands),
                fast=args.fast,
                memory=args.memory,
                studio_root=args.root,
            )
        elif args.command == "matrix":
            if len(args.inputs) == 1 and args.inputs[0].endswith(".json") and not args.targets:
                from .matrix import run_matrix
                with_lab = Lab(args.root, args.java)
                try:
                    result = run_matrix(with_lab, json.loads(Path(args.inputs[0]).read_text(encoding="utf-8")), args.output)
                finally:
                    with_lab.close()
            else:
                from .content_runtime import matrix_smoke
                if not args.targets:
                    parser.error("--targets is required for multi-version smoke matrix (e.g. paper:1.8.8,paper:1.21.4,folia:1.21.4)")
                classified = _classify_content(args.inputs)
                targets = [t.strip() for t in args.targets.split(",") if t.strip()]
                if getattr(args, "shot", False):
                    from .shot import run_shot
                    rows = []
                    for target in targets:
                        fam, _, ver = target.partition(":")
                        out_dir = Path(args.output) / f"{fam.strip()}-{ver.strip()}"
                        shot_report = run_shot(
                            classified.get("plugins", []),
                            mods=classified.get("mods", []),
                            family=fam.strip(), version=ver.strip(), cache=args.cache,
                            out=str(out_dir / args.shot_out), root=args.root,
                            accept_eula=args.accept_eula, fast=args.fast,
                            commands=_parse_command_specs(args.console_commands),
                            java=args.java, studio_root=args.root,
                        )
                        rows.append({"target": target, "passed": bool(shot_report.get("passed")),
                                     "screenshot": shot_report.get("screenshot"),
                                     "report": shot_report.get("report")})
                    result = {"schema": "enswright.shot-matrix/v1",
                              "passed": all(r["passed"] for r in rows), "results": rows}
                    report_file = Path(args.output) / "shot-matrix.json"
                    report_file.parent.mkdir(parents=True, exist_ok=True)
                    report_file.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
                    result["report"] = str(report_file)
                else:
                    result = matrix_smoke(
                    targets,
                    plugins=classified["plugins"],
                    mods=classified["mods"],
                    datapacks=classified["datapacks"],
                    scripts=classified["scripts"],
                    commands=_parse_command_specs(args.console_commands),
                    cache=args.cache,
                    output=args.output,
                    accept_eula=args.accept_eula,
                    fast=args.fast,
                    parallel=args.parallel,
                    studio_root=args.root,
                )
        elif args.command == "shot":
            from .shot import run_shot
            classified = _classify_content(args.content)
            result = run_shot(
                classified.get("plugins", []),
                mods=classified.get("mods", []),
                family=args.family,
                version=args.version,
                cache=args.cache,
                out=args.out,
                root=args.root,
                accept_eula=args.accept_eula,
                fast=args.fast,
                memory=args.memory,
                commands=_parse_command_specs(args.console_commands),
                player_commands=args.player_commands,
                username=args.username,
                width=args.width,
                height=args.height,
                cameras=args.cameras,
                baseline=args.baseline,
                threshold=args.threshold,
                pixel_threshold=args.pixel_threshold,
                diff=args.diff,
                video=args.video,
                video_fps=args.fps,
                video_duration=args.duration,
                keep_open=args.keep_open,
                java=args.java,
                studio_root=args.root,
            )
        elif args.command == "ui":
            import time as _t
            import webbrowser
            from .studio import StudioServer
            server = StudioServer(root=args.root, port=args.port)
            print(json.dumps({"url": server.url, "port": server.port, "root": str(Path(args.root).resolve())}), flush=True)
            if not args.no_open:
                try:
                    webbrowser.open(server.url)
                except Exception:
                    pass
            try:
                while True:
                    _t.sleep(1)
            except KeyboardInterrupt:
                server.close()
                return
        elif args.command == "preview3d":
            from .preview3d import render_preview
            result = render_preview(args.source, out=args.out, render_png=args.render_png, studio_root=args.root)
        elif args.command == "audit":
            from .audit import audit_artifact
            targets = tuple(t.strip() for t in args.targets.split(",") if t.strip()) if args.targets else ()
            result = audit_artifact(
                args.artifact,
                targets=targets,
                family=args.family,
                version=args.version,
                mock_probe=args.mock_probe,
                accept_eula=args.accept_eula,
                cache=args.cache,
                output=args.output,
                studio_root=args.root,
            )
        elif args.command == "fuzz":
            from .fuzzer import fuzz_artifact
            result = fuzz_artifact(args.artifact, commands=args.fuzz_commands, gui_command=args.gui_command, max_payloads=args.max_payloads, output=args.output, studio_root=args.root)
        elif args.command == "init":
            from .scaffold import init_tests
            result = init_tests(args.source, out_dir=args.out_dir)
        elif args.command == "ci-init":
            from .scaffold import init_ci
            result = init_ci(args.out, targets=[t.strip() for t in args.targets.split(",") if t.strip()], artifact=args.artifact)
        elif args.command == "dev":
            from .devwatch import watch_dev
            result = watch_dev(args.watch, args.target, build_cmd=args.build_cmd, interval=args.interval, once=args.once, root=args.root, plugins=tuple(args.plugin))
        elif args.command == "profile":
            from .spark_plus import analyze_samples, detect_leaks, diff_profiles, export_flamegraph_html, health_snapshot
            if args.profile_action == "health":
                result = health_snapshot()
            elif args.profile_action == "analyze":
                result = analyze_samples(args.source, only_ticks_over_ms=args.only_ticks_over, thread_filter=args.thread, package_prefix=args.package_prefix, studio_root=args.root)
                if args.html:
                    result["html"] = export_flamegraph_html(result, args.html)
            elif args.profile_action == "diff":
                result = diff_profiles(args.before, args.after, max_regression=args.max_regression)
            else:
                snaps = json.loads(Path(args.snapshots).read_text(encoding="utf-8"))
                result = detect_leaks(snaps, min_growth_bytes=args.min_growth)
        elif args.command == "trace":
            from .trace import export_trace_html, inspect_trace
            if args.trace_action == "inspect":
                result = inspect_trace(args.zip_path)
            else:
                result = {"html": export_trace_html(args.zip_path, args.out)}
        elif args.command == "network":
            from .proxy_network import run_network_test
            backends = [
                {"name": "lobby", "family": args.backend_family, "version": args.backend_version, "plugins": args.plugin},
                {"name": "survival", "family": args.backend_family, "version": args.backend_version, "plugins": args.plugin},
            ]
            result = run_network_test(backends, proxy=args.proxy, proxy_version=args.proxy_version, forwarding=args.forwarding, cache=args.cache, output=args.output, accept_eula=args.accept_eula, fast=args.fast, studio_root=args.root)
        elif args.command == "crash-test":
            from .crash_recovery import run_crash_recovery
            result = run_crash_recovery(args.family, args.version, plugins=args.plugin, cache=args.cache, output=args.output, accept_eula=args.accept_eula, fast=args.fast, studio_root=args.root)
        elif args.command == "server":
            from . import server_ctl
            if args.server_action == "start":
                result = server_ctl.start_server(
                    name=args.name, family=args.family, version=args.version,
                    plugins=tuple(args.plugin), cache=args.cache, root=args.root,
                    accept_eula=args.accept_eula, fast=args.fast, memory=args.memory, game_port=args.port,
                )
            elif args.server_action == "status":
                result = server_ctl.server_status(args.name, root=args.root)
            elif args.server_action == "exec":
                result = server_ctl.exec_command(args.cmd, name=args.name, root=args.root)
            elif args.server_action == "logs":
                result = server_ctl.read_logs(args.name, lines=args.lines, root=args.root)
            elif args.server_action == "stop":
                result = server_ctl.stop_server(name=args.name, root=args.root)
            else:
                result = {"servers": server_ctl.list_servers(root=args.root)}
        elif args.command == "bot":
            bot_driver = Path(__file__).resolve().parents[2] / "bot-runtime" / "index.mjs"
            lab = Lab(args.root, args.java)
            try:
                bots = lab.bots(bot_driver)
                if args.bot_action == "stress":
                    result = bots.call("bot.createMany", host=args.host, port=args.port, version=args.version, prefix=args.player[:10], count=args.count)
                else:
                    bots.call("bot.create", host=args.host, port=args.port, version=args.version, name=args.player)
                    if args.bot_action == "command":
                        result = bots.call("player.command", player=args.player, command=args.bot_command or "help")
                    elif args.bot_action == "chat":
                        result = bots.call("player.chat", player=args.player, message=args.message or "hello")
                    elif args.bot_action == "inventory":
                        result = bots.call("inventory.snapshot", player=args.player)
                    elif args.bot_action == "dig":
                        result = bots.call("player.dig", player=args.player, x=args.x, y=args.y, z=args.z)
                    elif args.bot_action == "place":
                        result = bots.call("player.place", player=args.player, x=args.x, y=args.y, z=args.z)
            finally:
                lab.close()
        elif args.command == "inspect":
            result = inspect_jar(args.jar)
        elif args.command == "lint":
            from .content import lint, version_facts
            c = str(default_cache(args.cache)) if args.cache else None
            facts = None
            if args.version and c:
                try:
                    facts = version_facts(args.version, c)
                except Exception:
                    facts = None
            results = [lint(p, version=args.version, family=args.family, facts=facts) for p in args.path]
            result = results[0] if len(results) == 1 else {"passed": all(r["passed"] for r in results), "results": results}
        elif args.command == "java":
            from .jdks import provision as provision_java
            c = str(default_cache(args.cache))
            result = {"jdks": [provision_java(major, c) for major in args.major]}
        elif args.command in ("experiment", "mutate"):
            from .experiments import run_experiment, run_mutations
            result = (run_experiment if args.command == "experiment" else run_mutations)(json.loads(Path(args.plan).read_text()), args.output)
        elif args.command == "deep":
            plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
            lab = Lab(args.root, args.java)
            try:
                result = lab.deep.call(plan["action"], **plan.get("arguments", {}))
                if args.output:
                    Path(args.output).write_text(json.dumps(result, indent=2), encoding="utf-8")
            finally:
                lab.close()
        elif args.command == "workbench":
            plan = json.loads(Path(args.plan).read_text())
            lab = Lab(args.root, args.java)
            try:
                result = lab.workbench.call(plan["action"], **plan.get("arguments", {}))
                if args.output:
                    Path(args.output).write_text(json.dumps(result, indent=2))
            finally:
                lab.close()
        elif args.command == "profiler":
            import time as _t
            lab = Lab(args.root, args.java)
            try:
                if args.plan == "serve":
                    server = lab.profiler.call("server.start", port=args.port)
                    print(json.dumps(server), flush=True)
                    try:
                        while True:
                            _t.sleep(1)
                    except KeyboardInterrupt:
                        return
                plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
                result = lab.profiler.call(plan["action"], **plan.get("arguments", {}))
                if args.output:
                    Path(args.output).write_text(json.dumps(result, indent=2), encoding="utf-8")
            finally:
                lab.close()
        elif args.command == "doctor":
            from .diagnostics import doctor as run_doctor
            result = run_doctor(args.java or default_java(), args.plugin)
        elif args.command == "profiles":
            from .profiles import profiles
            result = profiles(family=args.family, game_version=args.game_version, limit=args.limit, offset=args.offset)
        elif args.command == "bisect":
            from .regression import run_bisect
            result = run_bisect(json.loads(Path(args.plan).read_text()), args.output)
        elif args.command == "gate":
            from .performance import performance_gate
            result = performance_gate(args.before, args.after, args.max_regression)
        elif args.command == "explore":
            from .explorer.run import run as run_explorer, summary
            result = run_explorer(
                args.content, args.output, known=args.known, replay=args.replay,
                on_event=lambda kind, data: print(f"  found: {data['title']}", file=sys.stderr) if kind == "explore.finding" and data["score"] >= 35 else None,
                settings={"seed": args.seed, "max_steps": args.steps, "max_seconds": args.minutes * 60, "verify_seconds": args.verify_minutes * 60},
                backend=args.backend, accept_eula=args.accept_eula, family=args.family, version=args.server_version, start=args.start,
                allow_external=args.allow_external, exclude_plugins=args.exclude_plugin, bridge=args.bridge, balance_command=args.balance_command,
                cache=args.cache, java=args.java, memory=args.memory,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2, default=str) if args.json else summary(result))
            if result.get("happened_again") or result.get("summary", {}).get("bugs"):
                sys.exit(1)
            return
        elif args.command == "spark":
            from .spark import read_profile, analyze
            result = analyze(read_profile(args.profile), args.package_prefix)
        elif args.command == "compare":
            from .performance import compare_jmh
            result = compare_jmh(args.before, args.after)
        elif args.command == "provision":
            from .provision import server, fabric_client
            c = str(default_cache(args.cache))
            version = args.version or ("latest" if args.kind == "bungeecord" else "3.4.0-SNAPSHOT" if args.kind == "velocity" else "1.21" if args.kind == "waterfall" else "1.21.4")
            result = (
                fabric_client(c, java=args.java or default_java(c), version=version)
                if args.kind == "client"
                else server(args.kind, c, version, build=args.build, allow_experimental=args.allow_experimental, **({"jar": args.jar} if args.jar else {}), **({"build_java": args.build_java} if args.build_java else {}))
            )
        elif args.command == "mcp":
            from .mcp import serve
            serve(args.root, args.java or default_java())
            return
        else:
            from .scenario import execute
            lab = Lab(args.root, args.java or default_java())
            try:
                if args.backend == "mock":
                    rjar = args.runtime_jar or str(default_dist_jar("EnsWright-MockRuntime.jar"))
                    session = lab.mock(rjar, args.plugin)
                else:
                    if not args.server_jar:
                        parser.error("--server-jar is required for paper")
                    bjar = args.bridge_jar or str(default_dist_jar("EnsWright-PaperBridge.jar"))
                    session = lab.paper(args.server_jar, bjar, args.plugin, args.accept_eula)
                plan = json.loads(Path(args.scenario).read_text())
                if args.command == "model":
                    from .model import run_session_model
                    result = run_session_model(session, plan)
                elif args.command == "soak":
                    from .soak import run_soak
                    result = run_soak(session, plan)
                else:
                    result = execute(session, plan)
                (session.directory / "scenario-result.json").write_text(json.dumps(result, indent=2))
                result["evidence"] = str(session.directory)
            finally:
                lab.close()

        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.command == "gate" and result["passed"] is None:
            sys.exit(125)
        if args.command == "bisect" and result["status"] != "identified":
            sys.exit(125)
        if isinstance(result, dict) and result.get("passed") is False:
            sys.exit(1)
    except (LabError, OSError, ValueError, KeyError, TypeError, ImportError) as exc:
        print(json.dumps(exc.as_dict() if isinstance(exc, LabError) else {"code": "LOCAL_ERROR", "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
