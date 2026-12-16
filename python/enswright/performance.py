"""Budget comparisons. Scores are contextual and never certify correctness."""
import json
import math
from pathlib import Path
from .errors import LabError


def compare_jmh(before_path, after_path, max_regression=.05):
    if not math.isfinite(max_regression) or max_regression < 0: raise ValueError("Invalid regression budget")
    def load(path):
        values = {}
        for row in json.loads(Path(path).read_text()):
            key = (row["benchmark"], tuple(sorted(row.get("params", {}).items())), row["mode"], row["primaryMetric"]["scoreUnit"])
            if key in values:
                raise LabError("AMBIGUOUS_BENCHMARK", "Duplicate benchmark key")
            values[key] = row["primaryMetric"]
        return values
    before, after = load(before_path), load(after_path)
    results = []
    for key in sorted(before.keys() | after.keys()):
        if key not in before or key not in after:
            results.append({"benchmark": key[0], "params": dict(key[1]), "status": "missing-counterpart"})
            continue
        a, b = before[key], after[key]
        if not math.isfinite(a["score"]) or not math.isfinite(b["score"]) or a["score"] <= 0 or b["score"] <= 0:
            raise LabError("INVALID_MEASUREMENT", "Scores must be positive")
        throughput = key[2] == "thrpt"
        change = b["score"] / a["score"] - 1
        regression = -change if throughput else change
        def interval(metric):
            low, high = metric.get("scoreConfidence", [float("nan"), float("nan")])
            low, high = float(low), float(high)
            return (low, high) if math.isfinite(low) and math.isfinite(high) else None
        ai, bi = interval(a), interval(b)
        overlap = not ai or not bi or max(ai[0], bi[0]) <= min(ai[1], bi[1])
        status = "inconclusive" if overlap else "regression" if regression > max_regression else "improved" if regression < -max_regression else "within-budget"
        results.append({"benchmark": key[0], "params": dict(key[1]), "unit": key[3], "before": a["score"],
            "after": b["score"], "relativeChange": change, "status": status})
    return {"results": results, "note": "Compare on the same hardware/JDK/settings. Confidence overlap uses a conservative heuristic, not a paired significance test."}


def budget_score(measurements, budgets):
    results = {}
    for name, limit in budgets.items():
        actual = measurements.get(name)
        if actual is None:
            results[name] = {"status": "unmeasured", "score": None}
            continue
        if limit <= 0 or actual < 0 or not math.isfinite(actual):
            raise ValueError("Budgets must be positive and measurements finite/nonnegative")
        results[name] = {"value": actual, "budget": limit, "passed": actual <= limit,
                         "score": round(100 * min(1, limit / actual), 1) if actual else 100}
    return {"metrics": results, "scope": "budget compliance only; no global optimization grade"}


def performance_gate(before, after, max_regression=.05):
    report = compare_jmh(before, after, max_regression)
    statuses = [row["status"] for row in report["results"]]
    passed = False if "regression" in statuses else True if statuses and all(s in ("improved", "within-budget") for s in statuses) else None
    return {"schema":"enswright.performance-gate/v1", "passed":passed,
        "status":"pass" if passed is True else "regression" if passed is False else "inconclusive", **report}
