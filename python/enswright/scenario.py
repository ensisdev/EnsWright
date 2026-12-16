"""Declarative interaction sequences with explicit assertions and evidence."""
import json
import time
import math
from concurrent.futures import ThreadPoolExecutor
from .errors import LabError
from .fuzz import check_rule


def resolve(value, variables):
    if isinstance(value, str) and value.startswith("$"):
        segments = value[1:].split(".")
        current = variables[segments[0]]
        for segment in segments[1:]:
            current = current[int(segment)] if isinstance(current, list) else current[segment]
        return current
    if isinstance(value, dict):
        return {k: resolve(v, variables) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, variables) for v in value]
    return value


def execute(session, scenario, targets=None):
    if scenario.get("schema") != "enswright.scenario/v1":
        raise LabError("INVALID_SCENARIO", "Expected enswright.scenario/v1")
    targets = {**(targets or {}), "server": session}
    if not scenario.get("steps"): raise LabError("INVALID_SCENARIO", "Scenario must have steps")
    for target in targets.values():
        target.scenario = scenario.get("name", "scenario")
        target.call("scenario.begin", name=target.scenario)
    variables, results = {}, []
    for index, step in enumerate(scenario.get("steps", [])):
        try:
            params = resolve(step.get("params", {}), variables)
            target = targets[step.get("target", "server")]
            if "sleep" in step:
                seconds=step["sleep"]
                if not isinstance(seconds,(int,float)) or not math.isfinite(seconds) or not 0<=seconds<=60:raise ValueError("Sleep must be 0..60 seconds")
                time.sleep(seconds);result={"slept_seconds":seconds}
            elif "assert" in step:
                spec = step["assert"]
                actual = resolve(spec["actual"], variables)
                if "equals" in spec:
                    passed = actual == resolve(spec["equals"], variables)
                elif "contains" in spec:
                    passed = resolve(spec["contains"], variables) in actual
                else:
                    raise LabError("INVALID_SCENARIO", "Assertion needs equals or contains")
                if not passed:
                    raise LabError("ASSERTION_FAILED", f"Step {index}: assertion failed", {"actual": actual, "assert": spec})
                result = {"passed": True}
            elif "wait" in step:
                spec = step["wait"]
                deadline = time.monotonic() + min(300, spec.get("timeout", 10))
                while True:
                    result = target.call(spec["method"], **resolve(spec.get("params", {}), variables))
                    if check_rule(spec["until"], result, []): break
                    if time.monotonic() >= deadline: raise LabError("WAIT_TIMEOUT", f"Step {index}", result)
                    time.sleep(max(.01, min(1, spec.get("interval", .1))))
            elif "repeat" in step:
                spec = step["repeat"]
                count = spec["count"]
                if not isinstance(count, int) or not 0 <= count <= 1000: raise ValueError("Repeat count must be 0..1000")
                result = []
                for _ in range(count):
                    nested = execute(target, {"schema": "enswright.scenario/v1", "name": scenario.get("name", "scenario"), "steps": spec["steps"]}, targets)
                    result.append(nested)
                    if not nested["passed"]: raise LabError("NESTED_FAILURE", "Repeat failed", nested)
            elif "parallel" in step:
                branches = step["parallel"]
                if not isinstance(branches, list) or not 1 <= len(branches) <= 16: raise ValueError("Parallel branches must be 1..16")
                with ThreadPoolExecutor(max_workers=len(branches)) as pool:
                    result = list(pool.map(lambda steps: execute(target, {"schema": "enswright.scenario/v1", "name": scenario.get("name", "scenario"), "steps": steps}, targets), branches))
                if not all(row["passed"] for row in result): raise LabError("NESTED_FAILURE", "Parallel branch failed", result)
            else:
                try:
                    result = target.call(step["method"], **params)
                except LabError as exc:
                    if step.get("expect_error") != exc.code: raise
                    result = {"expected_error": exc.as_dict()}
                else:
                    if "expect_error" in step: raise LabError("ASSERTION_FAILED", "Expected an error but operation succeeded")
            if "save" in step:
                variables[step["save"]] = result
            results.append({"step": index, "ok": True, "result": result})
        except (LabError, KeyError, IndexError, TypeError, ValueError) as exc:
            error = exc.as_dict() if isinstance(exc, LabError) else {"code": "INVALID_SCENARIO", "message": str(exc)}
            results.append({"step": index, "ok": False, "error": error})
            return {"name": session.scenario, "passed": False, "steps": results}
    return {"name": session.scenario, "passed": True, "steps": results}
