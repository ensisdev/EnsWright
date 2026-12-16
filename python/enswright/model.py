"""Exact ledger oracles for stateful tests. No eval and no inferred business rules."""
from decimal import Decimal, InvalidOperation, localcontext
import json
from pathlib import Path
import random
from .errors import LabError
from .scenario import execute


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, str, Decimal)):
        raise ValueError("Ledger values must be integers or exact decimal strings (no floats)")
    try: result = Decimal(value)
    except InvalidOperation as exc: raise ValueError("Invalid ledger number") from exc
    if not result.is_finite() or len(result.as_tuple().digits) > 100 or abs(result.as_tuple().exponent) > 100:
        raise ValueError("Ledger number must be finite and bounded")
    return result


def select(value, path=""):
    for key in path.split(".") if path else []:
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def observe(session, probes):
    with localcontext() as context:
        context.prec = 512
        return _observe(session, probes)


def _observe(session, probes):
    state = {}
    for name, probe in probes.items():
        value = select(session.call(probe["method"], **probe.get("params", {})), probe.get("path", ""))
        if "sum" in probe:
            spec = probe["sum"]
            value = sum((number(select(row, spec.get("path", "amount"))) for row in value
                if all(select(row, key) == expected for key, expected in spec.get("where", {}).items())), Decimal(0))
        state[name] = number(value)
    return state


def run_model(snapshot, perform, actions, **options):
    with localcontext() as context:
        context.prec = 512
        return _run_model(snapshot, perform, actions, **options)


def _run_model(snapshot, perform, actions, *, seed=0, steps=None, bounds=None, initial=None, invariants=None, replay=None, output=None):
    """SDK callbacks allow real clients, multiple bots, DB/Vault adapters and disconnects.

    Each action declares expected deltas for observed quantities, including sinks.
    The callback must return only after the action/transaction has settled.
    """
    if not actions or len(actions) > 1000: raise ValueError("Provide 1..1000 actions")
    if len({a["name"] for a in actions}) != len(actions): raise ValueError("Action names must be unique")
    if steps is not None and (not isinstance(steps, int) or not 1 <= steps <= 10000): raise ValueError("steps must be 1..10000")
    observed = {k: number(v) for k, v in snapshot().items()}
    if not 1 <= len(observed) <= 256: raise ValueError("Need 1..256 observations")
    expected = {k: number(v) for k, v in (observed if initial is None else initial).items()}
    if observed.keys() != expected.keys(): raise ValueError("Initial state and probe keys differ")
    for action in actions:
        if set(action.get("delta", {})) - expected.keys(): raise ValueError("Delta refers to an unobserved quantity")
        for value in action.get("delta", {}).values(): number(value)
    bounds = bounds or {}
    if set(bounds) - expected.keys(): raise ValueError("Bounds refer to an unobserved quantity")
    conservation = []
    for rule in invariants or []:
        terms = rule["terms"]
        if not terms or set(terms)-expected.keys(): raise ValueError("Invariant terms require observed quantities")
        coefficients = {k:number(v) for k,v in terms.items()}
        total = number(rule["equals"]) if "equals" in rule else sum((observed[k]*v for k,v in coefficients.items()), Decimal(0))
        conservation.append((rule["name"],coefficients,total))
    rng = random.Random(seed)
    if replay is not None:
        if not isinstance(replay,list) or not 1<=len(replay)<=10000: raise ValueError("Replay needs 1..10000 action names")
        by_name = {a["name"]:a for a in actions}
        if any(name not in by_name for name in replay): raise ValueError("Unknown replay action")
        sequence = [by_name[name] for name in replay]
    else:
        sequence = [rng.choice(actions) for _ in range(steps)] if steps else list(actions)
    trace = []
    def violations(actual):
        if actual.keys() != expected.keys(): raise ValueError("Snapshot keys changed")
        failures = [{"quantity": k, "expected": str(expected[k]), "actual": str(v), "rule": "state"}
                    for k, v in actual.items() if v != expected[k]]
        for k, limits in bounds.items():
            for op, limit in limits.items():
                if op not in ("min", "max"): raise ValueError("Bounds need min/max")
                if (op == "min" and actual[k] < number(limit)) or (op == "max" and actual[k] > number(limit)):
                    failures.append({"quantity": k, "rule": op, "limit": str(limit), "actual": str(actual[k])})
        for name, terms, total in conservation:
            actual_total = sum((actual[k]*v for k,v in terms.items()),Decimal(0))
            if actual_total != total:
                failures.append({"rule":"conservation","name":name,"expected":str(total),"actual":str(actual_total)})
        return failures
    failure = violations(observed)
    for index, action in enumerate(sequence):
        if failure: break
        result = perform(action)
        if isinstance(result, dict) and result.get("passed") is False:
            raise LabError("ACTION_FAILED", "Action scenario failed; no ledger bug inferred", result)
        for key, delta in action.get("delta", {}).items(): expected[key] += number(delta)
        observed = {k: number(v) for k, v in snapshot().items()}
        failure = violations(observed)
        trace.append({"step": index, "action": action["name"], "delta": action.get("delta", {}),
                      "expected": {k: str(v) for k,v in expected.items()}, "actual": {k: str(v) for k,v in observed.items()}})
    report = {"schema": "enswright.model-result/v1", "passed": not failure, "seed": seed,
        "trace": trace, "failure": failure, "replay": [row["action"] for row in trace],
        "limits": ["Oracle covers only declared observations and expected deltas", "Sequential checkpoints require settled transactions; concurrent actions belong inside one action scenario", "Replay requires the same clean fixture and initial state"]}
    if output: Path(output).write_text(json.dumps(report, indent=2, default=str))
    return report


def run_session_model(session, plan, targets=None):
    if plan.get("schema") != "enswright.model/v1": raise ValueError("Expected enswright.model/v1")
    if plan.get("setup"):
        result = execute(session, plan["setup"], targets)
        if not result["passed"]: raise LabError("SETUP_FAILED", "Model setup failed", result)
    return run_model(lambda: observe(session, plan["probes"]),
        lambda action: execute(session, action["scenario"], targets), plan["actions"],
        seed=plan.get("seed", 0), steps=plan.get("steps"), bounds=plan.get("bounds"), initial=plan.get("initial"), invariants=plan.get("invariants"), replay=plan.get("replay"),
        output=session.directory / "model.json")
