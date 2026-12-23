"""Small MCP stdio server. It exposes the same SDK, with session lifetime ownership."""
import json
from pathlib import Path
import sys
from .lab import Lab
from .discovery import inspect_jar
from .errors import LabError


def serve(root, java):
    lab = Lab(root, java)
    tools = [
        {"name": "enswright_inspect", "description": "Inspect a local JAR without running it", "inputSchema": {
            "type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
        {"name": "enswright_start", "description": "Start an owned mock or Paper session", "inputSchema": {
            "type": "object", "properties": {"backend": {"enum": ["mock", "paper", "method", "bots"]},
            "options": {"type": "object"}}, "required": ["backend", "options"]}},
        {"name": "enswright_call", "description": "Execute an operation; first query capabilities. Unsupported means unsupported.",
         "inputSchema": {"type": "object", "properties": {"session": {"type": "string"},
             "method": {"type": "string"}, "params": {"type": "object"}}, "required": ["session", "method"]}},
        {"name": "enswright_client", "description": "Launch a preconfigured Fabric client with EnsWright client mod; returns child session id", "inputSchema": {
            "type": "object", "properties": {"session": {"type": "string"}, "argv": {"type": "array", "items": {"type": "string"}},
                "cwd": {"type": "string"}}, "required": ["session", "argv"]}},
        {"name": "enswright_report", "description": "Collect server/client evidence and persist JSON/HTML", "inputSchema": {
            "type": "object", "properties": {"session": {"type": "string"}}, "required": ["session"]}},
        {"name": "enswright_stop", "description": "Save evidence and stop owned processes", "inputSchema": {
            "type": "object", "properties": {"session": {"type": "string"}}, "required": ["session"]}}
    ]
    for name, description, properties, required in [
        ("enswright_profiler", "Optimization workspace: import spark/JFR, inspect typed metrics, live triggers, comparisons, notes and local UI; query catalog first", {"action":{"type":"string"},"arguments":{"type":"object"}}, ["action"]),
        ("enswright_deep", "Persistent parallel tests, matrix planning, research agent leases, evidence and independent reproductions; query catalog", {"action":{"type":"string"},"arguments":{"type":"object"}}, ["action"]),
        ("enswright_workbench", "Execution research tools: query catalog for discovery, recording, experiments, faults, heap, resource audits and evidence", {"action":{"type":"string"},"arguments":{"type":"object"}}, ["action"]),
        ("enswright_profiles", "List paged runtime profiles with exact acceptance and provider availability", {"family":{"type":"string"},"game_version":{"type":"string"},"limit":{"type":"integer"},"offset":{"type":"integer"}}, []),
        ("enswright_model", "Stateful ledger oracle with exact expected deltas; explicit observations required", {"session":{"type":"string"},"plan":{"type":"object"},"targets":{"type":"object"}}, ["session","plan"]),
        ("enswright_matrix", "Run plugin combinations in separate mock/Paper JVMs", {"plan":{"type":"object"},"output":{"type":"string"}}, ["plan","output"]),
        ("enswright_bisect", "Find a first-parent regression in exported Git snapshots; no checkout", {"plan":{"type":"object"},"output":{"type":"string"}}, ["plan","output"]),
        ("enswright_soak", "Run bounded repeated workloads, record trends and explicit budgets", {"session":{"type":"string"},"plan":{"type":"object"}}, ["session","plan"]),
        ("enswright_visual_matrix", "Isolated Fabric GUI/language/resource-pack variants and baseline comparison", {"session":{"type":"string"},"plan":{"type":"object"},"output":{"type":"string"}}, ["session","plan","output"]),
        ("enswright_gate", "Statistical JMH regression gate; inconclusive evidence stays ungraded", {"before":{"type":"string"},"after":{"type":"string"},"max_regression":{"type":"number"}}, ["before","after"]),
        ("enswright_scenario", "Run assertions, waits, repeats and multi-session interactions", {"session": {"type": "string"}, "scenario": {"type": "object"}, "targets": {"type": "object"}}, ["session", "scenario"]),
        ("enswright_fuzz", "Generate seeded method inputs and shrink a counterexample; requires an explicit oracle and a declared state-independent target", {"session": {"type": "string"}, "spec": {"type": "object"}}, ["session", "spec"]),
        ("enswright_experiment", "Build and test candidate edits in isolated source copies, compare JMH evidence, never merge", {"plan": {"type": "object"}, "output": {"type": "string"}}, ["plan", "output"]),
        ("enswright_mutations", "Evaluate explicit mutation patches against behavior tests", {"plan": {"type": "object"}, "output": {"type": "string"}}, ["plan", "output"]),
        ("enswright_spark", "Read a local canonical spark JSON or binary/gzip sparkprofile and rank sampled hotspots", {"path": {"type": "string"}, "package_prefix": {"type": "string"}}, ["path"]),
        ("enswright_provision", "Resolve version-pinned server artifacts (Paper family, proxies, Vanilla, Fabric, Forge, NeoForge, Quilt, hybrids, Sponge) or prepare a Fabric client; runtime prepare/start is in enswright_profiler", {"kind": {"enum": ["forge", "neoforge", "quilt", "pufferfish", "mohist", "arclight", "spongevanilla", "paper", "purpur", "leaf", "folia", "velocity", "bungeecord", "spigot", "craftbukkit", "bukkit", "waterfall", "vanilla", "fabric", "client"]}, "options": {"type": "object"}}, ["kind", "options"]),
        ("enswright_explore", "Explore occupied menu slots in fresh mock sessions with explicit limits", {"runtime_jar": {"type": "string"}, "plugins": {"type": "array"}, "commands": {"type": "array"}, "max_states": {"type": "integer"}}, ["runtime_jar", "plugins", "commands"]),
        ("enswright_explore_server", "Let bots try commands, menus, items and places on a whole server folder (copied, never changed), plugin or mod JARs, data packs or Skript scripts; report crashes, console errors, lag, runaway growth, player harm and wealth from nothing with the shortest repeatable steps. Without accept_eula only the mock (plugins) and data pack model run. An empty list is not proof of a bug-free server", {"paths": {"type": "array", "items": {"type": "string"}}, "output": {"type": "string"}, "accept_eula": {"type": "boolean"}, "backend": {"enum": ["auto", "mock", "datapack", "server"]}, "family": {"type": "string"}, "version": {"type": "string"}, "known": {"type": "string"}, "replay": {"type": "string"}, "settings": {"type": "object"}, "options": {"type": "object"}}, ["paths"]),
        ("enswright_visual", "Compare PNG screenshots with explicit masks and thresholds (Pillow optional extra)", {"expected": {"type": "string"}, "actual": {"type": "string"}, "options": {"type": "object"}}, ["expected", "actual"]),
        ("enswright_http_fixture", "Start a local HTTP dependency fixture with delays, status failures and disconnects; owned until MCP exits", {"responses": {"type": "array", "items": {"type": "object"}}}, ["responses"]),
        ("enswright_lint", "Static checks for a plugin/mod JAR, data or resource pack, Skript script, .mcfunction, YAML or JSON against an optional target version and server family", {"path": {"type": "string"}, "version": {"type": "string"}, "family": {"type": "string"}, "cache": {"type": "string"}}, ["path"]),
        ("enswright_smoke", "Boot a real server of any family/version with plugins, mods, data packs, Skript scripts and config files; verify they loaded, run console commands with expected output, then stop. Accepts the Minecraft EULA for that local server only when accept_eula is true", {"family": {"type": "string"}, "version": {"type": "string"}, "cache": {"type": "string"}, "output": {"type": "string"}, "accept_eula": {"type": "boolean"}, "fast": {"type": "boolean"}, "options": {"type": "object"}}, ["family", "version", "accept_eula"]),
        ("enswright_matrix", "Run smoke across multiple family:version targets (e.g. paper:1.8.8, paper:1.21.4, folia:1.21.4) in parallel or serial", {"targets": {"type": "array", "items": {"type": "string"}}, "plugins": {"type": "array", "items": {"type": "string"}}, "commands": {"type": "array"}, "cache": {"type": "string"}, "output": {"type": "string"}, "accept_eula": {"type": "boolean"}, "fast": {"type": "boolean"}, "parallel": {"type": "integer"}}, ["targets", "accept_eula"]),
        ("enswright_preview3d", "Parse & render 3D models or Block Display commands (.mcfunction / JSON / .bbmodel / raw summon) into multi-angle PNGs, interactive HTML, and geometry anomaly reports", {"source": {"type": "string"}, "out": {"type": "string"}, "render_png": {"type": "boolean"}}, ["source"]),
        ("enswright_audit", "Run pre-release security, descriptor/bytecode safety, Folia compatibility, and MockRuntime permission probe audit on a plugin/mod JAR", {"artifact": {"type": "string"}, "targets": {"type": "array", "items": {"type": "string"}}, "version": {"type": "string"}, "family": {"type": "string"}, "mock_probe": {"type": "boolean"}, "accept_eula": {"type": "boolean"}, "cache": {"type": "string"}, "output": {"type": "string"}}, ["artifact"]),
        ("enswright_guide", "Return complete EnsWright CLI, Python DSL, 23 server families, 3D preview and MCP usage guide", {}, []),
        ("enswright_fuzz_plugin", "Fuzz a plugin JAR commands & GUI dupe strategies in fast MockRuntime", {"artifact": {"type": "string"}, "commands": {"type": "array", "items": {"type": "string"}}, "gui_command": {"type": "string"}, "max_payloads": {"type": "integer"}}, ["artifact"]),
        ("enswright_init", "Generate Playwright-style EnsWright tests from plugin JAR or directory", {"source": {"type": "string"}, "out_dir": {"type": "string"}}, ["source"]),
        ("enswright_profile", "Run Spark+ analysis (health, tick spikes, blocking I/O guard, leak detection, diff)", {"action": {"enum": ["health", "analyze", "diff", "leak"]}, "source": {"type": "string"}, "after": {"type": "string"}, "only_ticks_over_ms": {"type": "number"}}, ["action"]),
        ("enswright_trace", "Inspect a recorded EnsWright Trace ZIP archive", {"zip_path": {"type": "string"}}, ["zip_path"]),
        ("enswright_network", "Boot and verify a multi-server Velocity/BungeeCord + backend proxy network", {"proxy": {"type": "string"}, "proxy_version": {"type": "string"}, "accept_eula": {"type": "boolean"}, "cache": {"type": "string"}}, ["accept_eula"]),
        ("enswright_java", "Download checksum-verified Eclipse Temurin JDKs (8, 11, 16, 17, 21, 25) for running old and new server versions", {"majors": {"type": "array", "items": {"type": "integer"}}, "cache": {"type": "string"}}, ["majors", "cache"]),
    ]:
        tools.append({"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties, "required": required}})
    try:
        for line in sys.stdin:
            request = None
            try:
                request = json.loads(line)
                method = request["method"]
                if "id" not in request:
                    continue
                if method == "initialize":
                    result = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                        "serverInfo": {"name": "EnsWright", "version": "1.0.0"}}
                elif method == "ping":
                    result = {}
                elif method == "tools/list":
                    result = {"tools": tools}
                elif method == "tools/call":
                    name = request["params"]["name"]
                    args = request["params"].get("arguments", {})
                    try:
                        if name == "enswright_inspect":
                            value = inspect_jar(args["path"])
                        elif name == "enswright_start":
                            if args["backend"] not in ("mock", "paper", "method", "bots"):
                                raise LabError("INVALID_ARGUMENT", "Unknown backend")
                            session = getattr(lab, args["backend"])(**args["options"])
                            value = {"session": session.id, "capabilities": session.capabilities()}
                        elif name == "enswright_client":
                            parent = lab.sessions[args["session"]]
                            client = parent.launch_client(args["argv"], args.get("cwd"))
                            lab.sessions[client.id] = client
                            value = {"session": client.id, "capabilities": client.capabilities()}
                        elif name == "enswright_profiler":
                            value=lab.profiler.call(args["action"],**args.get("arguments",{}))
                        elif name == "enswright_deep":
                            value = lab.deep.call(args["action"], **args.get("arguments", {}))
                        elif name == "enswright_workbench":
                            value = lab.workbench.call(args["action"],**args.get("arguments",{}))
                        elif name == "enswright_profiles":
                            from .profiles import profiles
                            value = profiles(**args)
                        elif name == "enswright_model":
                            from .model import run_session_model
                            value = run_session_model(lab.sessions[args["session"]], args["plan"], {key:lab.sessions[ident] for key,ident in args.get("targets",{}).items()})
                        elif name == "enswright_matrix":
                            from .matrix import run_matrix
                            value = run_matrix(lab,args["plan"],args["output"])
                        elif name == "enswright_bisect":
                            from .regression import run_bisect
                            value = run_bisect(args["plan"],args["output"])
                        elif name == "enswright_soak":
                            from .soak import run_soak
                            value = run_soak(lab.sessions[args["session"]],args["plan"])
                        elif name == "enswright_visual_matrix":
                            from .visual_matrix import run_visual_matrix
                            value = run_visual_matrix(lab.sessions[args["session"]],args["plan"],args["output"])
                        elif name == "enswright_gate":
                            from .performance import performance_gate
                            value = performance_gate(args["before"],args["after"],args.get("max_regression",.05))
                        elif name == "enswright_scenario":
                            from .scenario import execute
                            value = execute(lab.sessions[args["session"]], args["scenario"], {key: lab.sessions[ident] for key, ident in args.get("targets", {}).items()})
                        elif name == "enswright_fuzz":
                            from .fuzz import run_properties, check_rule
                            session = lab.sessions[args["session"]]
                            spec = args["spec"]
                            if session.backend != "method" or spec.get("state_independent") is not True:
                                raise LabError("FIXTURE_REQUIRED", "This adapter needs a method session and state_independent=true; use SDK for stateful fixtures")
                            if not spec.get("rules") or len(spec["domains"]) != len(spec["parameterTypes"]):
                                raise ValueError("Provide nonempty rules and one domain per parameter")
                            target = {"class": spec["class"], "method": spec["method"], "parameterTypes": spec["parameterTypes"]}
                            value = run_properties(lambda values: session.call("method.invoke", **target, arguments=values), spec["domains"],
                                lambda result, values: all(check_rule(rule, result, values) for rule in spec["rules"]), seed=spec.get("seed", 0), cases=spec.get("cases", 100),
                                output=session.directory / "properties.json")
                        elif name in ("enswright_experiment", "enswright_mutations"):
                            from .experiments import run_experiment, run_mutations
                            value = (run_experiment if name == "enswright_experiment" else run_mutations)(args["plan"], args["output"])
                        elif name == "enswright_spark":
                            from .spark import analyze, read_profile
                            value = analyze(read_profile(args["path"]), args.get("package_prefix"))
                        elif name == "enswright_provision":
                            from .provision import server, fabric_client
                            if args["kind"]=="client":value=fabric_client(**args["options"])
                            else:value=server(args["kind"],**args["options"])
                        elif name == "enswright_explore":
                            from .explore import explore_menus
                            value = explore_menus(lambda: lab.mock(args["runtime_jar"], args["plugins"]), "EnsWrightExplorer", args["commands"], max_states=args.get("max_states", 20))
                        elif name == "enswright_explore_server":
                            from .explorer.run import run as run_explorer
                            where = {k: args[k] for k in ("accept_eula", "backend", "family", "version") if k in args}
                            value = run_explorer(args["paths"], args.get("output"), known=args.get("known"), replay=args.get("replay"),
                                                 settings=args.get("settings"), **where, **args.get("options", {}))
                        elif name == "enswright_visual":
                            from .visual import compare_images
                            value = compare_images(args["expected"], args["actual"], **args.get("options", {}))
                        elif name == "enswright_lint":
                            from .content import lint
                            value = lint(args["path"], version=args.get("version"), family=args.get("family"), cache=args.get("cache"))
                        elif name == "enswright_smoke":
                            from .content_runtime import smoke
                            from .fastboot import default_cache
                            from .jdks import runtimes as jdk_runtimes
                            c = str(default_cache(args.get("cache")))
                            options = dict(args.get("options", {}))
                            options.setdefault("java_runtimes", jdk_runtimes(c))
                            value = smoke(args["family"], args["version"], c, args.get("output"), accept_eula=args["accept_eula"] is True, fast=args.get("fast", True), studio_root=root, **options)
                        elif name == "enswright_matrix":
                            from .content_runtime import matrix_smoke
                            value = matrix_smoke(
                                args["targets"],
                                plugins=args.get("plugins", ()),
                                commands=args.get("commands", ()),
                                cache=args.get("cache"),
                                output=args.get("output", str(Path(root) / "matrix")),
                                accept_eula=args.get("accept_eula") is True,
                                fast=args.get("fast", True),
                                parallel=args.get("parallel", 1),
                                studio_root=root,
                            )
                        elif name == "enswright_preview3d":
                            from .preview3d import render_preview
                            value = render_preview(args["source"], out=args.get("out", str(Path(root) / "preview3d")), render_png=args.get("render_png", True), studio_root=root)
                        elif name == "enswright_audit":
                            from .audit import audit_artifact
                            value = audit_artifact(
                                args["artifact"],
                                targets=tuple(args.get("targets") or ()),
                                version=args.get("version", "1.21.4"),
                                family=args.get("family", "paper"),
                                mock_probe=args.get("mock_probe", True),
                                accept_eula=args.get("accept_eula") is True,
                                cache=args.get("cache"),
                                output=args.get("output"),
                                studio_root=root,
                            )
                        elif name == "enswright_guide":
                            from .cli import guide_payload
                            value = guide_payload()
                        elif name == "enswright_fuzz_plugin":
                            from .fuzzer import fuzz_artifact
                            value = fuzz_artifact(args["artifact"], commands=args.get("commands", ()), gui_command=args.get("gui_command"), max_payloads=args.get("max_payloads", 10), studio_root=root)
                        elif name == "enswright_init":
                            from .scaffold import init_tests
                            value = init_tests(args["source"], out_dir=args.get("out_dir", "tests"))
                        elif name == "enswright_profile":
                            from .spark_plus import analyze_samples, detect_leaks, diff_profiles, health_snapshot
                            act = args["action"]
                            if act == "health":
                                value = health_snapshot()
                            elif act == "analyze":
                                value = analyze_samples(args["source"], only_ticks_over_ms=args.get("only_ticks_over_ms"), studio_root=root)
                            elif act == "diff":
                                value = diff_profiles(args["source"], args["after"])
                            else:
                                value = detect_leaks(json.loads(Path(args["source"]).read_text(encoding="utf-8")))
                        elif name == "enswright_trace":
                            from .trace import inspect_trace
                            value = inspect_trace(args["zip_path"])
                        elif name == "enswright_network":
                            from .proxy_network import run_network_test
                            value = run_network_test(proxy=args.get("proxy", "velocity"), proxy_version=args.get("proxy_version", "3.4.0-SNAPSHOT"), cache=args.get("cache"), accept_eula=args.get("accept_eula") is True, studio_root=root)
                        elif name == "enswright_java":
                            from .jdks import provision as provision_java
                            value = {"jdks": [provision_java(int(m), args["cache"]) for m in args["majors"]]}
                        elif name == "enswright_http_fixture":
                            fixture = lab.http_fixture(args["responses"])
                            value = {"url": fixture.url, "lifetime": "until Lab/MCP shutdown"}
                        elif name in ("enswright_call", "enswright_report", "enswright_stop"):
                            session = lab.sessions[args["session"]]
                            if name == "enswright_call":
                                value = session.call(args["method"], **args.get("params", {}))
                            elif name == "enswright_report":
                                value = session.report()
                            else:
                                session.close()
                                value = {"closed": True}
                        else:
                            raise LabError("UNKNOWN_TOOL", name)
                        result = {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}], "isError": False}
                    except (LabError, OSError, ValueError, KeyError, TypeError, ImportError) as exc:
                        error = exc.as_dict() if isinstance(exc, LabError) else {"code": "INVALID_ARGUMENT", "message": str(exc)}
                        result = {"content": [{"type": "text", "text": json.dumps(error)}], "isError": True}
                else:
                    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "error": {"code": -32601, "message": "Method not found"}}), flush=True)
                    continue
                print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
            except (ValueError, KeyError, TypeError) as exc:
                print(json.dumps({"jsonrpc": "2.0", "id": request.get("id") if isinstance(request, dict) else None,
                    "error": {"code": -32600, "message": str(exc)}}), flush=True)
    finally:
        lab.close()
