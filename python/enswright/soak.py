"""Bounded workload/snapshot loops, trends and explicit budgets; no leak verdict."""
import json
import math
from pathlib import Path
import time
from .model import select
from .scenario import execute
from .errors import LabError


def analyze_samples(samples, budgets=None, warmup=0):
    if not isinstance(warmup,int) or warmup < 0: raise ValueError("Invalid warmup")
    selected = samples[warmup:]
    if len(selected) < 2: raise ValueError("Need at least two post-warmup samples")
    keys = selected[0]["values"].keys()
    if not keys: raise ValueError("No measurements")
    times = [float(row["seconds"]) for row in selected]
    if any(not math.isfinite(t) for t in times) or any(b <= a for a,b in zip(times,times[1:])):
        raise ValueError("Sample times must be finite and strictly increasing")
    mean_x = sum(times)/len(times); variance = sum((x-mean_x)**2 for x in times)
    metrics = {}
    for key in keys:
        values = [float(row["values"][key]) for row in selected]
        if any(not math.isfinite(v) for v in values): raise ValueError("Non-finite measurement")
        mean_y = sum(values)/len(values)
        slope = sum((x-mean_x)*(y-mean_y) for x,y in zip(times,values))/variance
        metrics[key] = {"first": values[0], "last": values[-1], "min":min(values), "max":max(values),
            "delta":values[-1]-values[0], "slope_per_second":slope, "samples":len(values)}
    checks = []
    for key, budget in (budgets or {}).items():
        if key not in metrics: raise ValueError(f"Unmeasured budget: {key}")
        for kind, limit in budget.items():
            if kind not in ("max", "delta", "slope_per_second") or not math.isfinite(float(limit)):
                raise ValueError("Budget needs finite max, delta or slope_per_second")
            actual = metrics[key][kind]
            checks.append({"metric":key,"kind":kind,"limit":limit,"actual":actual,"passed":actual<=float(limit)})
    return {"schema":"enswright.soak-result/v1", "passed":all(c["passed"] for c in checks) if checks else None,
        "metrics":metrics,"checks":checks,"warmup_samples":warmup,
        "limits":["Trend is not proof of a memory leak; heap usage includes garbage before collection", "No forced GC, heap dominator analysis or automatic reference ownership inference", "Unspecified budgets are ungraded"]}


def run_soak(session, plan):
    if plan.get("schema") != "enswright.soak/v1": raise ValueError("Expected enswright.soak/v1")
    count, interval = plan.get("samples",100), plan.get("interval_seconds",1)
    warmup = plan.get("warmup_samples",0)
    if not isinstance(count,int) or not 2 <= count <= 10000 or not 0 <= interval <= 60: raise ValueError("Invalid soak bounds")
    if not isinstance(warmup,int) or not 0 <= warmup <= count-2: raise ValueError("Need two post-warmup samples")
    max_seconds = plan.get("max_seconds",3600)
    if not 0 < max_seconds <= 86400: raise ValueError("max_seconds must be 0..86400")
    probes = plan.get("probes", {"heap":{"method":"metrics","path":"heapUsedBytes"},
        "threads":{"method":"metrics","path":"threadCount"}, "tasks":{"method":"discover","path":"tasks","count":True}})
    if plan.get("setup"):
        setup = execute(session,plan["setup"])
        if not setup["passed"]: raise LabError("SETUP_FAILED","Soak setup failed",setup)
    started, samples = time.monotonic(), []
    path = session.directory / "soak-samples.jsonl"
    if path.exists(): raise ValueError("Use a fresh session for a soak run")
    for index in range(count):
        if time.monotonic()-started >= max_seconds: break
        if plan.get("workload"):
            tested = execute(session,plan["workload"])
            if not tested["passed"]: raise LabError("WORKLOAD_FAILED","Soak workload failed",tested)
        cache, values = {}, {}
        for name, probe in probes.items():
            key = json.dumps([probe["method"],probe.get("params",{})],sort_keys=True)
            if key not in cache: cache[key] = session.call(probe["method"], **probe.get("params",{}))
            value = select(cache[key],probe.get("path",""))
            values[name] = len(value) if probe.get("count") else float(value)
        row = {"index":index,"seconds":time.monotonic()-started,"values":values}; samples.append(row)
        with path.open("a") as stream: stream.write(json.dumps(row)+"\n")
        if index+1 < count: time.sleep(min(interval,max(0,max_seconds-(time.monotonic()-started))))
    if len(samples)-warmup >= 2:
        report = analyze_samples(samples,plan.get("budgets"),warmup)
    else:
        report = {"schema":"enswright.soak-result/v1", "passed":False, "metrics":{}, "checks":[],
                  "reason":"insufficient-post-warmup-samples", "warmup_samples":warmup}
    report.update(completed_samples=len(samples), requested_samples=count, complete=len(samples)==count, samples_path=str(path))
    if len(samples)<count: report["passed"] = False
    (session.directory/"soak.json").write_text(json.dumps(report,indent=2)); return report
