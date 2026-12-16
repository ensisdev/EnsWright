"""Isolated build/test/benchmark experiments and mutation checks.

The coding agent supplies candidate edits; this engine validates and ranks them.
It never changes the original source tree or merges a candidate automatically.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import uuid
from .errors import LabError
from .performance import compare_jmh

EXCLUDES = {".git", ".gradle", "build", "__pycache__", ".venv", "node_modules", ".enswright", ".client-build-cache"}


def child_path(root, relative):
    if Path(relative).is_absolute(): raise ValueError("Experiment paths must be relative")
    result = (root / relative).resolve()
    if not result.is_relative_to(root.resolve()): raise ValueError("Path escapes experiment workspace")
    return result


def command(argv, cwd, log, timeout=180, env=None):
    if not isinstance(argv, list) or not argv or not all(isinstance(x, str) for x in argv):
        raise ValueError("Commands must be argument arrays")
    from .lab import OwnedProcess
    start = time.monotonic()
    owned = OwnedProcess(argv, cwd, env)
    timed_out = False
    try:
        try: code = owned.process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True; code = None
    finally:
        owned.stop()
    text = '\n'.join(owned.log)
    Path(log).write_text(text + '\n', encoding="utf-8")
    return {"argv": argv, "exit_code": code, "timeout": timed_out,
            "elapsed_seconds": time.monotonic() - start, "log": str(log)}


def apply_edits(root, edits):
    for edit in edits:
        target = child_path(root, edit["path"])
        old = target.read_text(encoding="utf-8")
        count = old.count(edit["before"])
        if not edit["before"] or count != edit.get("occurrences", 1):
            raise LabError("PATCH_MISMATCH", f"Expected text mismatch: {edit['path']}", {"found": count})
        target.write_text(old.replace(edit["before"], edit["after"]), encoding="utf-8")


def fingerprint(root, files):
    return {path: hashlib.sha256(child_path(root, path).read_bytes()).hexdigest() for path in files}


def run_experiment(plan, output):
    if plan.get("schema") != "enswright.experiment/v1": raise ValueError("Invalid experiment schema")
    source, output = Path(plan["project"]).resolve(), Path(output).resolve()
    if output.is_relative_to(source): raise ValueError("Experiment output must be outside source project")
    if output.exists() and any(output.iterdir()): raise ValueError("Use a new empty experiment directory")
    output.mkdir(parents=True, exist_ok=True)
    names = [candidate["name"] for candidate in plan.get("candidates", [])]
    if len(set(names)) != len(names) or "baseline" in names: raise ValueError("Candidate names must be unique")
    variants = [{"name": "baseline", "edits": []}, *plan.get("candidates", [])]
    edited_files = sorted({edit["path"] for candidate in variants for edit in candidate.get("edits", [])})
    original = fingerprint(source, edited_files)
    results = []
    for index, variant in enumerate(variants):
        workspace = output / f"variant-{index}"
        shutil.copytree(source, workspace, ignore=lambda _path, names: [name for name in names if name in EXCLUDES], symlinks=False)
        result = {"name": variant["name"], "workspace": str(workspace), "phases": [], "eligible": False}
        results.append(result)
        try:
            apply_edits(workspace, variant.get("edits", []))
            for phase in ("build", "test"):
                commands = plan.get(phase, [])
                if phase == "test" and not commands: raise ValueError("At least one behavior test is required")
                for number, argv in enumerate(commands):
                    measured = command(argv, workspace, output / f"{index}-{phase}-{number}.log", plan.get("timeout_seconds", 180))
                    result["phases"].append({"phase": phase, **measured})
                    if measured["timeout"] or measured["exit_code"] != 0:
                        raise LabError("PHASE_FAILED", f"{phase} failed")
            if "benchmark" in plan:
                spec = plan["benchmark"]
                benchmark = command(spec["argv"], workspace, output / f"{index}-benchmark.log", plan.get("benchmark_timeout_seconds", 300))
                result["phases"].append({"phase": "benchmark", **benchmark})
                if benchmark["timeout"] or benchmark["exit_code"] != 0: raise LabError("PHASE_FAILED", "Benchmark failed")
                artifact = child_path(workspace, spec["result"])
                if not artifact.is_file(): raise LabError("MISSING_RESULT", str(artifact))
                target = output / f"{index}-jmh.json"; shutil.copy2(artifact, target)
                result["jmh"] = str(target)
            result["eligible"] = True
        except (LabError, ValueError, OSError) as error:
            result["error"] = error.as_dict() if isinstance(error, LabError) else {"code": "EXPERIMENT_ERROR", "message": str(error)}
        if index == 0 and not result["eligible"]: break
    baseline = results[0]
    for candidate in results[1:]:
        candidate["selection"] = "rejected"
        if not candidate["eligible"]: continue
        if "jmh" not in candidate:
            candidate["selection"] = "behavior-tests-passed-performance-unmeasured"; continue
        comparison = compare_jmh(baseline["jmh"], candidate["jmh"], plan.get("max_regression", .05))
        candidate["comparison"] = comparison
        statuses = [row["status"] for row in comparison["results"]]
        if statuses and all(status in ("improved", "within-budget") for status in statuses) and "improved" in statuses:
            candidate["selection"] = "measured-improvement"
        elif "regression" not in statuses:
            candidate["selection"] = "inconclusive"
    report = {"schema": "enswright.experiment-result/v1", "variants": results, "source_unchanged": fingerprint(source, edited_files) == original,
        "accepted": [row["name"] for row in results[1:] if row.get("selection") == "measured-improvement"],
        "limits": ["Candidate edits are supplied by the coding agent; no embedded LLM", "Validation is limited to supplied behavior tests",
                   "No candidate is merged into original source", "Benchmarks require equivalent environment and JMH settings"]}
    (output / "experiment.json").write_text(json.dumps(report, indent=2))
    return report


def run_mutations(plan, output):
    """Explicit mutation patches; distinguishes survivors, build errors and timeouts."""
    source, output = Path(plan["project"]).resolve(), Path(output).resolve()
    if output.is_relative_to(source): raise ValueError("Mutation output must be outside project")
    results = []
    for index, mutation in enumerate([{"name": "baseline", "edits": []}, *plan["mutants"]]):
        directory = output / f"mutation-{index}"
        directory.mkdir(parents=True, exist_ok=False)
        workspace = directory / "source"
        shutil.copytree(source, workspace, ignore=lambda _path, names: [name for name in names if name in EXCLUDES])
        result = {"name": mutation["name"]}; results.append(result)
        try:
            apply_edits(workspace, mutation["edits"])
            for number, argv in enumerate(plan.get("build", [])):
                build = command(argv, workspace, directory / f"build-{number}.log", plan.get("timeout_seconds", 180))
                if build["timeout"] or build["exit_code"] != 0: raise LabError("INVALID_MUTANT", "Mutant did not build")
            tested = command(plan["test"], workspace, directory / "test.log", plan.get("timeout_seconds", 180))
            result["test"] = tested
            result["status"] = "timeout" if tested["timeout"] else "survived" if tested["exit_code"] == 0 else "killed"
        except (LabError, OSError, ValueError) as exc:
            result["status"] = "invalid"; result["error"] = str(exc)
        if index == 0:
            result["status"] = "passed" if result["status"] == "survived" else "baseline-failed"
            if result["status"] != "passed": break
    eligible = [row for row in results[1:] if row["status"] in ("killed", "survived")]
    report = {"schema": "enswright.mutations/v1", "results": results,
        "score": sum(row["status"] == "killed" for row in eligible) / len(eligible) if eligible else None,
        "limits": ["Explicit source mutations, not full PIT/Kotlin compiler-aware mutation coverage", "Invalid and timed-out mutants do not count as killed"]}
    output.mkdir(parents=True, exist_ok=True)
    (output / "mutations.json").write_text(json.dumps(report, indent=2))
    return report
