"""Seeded property experiments with bounded counterexample shrinking."""
from __future__ import annotations
import json
import random
from pathlib import Path
from .errors import LabError, CapabilityError


def generate(domain, rng, case_index):
    kind = domain["type"]
    if kind == "int":
        low, high = domain.get("min", -1000), domain.get("max", 1000)
        if not isinstance(low, int) or not isinstance(high, int) or low > high:
            raise ValueError("Invalid integer domain")
        edges = list(dict.fromkeys(v for v in (low, high, 0, 1, -1) if low <= v <= high))
        return edges[case_index] if case_index < len(edges) else rng.randint(low, high)
    if kind == "bool": return bool(case_index % 2) if case_index < 2 else bool(rng.getrandbits(1))
    if kind in ("string", "list"):
        low, high = domain.get("min_size", 0), domain.get("max_size", 100)
        if not 0 <= low <= high <= 10000: raise ValueError("Invalid collection size domain")
        size = (low if case_index == 0 else high) if case_index < 2 else rng.randint(low, high)
        if kind == "string":
            alphabet = domain.get("alphabet", "abcABC012 _-éçğ")
            if not alphabet: raise ValueError("Empty alphabet")
            return ''.join(rng.choice(alphabet) for _ in range(size))
        return [generate(domain["items"], rng, i + case_index) for i in range(size)]
    if kind == "choice":
        choices = domain["values"]
        if not choices: raise ValueError("Empty choice domain")
        return choices[case_index % len(choices)] if case_index < len(choices) else rng.choice(choices)
    raise ValueError("Unknown domain: " + kind)


def smaller(value, domain):
    if domain["type"] == "int":
        low, high = domain.get("min", -1000), domain.get("max", 1000)
        targets = [0, 1 if value > 0 else -1, int(value / 2), value - (1 if value > 0 else -1)]
        return list(dict.fromkeys(v for v in targets if low <= v <= high and abs(v) < abs(value)))
    if domain["type"] in ("list", "string"):
        low = domain.get("min_size", 0)
        return [value[:size] for size in sorted(set([low, max(low, len(value) // 2), len(value) - 1])) if low <= size < len(value)]
    return []


def run_properties(invoke, domains, check, *, seed=0, cases=100, shrink_budget=100, output=None):
    """invoke(arguments) and check(result, arguments) are explicit user/agent fixtures.

    This function cannot infer a correct oracle from arbitrary bytecode.
    Exceptions are counterexamples except infrastructure/unsupported failures.
    """
    if not 1 <= cases <= 10000 or not 0 <= shrink_budget <= 10000: raise ValueError("Invalid experiment bounds")
    def units(domain, depth=0):
        if depth > 4: raise ValueError("Domain nesting exceeds four levels")
        kind = domain["type"]
        if kind == "list": return max(1, domain.get("max_size", 100)) * units(domain["items"], depth + 1)
        if kind == "string": return max(1, domain.get("max_size", 100))
        return 1
    if cases * sum(units(domain) for domain in domains) > 1_000_000:
        raise ValueError("Input budget exceeds one million scalar/character units")
    rng, records, calls = random.Random(seed), [], 0
    def evaluate(arguments):
        nonlocal calls
        calls += 1
        try:
            value = invoke(arguments)
        except CapabilityError:
            raise
        except LabError as exc:
            if exc.code in ("TRANSPORT_FAILURE", "PROCESS_EXITED", "SESSION_BROKEN", "SESSION_CLOSED", "MAIN_THREAD_TIMEOUT"):
                raise
            return {"passed": False, "error": exc.as_dict(), "failure_kind": "exception:" + exc.code}
        except Exception as exc:
            return {"passed": False, "error": {"code": type(exc).__name__, "message": str(exc)}, "failure_kind": "exception:" + type(exc).__name__}
        try: passed = bool(check(value, arguments))
        except Exception as exc: raise LabError("INVALID_ORACLE", "Property checker failed: " + str(exc)) from exc
        return {"passed": passed, "value": value, "failure_kind": None if passed else "property"}
    failure = None
    for index in range(cases):
        arguments = [generate(domain, rng, index) for domain in domains]
        evaluation = evaluate(arguments)
        records.append({"index": index, "arguments": arguments, **evaluation})
        if not evaluation["passed"]:
            minimal, minimal_result = list(arguments), evaluation
            attempts, changed = 0, True
            while changed and attempts < shrink_budget:
                changed = False
                for param, domain in enumerate(domains):
                    for candidate in smaller(minimal[param], domain):
                        if attempts >= shrink_budget: break
                        proposal = list(minimal); proposal[param] = candidate
                        result = evaluate(proposal); attempts += 1
                        if not result["passed"] and result["failure_kind"] == evaluation["failure_kind"]:
                            minimal, minimal_result, changed = proposal, result, True
                            break
                    if changed: break
            failure = {"original": arguments, "minimal": minimal, "evaluation": minimal_result,
                       "shrink_attempts": attempts, "minimality": "bounded heuristic; not globally minimal"}
            break
    report = {"schema": "enswright.property/v1", "seed": seed, "requested_cases": cases,
        "executed_cases": len(records), "invocations": calls, "passed": failure is None,
        "failure": failure, "cases": records}
    if output: Path(output).write_text(json.dumps(report, indent=2, ensure_ascii=False))
    return report


def check_rule(rule, value, arguments):
    """Small declarative oracle language; no eval or arbitrary expressions."""
    if "path" in rule:
        for part in rule["path"].split("."):
            value = value[int(part)] if isinstance(value, list) else value[part]
    operation = rule["op"]
    expected = arguments[rule["argument"]] if "argument" in rule else rule.get("value")
    if operation == "equals": return value == expected
    if operation == "not_equals": return value != expected
    if operation == "gte": return value >= expected
    if operation == "lte": return value <= expected
    if operation == "contains": return expected in value
    if operation == "not_null": return value is not None
    raise ValueError("Unknown property operation: " + operation)
