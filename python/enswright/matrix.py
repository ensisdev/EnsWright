"""Independent JVMs for plugin interactions; controller timings are not JMH."""
import itertools
import json
from pathlib import Path
import time
from .errors import LabError
from .scenario import execute
from .discovery import inspect_jar


def plugin_sets(plugins, *, base=(), mode="pairs", limit=64):
    if mode not in ("pairs", "all"): raise ValueError("mode must be pairs or all")
    if not 1 <= limit <= 256 or len(plugins) > 20: raise ValueError("Matrix exceeds bounds")
    if set(base) - plugins.keys(): raise ValueError("Unknown base plugin")
    optional = [name for name in plugins if name not in base]
    sizes = range(len(optional) + 1) if mode == "all" else range(min(2, len(optional)) + 1)
    rows = []
    for size in sizes:
        for combination in itertools.combinations(optional, size):
            selected, visiting = [], set()
            def include(name):
                if name in visiting: raise ValueError("Plugin dependency cycle")
                if name in selected: return
                if name not in plugins: raise ValueError(f"Unknown dependency: {name}")
                visiting.add(name)
                for dependency in plugins[name].get("requires", []): include(dependency)
                visiting.remove(name); selected.append(name)
            for name in (*base, *combination): include(name)
            # Dependents must load after requirements; declaration order is retained.
            if not any(set(row) == set(selected) for row in rows): rows.append(selected)
            if len(rows) > limit: raise ValueError("Too many combinations; reduce plugins or increase explicit limit")
    return rows


def run_matrix(lab, plan, output):
    if plan.get("schema") != "enswright.matrix/v1": raise ValueError("Expected enswright.matrix/v1")
    backend = plan.get("backend", "mock")
    if backend not in ("mock", "paper"): raise ValueError("Matrix backend must be mock or paper")
    repetitions = plan.get("repetitions", 1)
    if not isinstance(repetitions, int) or not 1 <= repetitions <= 20: raise ValueError("repetitions must be 1..20")
    options = dict(plan["options"])
    if "plugins" in options: raise ValueError("Declare plugins in matrix registry")
    registry = plan["plugins"]
    combinations = plugin_sets(registry, base=plan.get("base", []), mode=plan.get("mode", "pairs"), limit=plan.get("limit",64))
    hashes = {name: inspect_jar(spec["path"])["sha256"] for name, spec in registry.items()}
    output = Path(output).resolve(); output.mkdir(parents=True, exist_ok=True)
    if (output / "matrix.json").exists(): raise ValueError("Use a fresh matrix output")
    rows = []
    for combination in combinations:
        for repeat in range(repetitions):
            row = {"plugins": combination, "repeat": repeat, "passed": False}; rows.append(row)
            start = time.monotonic()
            session = None
            try:
                session = getattr(lab, backend)(plugins=[registry[name]["path"] for name in combination], **options)
                row["session"] = str(session.directory)
                row["scenario"] = execute(session, plan["scenario"])
                row["metrics"] = session.call("metrics")
                row["passed"] = row["scenario"]["passed"]
            except (LabError, OSError, ValueError) as exc:
                row["error"] = exc.as_dict() if isinstance(exc,LabError) else {"message":str(exc)}
            finally:
                if session: session.close()
            row["controller_seconds_including_start_stop"] = time.monotonic() - start
            (output / "matrix-progress.json").write_text(json.dumps(rows, indent=2))
    report = {"schema":"enswright.matrix-result/v1", "passed":all(row["passed"] for row in rows), "results":rows,
        "plugin_sha256":hashes, "backend":backend,
        "limits":["Scenario-specific compatibility; no universal plugin compatibility claim", "Controller times include JVM startup/shutdown and are not plugin benchmarks", "Declared dependency closure; auto-discovery does not install external plugins"]}
    (output / "matrix.json").write_text(json.dumps(report,indent=2)); return report
