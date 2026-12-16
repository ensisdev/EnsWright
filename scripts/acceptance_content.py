"""Real boot acceptance across server families and Minecraft versions with plugins, mods, data packs and Skript.

  python scripts/acceptance_content.py --cache .enslab-downloads --output ../acceptance-run [--only paper-1.21.4,...]

Every row prepares a fresh server, loads its content, proves it loaded and stops it. Results go to <output>/summary.json.
Running this accepts the Minecraft EULA for the local test servers it creates.
"""
import argparse, json, sys, time, traceback, urllib.parse, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
from enswright import jdks  # noqa: E402
from enswright.content_runtime import smoke  # noqa: E402
from enswright.content import parse_version, version_facts  # noqa: E402
from enswright.provision import get_json, fetch  # noqa: E402

SKRIPT = ('command /labping:\n\texecutable by: console\n\ttrigger:\n\t\tsend "lab-skript-pong" to console\n\n'
          'on load:\n\tsend "lab-skript-loaded" to console\n')


def datapack(directory, version, cache):
    """A function data pack laid out for the target version (plural folders before 1.21, singular after)."""
    facts = version_facts(version, cache)
    singular = parse_version(version) >= (1, 21)
    path = directory / f"lab_datapack_{version.replace('.', '_')}.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("pack.mcmeta", json.dumps({"pack": {"pack_format": facts["data_pack"], "description": "EnsWright acceptance"}}))
        z.writestr(f"data/lab/{'function' if singular else 'functions'}/hello.mcfunction", "say lab-datapack-ok\n")
    return path


def modrinth(slug, version, loader, cache):
    query = f"https://api.modrinth.com/v2/project/{slug}/version?game_versions={urllib.parse.quote(json.dumps([version]))}&loaders={urllib.parse.quote(json.dumps([loader]))}"
    listed = get_json(query)
    if not listed:
        raise ValueError(f"{slug} has no {loader} build for {version}")
    file = next((f for f in listed[0]["files"] if f["primary"]), listed[0]["files"][0])
    return fetch(file["url"], Path(cache) / "acceptance" / version / loader / file["filename"], file["hashes"]["sha512"], "sha512")


