"""Small MCP stdio server. It exposes the same SDK, with session lifetime ownership."""
import json
import sys
from .lab import Lab
from .discovery import inspect_jar
from .errors import LabError


def serve(root, java):
    lab = Lab(root, java)
    tools = [
        {"name": "enslab_inspect", "description": "Inspect a local JAR without running it", "inputSchema": {
            "type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
        {"name": "enslab_start", "description": "Start an owned mock or Paper session", "inputSchema": {
            "type": "object", "properties": {"backend": {"enum": ["mock", "paper", "method", "bots"]},
            "options": {"type": "object"}}, "required": ["backend", "options"]}},
        {"name": "enslab_call", "description": "Execute an operation; first query capabilities. Unsupported means unsupported.",
         "inputSchema": {"type": "object", "properties": {"session": {"type": "string"},
             "method": {"type": "string"}, "params": {"type": "object"}}, "required": ["session", "method"]}},
        {"name": "enslab_client", "description": "Launch a preconfigured Fabric client with EnsLab client mod; returns child session id", "inputSchema": {
            "type": "object", "properties": {"session": {"type": "string"}, "argv": {"type": "array", "items": {"type": "string"}},
                "cwd": {"type": "string"}}, "required": ["session", "argv"]}},
        {"name": "enslab_report", "description": "Collect server/client evidence and persist JSON/HTML", "inputSchema": {
            "type": "object", "properties": {"session": {"type": "string"}}, "required": ["session"]}},
        {"name": "enslab_stop", "description": "Save evidence and stop owned processes", "inputSchema": {
            "type": "object", "properties": {"session": {"type": "string"}}, "required": ["session"]}}
    ]
    for name, description, properties, required in [
        ("enslab_profiler", "Optimization workspace: import spark/JFR, inspect typed metrics, live triggers, comparisons, notes and local UI; query catalog first", {"action":{"type":"string"},"arguments":{"type":"object"}}, ["action"]),
        ("enslab_deep", "Persistent parallel tests, matrix planning, research agent leases, evidence and independent reproductions; query catalog", {"action":{"type":"string"},"arguments":{"type":"object"}}, ["action"]),
        ("enslab_workbench", "Execution research tools: query catalog for discovery, recording, experiments, faults, heap, resource audits and evidence", {"action":{"type":"string"},"arguments":{"type":"object"}}, ["action"]),
        ("enslab_profiles", "List paged runtime profiles with exact acceptance and provider availability", {"family":{"type":"string"},"game_version":{"type":"string"},"limit":{"type":"integer"},"offset":{"type":"integer"}}, []),
        ("enslab_model", "Stateful ledger oracle with exact expected deltas; explicit observations required", {"session":{"type":"string"},"plan":{"type":"object"},"targets":{"type":"object"}}, ["session","plan"]),
        ("enslab_matrix", "Run plugin combinations in separate mock/Paper JVMs", {"plan":{"type":"object"},"output":{"type":"string"}}, ["plan","output"]),
        ("enslab_bisect", "Find a first-parent regression in exported Git snapshots; no checkout", {"plan":{"type":"object"},"output":{"type":"string"}}, ["plan","output"]),
        ("enslab_soak", "Run bounded repeated workloads, record trends and explicit budgets", {"session":{"type":"string"},"plan":{"type":"object"}}, ["session","plan"]),
        ("enslab_visual_matrix", "Isolated Fabric GUI/language/resource-pack variants and baseline comparison", {"session":{"type":"string"},"plan":{"type":"object"},"output":{"type":"string"}}, ["session","plan","output"]),
        ("enslab_gate", "Statistical JMH regression gate; inconclusive evidence stays ungraded", {"before":{"type":"string"},"after":{"type":"string"},"max_regression":{"type":"number"}}, ["before","after"]),
        ("enslab_scenario", "Run assertions, waits, repeats and multi-session interactions", {"session": {"type": "string"}, "scenario": {"type": "object"}, "targets": {"type": "object"}}, ["session", "scenario"]),
        ("enslab_fuzz", "Generate seeded method inputs and shrink a counterexample; requires an explicit oracle and a declared state-independent target", {"session": {"type": "string"}, "spec": {"type": "object"}}, ["session", "spec"]),
        ("enslab_experiment", "Build and test candidate edits in isolated source copies, compare JMH evidence, never merge", {"plan": {"type": "object"}, "output": {"type": "string"}}, ["plan", "output"]),
        ("enslab_mutations", "Evaluate explicit mutation patches against behavior tests", {"plan": {"type": "object"}, "output": {"type": "string"}}, ["plan", "output"]),
        ("enslab_spark", "Read a local canonical spark JSON or binary/gzip sparkprofile and rank sampled hotspots", {"path": {"type": "string"}, "package_prefix": {"type": "string"}}, ["path"]),
        ("enslab_provision", "Resolve version-pinned Paper/Purpur/Folia/Velocity/Waterfall/Vanilla/Fabric artifacts or prepare a Fabric client; runtime prepare/start is in enslab_profiler", {"kind": {"enum": ["paper", "purpur", "leaf", "folia", "velocity", "bungeecord", "spigot", "craftbukkit", "bukkit", "waterfall", "vanilla", "fabric", "client"]}, "options": {"type": "object"}}, ["kind", "options"]),
        ("enslab_explore", "Explore occupied menu slots in fresh mock sessions with explicit limits", {"runtime_jar": {"type": "string"}, "plugins": {"type": "array"}, "commands": {"type": "array"}, "max_states": {"type": "integer"}}, ["runtime_jar", "plugins", "commands"]),
        ("enslab_visual", "Compare PNG screenshots with explicit masks and thresholds (Pillow optional extra)", {"expected": {"type": "string"}, "actual": {"type": "string"}, "options": {"type": "object"}}, ["expected", "actual"]),
        ("enslab_http_fixture", "Start a local HTTP dependency fixture with delays, status failures and disconnects; owned until MCP exits", {"responses": {"type": "array", "items": {"type": "object"}}}, ["responses"]),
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
                        "serverInfo": {"name": "EnsLab", "version": "0.9.0"}}
                elif method == "ping":
                    result = {}
                elif method == "tools/list":
                    result = {"tools": tools}
                elif method == "tools/call":
                    name = request["params"]["name"]
                    args = request["params"].get("arguments", {})
                    try:
                        if name == "enslab_inspect":
                            value = inspect_jar(args["path"])
                        elif name == "enslab_start":
                            if args["backend"] not in ("mock", "paper", "method", "bots"):
                                raise LabError("INVALID_ARGUMENT", "Unknown backend")
                            session = getattr(lab, args["backend"])(**args["options"])
                            value = {"session": session.id, "capabilities": session.capabilities()}
                        elif name == "enslab_client":
                            parent = lab.sessions[args["session"]]
                            client = parent.launch_client(args["argv"], args.get("cwd"))
                            lab.sessions[client.id] = client
                            value = {"session": client.id, "capabilities": client.capabilities()}
                        elif name == "enslab_profiler":
                            value=lab.profiler.call(args["action"],**args.get("arguments",{}))
                        elif name == "enslab_deep":
                            value = lab.deep.call(args["action"], **args.get("arguments", {}))
                        elif name == "enslab_workbench":
                            value = lab.workbench.call(args["action"],**args.get("arguments",{}))
                        elif name == "enslab_profiles":
                            from .profiles import profiles
                            value = profiles(**args)
                        elif name == "enslab_model":
                            from .model import run_session_model
                            value = run_session_model(lab.sessions[args["session"]], args["plan"], {key:lab.sessions[ident] for key,ident in args.get("targets",{}).items()})
                        elif name == "enslab_matrix":
                            from .matrix import run_matrix
                            value = run_matrix(lab,args["plan"],args["output"])
                        elif name == "enslab_bisect":
                            from .regression import run_bisect
                            value = run_bisect(args["plan"],args["output"])
                        elif name == "enslab_soak":
                            from .soak import run_soak
                            value = run_soak(lab.sessions[args["session"]],args["plan"])
                        elif name == "enslab_visual_matrix":
                            from .visual_matrix import run_visual_matrix
                            value = run_visual_matrix(lab.sessions[args["session"]],args["plan"],args["output"])
                        elif name == "enslab_gate":
                            from .performance import performance_gate
                            value = performance_gate(args["before"],args["after"],args.get("max_regression",.05))
                        elif name == "enslab_scenario":
                            from .scenario import execute
                            value = execute(lab.sessions[args["session"]], args["scenario"], {key: lab.sessions[ident] for key, ident in args.get("targets", {}).items()})
                        elif name == "enslab_fuzz":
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
                        elif name in ("enslab_experiment", "enslab_mutations"):
                            from .experiments import run_experiment, run_mutations
                            value = (run_experiment if name == "enslab_experiment" else run_mutations)(args["plan"], args["output"])
                        elif name == "enslab_spark":
                            from .spark import analyze, read_profile
                            value = analyze(read_profile(args["path"]), args.get("package_prefix"))
                        elif name == "enslab_provision":
                            from .provision import server, fabric_client
                            if args["kind"]=="client":value=fabric_client(**args["options"])
                            else:value=server(args["kind"],**args["options"])
                        elif name == "enslab_explore":
                            from .explore import explore_menus
                            value = explore_menus(lambda: lab.mock(args["runtime_jar"], args["plugins"]), "EnsLabExplorer", args["commands"], max_states=args.get("max_states", 20))
                        elif name == "enslab_visual":
                            from .visual import compare_images
                            value = compare_images(args["expected"], args["actual"], **args.get("options", {}))
                        elif name == "enslab_http_fixture":
                            fixture = lab.http_fixture(args["responses"])
                            value = {"url": fixture.url, "lifetime": "until Lab/MCP shutdown"}
                        elif name in ("enslab_call", "enslab_report", "enslab_stop"):
                            session = lab.sessions[args["session"]]
                            if name == "enslab_call":
                                value = session.call(args["method"], **args.get("params", {}))
                            elif name == "enslab_report":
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
