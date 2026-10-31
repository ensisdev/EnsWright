import argparse
import json
from pathlib import Path
import sys
from .lab import Lab
from .errors import LabError
from .discovery import inspect_jar
from .scenario import execute


def main():
    parser = argparse.ArgumentParser(prog="enslab")
    parser.add_argument("--root", default=".enslab")
    parser.add_argument("--java")
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect")
    inspect.add_argument("jar")
    commands.add_parser("mcp")
    lint_cmd = commands.add_parser("lint", help="Static checks for plugins, mods, data/resource packs, Skript, functions, YAML and JSON")
    lint_cmd.add_argument("path", nargs="+")
    lint_cmd.add_argument("--version", help="Target Minecraft version, e.g. 1.21.4 or 1.8.8")
    lint_cmd.add_argument("--family", help="Target server family; selects which mod metadata is binding")
    lint_cmd.add_argument("--cache", help="Download cache for official pack formats (Mojang server JAR)")
    java_cmd = commands.add_parser("java", help="Download a checksum-verified Eclipse Temurin JDK")
    java_cmd.add_argument("major", type=int, nargs="+")
    java_cmd.add_argument("--cache", required=True)
    workbench = commands.add_parser("workbench")
    workbench.add_argument("plan",help="JSON {action, arguments}; use catalog to list actions")
    workbench.add_argument("--output")
    profiler = commands.add_parser("profiler")
    profiler.add_argument("plan",help="JSON {action, arguments} or serve")
    profiler.add_argument("--port",type=int,default=0)
    profiler.add_argument("--output")
    deep=commands.add_parser("deep")
    deep.add_argument("plan",help="JSON {action, arguments}; use catalog for actions")
    deep.add_argument("--output")
    profiles_cmd=commands.add_parser("profiles")
    profiles_cmd.add_argument("--family")
    profiles_cmd.add_argument("--game-version")
    profiles_cmd.add_argument("--limit",type=int,default=100)
    profiles_cmd.add_argument("--offset",type=int,default=0)
    doctor = commands.add_parser("doctor")
    doctor.add_argument("--plugin",action="append",default=[])
    for name in ("experiment", "mutate", "bisect", "matrix"):
        item = commands.add_parser(name)
        item.add_argument("plan")
        item.add_argument("--output", required=True)
    spark = commands.add_parser("spark")
    spark.add_argument("profile")
    spark.add_argument("--package-prefix")
    compare = commands.add_parser("compare")
    compare.add_argument("before"); compare.add_argument("after")
    gate = commands.add_parser("gate")
    gate.add_argument("before"); gate.add_argument("after"); gate.add_argument("--max-regression",type=float,default=.05)
    provision = commands.add_parser("provision")
    provision.add_argument("kind", choices=["forge", "neoforge", "quilt", "pufferfish", "mohist", "arclight", "spongevanilla", "paper", "purpur", "leaf", "folia", "velocity", "bungeecord", "spigot", "craftbukkit", "bukkit", "waterfall", "vanilla", "fabric", "client"])
    provision.add_argument("--jar")
    provision.add_argument("--build-java")
    provision.add_argument("--build",default="latest")
    provision.add_argument("--allow-experimental",action="store_true")
    provision.add_argument("--cache", required=True)
    provision.add_argument("--version")
    for runtime_command in ("run", "model", "soak"):
        run = commands.add_parser(runtime_command)
        run.add_argument("scenario")
        run.add_argument("--backend", choices=["mock", "paper"], default="mock")
        run.add_argument("--runtime-jar")
        run.add_argument("--server-jar")
        run.add_argument("--bridge-jar")
        run.add_argument("--plugin", action="append", default=[])
        run.add_argument("--accept-eula", action="store_true")
    args = parser.parse_args()
    try:
        if args.command == "inspect":
            result = inspect_jar(args.jar)
        elif args.command == "lint":
            from .content import lint, version_facts
            facts = version_facts(args.version, args.cache) if args.version and args.cache else None
            results = [lint(p, version=args.version, family=args.family, facts=facts) for p in args.path]
            result = results[0] if len(results) == 1 else {"passed": all(r["passed"] for r in results), "results": results}
        elif args.command == "java":
            from .jdks import provision as provision_java
            result = {"jdks": [provision_java(major, args.cache) for major in args.major]}
        elif args.command in ("experiment", "mutate"):
            from .experiments import run_experiment, run_mutations
            result = (run_experiment if args.command == "experiment" else run_mutations)(json.loads(Path(args.plan).read_text()), args.output)
        elif args.command == "deep":
            plan=json.loads(Path(args.plan).read_text(encoding='utf-8'))
            lab=Lab(args.root,args.java)
            try:
                result=lab.deep.call(plan['action'],**plan.get('arguments',{}))
                if args.output:Path(args.output).write_text(json.dumps(result,indent=2),encoding='utf-8')
            finally:lab.close()
        elif args.command == "workbench":
            plan=json.loads(Path(args.plan).read_text())
            lab=Lab(args.root,args.java)
            try:
                result=lab.workbench.call(plan["action"],**plan.get("arguments",{}))
                if args.output: Path(args.output).write_text(json.dumps(result,indent=2))
            finally: lab.close()
        elif args.command == "profiler":
            import time
            lab=Lab(args.root,args.java)
            try:
                if args.plan=="serve":
                    server=lab.profiler.call("server.start",port=args.port)
                    print(json.dumps(server),flush=True)
                    try:
                        while True:time.sleep(1)
                    except KeyboardInterrupt:return
                plan=json.loads(Path(args.plan).read_text(encoding="utf-8"))
                result=lab.profiler.call(plan["action"],**plan.get("arguments",{}))
                if args.output:Path(args.output).write_text(json.dumps(result,indent=2),encoding="utf-8")
            finally:lab.close()
        elif args.command == "doctor":
            from .diagnostics import doctor
            result = doctor(args.java or Lab().java,args.plugin)
        elif args.command == "profiles":
            from .profiles import profiles
            result = profiles(family=args.family,game_version=args.game_version,limit=args.limit,offset=args.offset)
        elif args.command == "bisect":
            from .regression import run_bisect
            result = run_bisect(json.loads(Path(args.plan).read_text()),args.output)
        elif args.command == "matrix":
            from .matrix import run_matrix
            with_lab = Lab(args.root,args.java)
            try: result = run_matrix(with_lab,json.loads(Path(args.plan).read_text()),args.output)
            finally: with_lab.close()
        elif args.command == "gate":
            from .performance import performance_gate
            result = performance_gate(args.before,args.after,args.max_regression)
        elif args.command == "spark":
            from .spark import read_profile, analyze
            result = analyze(read_profile(args.profile), args.package_prefix)
        elif args.command == "compare":
            from .performance import compare_jmh
            result = compare_jmh(args.before, args.after)
        elif args.command == "provision":
            from .provision import server, fabric_client
            version=args.version or ('latest' if args.kind=='bungeecord' else '3.4.0-SNAPSHOT' if args.kind=='velocity' else '1.21' if args.kind=='waterfall' else '1.21.4')
            result = fabric_client(args.cache, java=args.java or Lab().java, version=version) if args.kind == "client" else server(args.kind,args.cache,version,build=args.build,allow_experimental=args.allow_experimental,**({"jar":args.jar} if args.jar else {}),**({"build_java":args.build_java} if args.build_java else {}))
        elif args.command == "mcp":
            from .mcp import serve
            serve(args.root, args.java)
            return
        else:
            lab = Lab(args.root, args.java)
            try:
                if args.backend == "mock":
                    if not args.runtime_jar:
                        parser.error("--runtime-jar is required for mock")
                    session = lab.mock(args.runtime_jar, args.plugin)
                else:
                    if not args.server_jar or not args.bridge_jar:
                        parser.error("--server-jar and --bridge-jar are required for Paper")
                    session = lab.paper(args.server_jar, args.bridge_jar, args.plugin, args.accept_eula)
                plan = json.loads(Path(args.scenario).read_text())
                if args.command == "model":
                    from .model import run_session_model
                    result = run_session_model(session,plan)
                elif args.command == "soak":
                    from .soak import run_soak
                    result = run_soak(session,plan)
                else:
                    result = execute(session,plan)
                (session.directory / "scenario-result.json").write_text(json.dumps(result, indent=2))
                result["evidence"] = str(session.directory)
            finally:
                lab.close()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.command == "gate" and result["passed"] is None: sys.exit(125)
        if args.command == "bisect" and result["status"] != "identified": sys.exit(125)
        if isinstance(result,dict) and result.get("passed") is False:
            sys.exit(1)
    except (LabError, OSError, ValueError, KeyError, TypeError, ImportError) as exc:
        print(json.dumps(exc.as_dict() if isinstance(exc, LabError) else {"code": "LOCAL_ERROR", "message": str(exc)}), file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