# family, version, plugin slugs (Modrinth, loader), mod slugs (Modrinth, loader), datapack?, skript?, extra prepare options
ROWS = [
    ("paper", "1.21.4", [("chunky", "paper")], [], True, True, {}),
    ("paper", "1.8.8", [("luckperms", "bukkit")], [], False, False, {}),
    ("paper", "1.12.2", [("luckperms", "bukkit")], [], False, False, {}),
    ("paper", "1.16.5", [("luckperms", "bukkit")], [], True, False, {"java_major": 16}),
    # Negative control: Chunky 1.3.38 is listed for 1.16.5 but compiled for Java 17; the server must reject it.
    ("paper", "1.16.5", [("chunky", "paper")], [], False, False, {"expect": "fail", "key": "paper-1.16.5-java17-plugin"}),
    ("paper", "1.20.4", [("chunky", "paper")], [], True, True, {}),
    ("purpur", "1.21.4", [("chunky", "paper")], [], True, False, {}),
    ("pufferfish", "1.20.4", [("chunky", "paper")], [], False, False, {}),
    ("folia", "1.21.4", [("chunky", "folia")], [], False, False, {"allow_experimental": True}),
    ("paper", "26.3", [], [], True, True, {}),
    ("vanilla", "26.3", [], [], True, False, {}),
    ("vanilla", "1.13.2", [], [], True, False, {}),
    ("fabric", "1.21.4", [], [("fabric-api", "fabric"), ("ferrite-core", "fabric")], True, False, {}),
    ("fabric", "26.3", [], [("fabric-api", "fabric")], False, False, {}),
    ("quilt", "1.20.1", [], [("qsl", "quilt")], False, False, {}),
    ("forge", "1.20.1", [], [("ferrite-core", "forge")], True, False, {}),
    ("forge", "1.12.2", [], [], False, False, {}),
    ("forge", "1.8.9", [], [], False, False, {}),
    ("neoforge", "1.21.4", [], [("ferrite-core", "neoforge")], True, False, {}),
    ("neoforge", "26.3", [], [], False, False, {}),
    ("mohist", "1.20.1", [("chunky", "paper")], [("ferrite-core", "forge")], False, False, {}),
    ("arclight", "1.21.1", [("chunky", "paper")], [], False, False, {"loader": "neoforge"}),
    ("spongevanilla", "1.21.4", [], [], False, False, {}),
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--only", default="")
    parser.add_argument("--memory", default="1G", help="Server heap; keep low on memory-constrained machines")
    args = parser.parse_args()
    cache, out = Path(args.cache).resolve(), Path(args.output).resolve()
    out.mkdir(parents=True, exist_ok=True)
    java = jdks.runtimes(cache, (8, 16, 17, 21, 25))
    only = {x for x in args.only.split(",") if x}
    summary_path = out / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {}
    for family, version, plugin_specs, mod_specs, with_pack, with_skript, extra in ROWS:
        extra = dict(extra)
        key = extra.pop("key", f"{family}-{version}")
        expect_fail = extra.pop("expect", None) == "fail"
        java_major = extra.pop("java_major", None)
        if only and key not in only:
            continue
        print(f"== {key}", flush=True)
        started = time.monotonic()
        try:
            content = out / "content" / key
            content.mkdir(parents=True, exist_ok=True)
            plugins = [modrinth(s, version, l, cache) for s, l in plugin_specs]
            mods = [modrinth(s, version, l, cache) for s, l in mod_specs]
            packs = [datapack(content, version, cache)] if with_pack else []
            scripts = []
            if with_skript:
                (content / "lab.sk").write_text(SKRIPT, encoding="utf-8")
                scripts = [content / "lab.sk"]
            commands = []
            if with_pack:
                commands.append({"command": "function lab:hello", "expect": "lab-datapack-ok"})
            if with_skript:
                commands.append({"command": "labping", "expect": "lab-skript-pong"})
            run_dir = out / "runs" / f"{key}-{int(time.time())}"
            report = smoke(family, version, cache, run_dir, accept_eula=True, plugins=plugins, mods=mods, datapacks=packs,
                           scripts=scripts, commands=commands, java_runtimes=java, server_options={"max-players": 20},
                           memory=args.memory, java=java[str(java_major)] if java_major else None, **extra)
            attributed = [p for p in report["problems"] if p["attributed_to"]]
            # A negative control passes only when the tool detects the failure and pins it on the right content.
            verdict = (not report["passed"] and bool(attributed)) if expect_fail else report["passed"]
            summary[key] = {"passed": verdict, "expected": "fail" if expect_fail else "pass", "build": report.get("build"),
                            "startup_seconds": report.get("startup_seconds"), "attributed": [p["line"][:200] for p in attributed[:3]],
                            "checks": [(c["name"], c["passed"]) for c in report["checks"]], "skript": report.get("skript"),
                            "lint_errors": sum(len(l["errors"]) for l in report["lint"]), "report": str(run_dir / "smoke-report.json")}
        except Exception as error:
            summary[key] = {"passed": False, "error": f"{type(error).__name__}: {error}", "trace": traceback.format_exc()[-1500:]}
        summary[key]["seconds"] = round(time.monotonic() - started, 1)
        print(f"   {'PASS' if summary[key]['passed'] else 'FAIL'} {summary[key].get('error', '')[:300]} "
              f"{[c for c in summary[key].get('checks', []) if not c[1]]}", flush=True)
        summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    passed = sum(1 for v in summary.values() if v["passed"])
    print(f"\n{passed}/{len(summary)} rows passed · {summary_path}")


if __name__ == "__main__":
    main()
