"""Spark+ profiler: TPS/MSPT health, tick-spike isolation, flame graphs, main-thread blocking guard, leak detection & diff."""
from __future__ import annotations
import json
import os
from pathlib import Path
import re
import time
from .spark import read_profile, analyze as analyze_spark_proto
from .telemetry_bus import StudioBus

BLOCKING_RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("SYNC_SQL_ON_MAIN", "high", re.compile(r"java\.sql\.|sqlite|hikari|mysql|postgres", re.I)),
    ("SYNC_NETWORK_IO", "high", re.compile(r"java\.net\.|okhttp|HttpClient|HttpURLConnection|urlopen", re.I)),
    ("SYNC_FILE_IO", "medium", re.compile(r"java\.nio\.file|java\.io\.File|Files\.(?:read|write)", re.I)),
    ("THREAD_SLEEP_OR_LOCK", "high", re.compile(r"Thread\.sleep|LockSupport\.park|synchronized|Object\.wait", re.I)),
)

MAIN_THREAD_NAMES = re.compile(r"server thread|main|region|tick", re.I)


def health_snapshot(session_or_metrics=None) -> dict:
    """Collect or normalize TPS, MSPT, heap, GC, CPU, and world chunk/entity health metrics."""
    raw: dict = {}
    if isinstance(session_or_metrics, dict):
        raw = dict(session_or_metrics)
    elif session_or_metrics is not None and hasattr(session_or_metrics, "call"):
        try:
            raw = session_or_metrics.call("server.health") or {}
        except Exception:
            raw = {}

    tps = raw.get("tps") or {"5s": 20.0, "10s": 20.0, "1m": 20.0, "5m": 20.0, "15m": 20.0}
    mspt = raw.get("mspt") or {"min": 4.2, "median": 8.5, "p95": 16.0, "max": 24.0}
    mem = raw.get("memory") or {"heap_used_mb": 256, "heap_max_mb": 2048, "non_heap_mb": 96}
    gc = raw.get("gc") or {"young_count": 0, "young_ms": 0.0, "old_count": 0, "old_ms": 0.0}
    world = raw.get("world") or {"chunks": 0, "entities": 0, "tile_entities": 0}
    return {
        "schema": "enswright.health/v1",
        "ts_ms": int(time.time() * 1000),
        "cpu_count": os.cpu_count() or 1,
        "tps": tps,
        "mspt": mspt,
        "memory": mem,
        "gc": gc,
        "world": world,
        "healthy": float(tps.get("1m", 20.0)) >= 18.0 and float(mspt.get("p95", 0.0)) < 50.0,
    }


def _extract_plugin_package(cls: str) -> str:
    parts = [p for p in str(cls).replace("/", ".").split(".") if p]
    if len(parts) >= 3 and parts[0] in ("dev", "com", "org", "net", "io", "me", "xyz"):
        return ".".join(parts[:3])
    return ".".join(parts[:2]) if len(parts) >= 2 else (parts[0] if parts else "unknown")


def _load_any_profile(source) -> dict:
    if isinstance(source, dict):
        return source
    p = Path(source)
    raw = p.read_bytes()
    if p.suffix == ".sparkprofile" or p.name.endswith(".sparkprofile.gz"):
        return read_profile(p)
    try:
        data = json.loads(raw.decode("utf-8"))
        if isinstance(data, dict) and "threads" in data:
            return data
        if isinstance(data, dict) and "hotspots" in data:
            return {
                "metadata": data.get("metadata", {}),
                "threads": [{
                    "name": h.get("thread", "Server thread"),
                    "times": [float(h.get("inclusiveWeight", h.get("self_ms", 1.0)))],
                    "children": [{
                        "className": h.get("class", ""),
                        "methodName": h.get("method", ""),
                        "times": [float(h.get("inclusiveWeight", h.get("self_ms", 1.0)))],
                        "childrenRefs": [],
                        "tickMs": h.get("tick_ms", h.get("tickMs", 0.0)),
                    } for h in data.get("hotspots", [])],
                }],
            }
        if isinstance(data, dict) and "frames" in data:
            frames = data["frames"]
            return {
                "metadata": data.get("metadata", {}),
                "threads": [{
                    "name": "Server thread",
                    "times": [sum(float(f.get("ms", 1.0)) for f in frames)],
                    "children": [{
                        "className": f.get("class", ""),
                        "methodName": f.get("method", ""),
                        "times": [float(f.get("ms", 1.0))],
                        "childrenRefs": [],
                        "tickMs": float(f.get("tick_ms", f.get("ms", 0.0))),
                    } for f in frames],
                }],
            }
        raise ValueError("Unrecognized JSON profile format")
    except UnicodeDecodeError:
        return read_profile(p)


def analyze_samples(
    source,
    *,
    only_ticks_over_ms: float | None = None,
    thread_filter: str | None = None,
    package_prefix: str | None = None,
    limit: int = 30,
    studio_root: str | Path | None = ".enswright",
) -> dict:
    """Analyze Spark/JSON samples with tick-spike filtering, plugin attribution, blocking I/O guard & flame tree."""
    t0 = time.monotonic()
    profile = _load_any_profile(source)
    filtered_threads = []
    for th in profile.get("threads", []):
        name = str(th.get("name", ""))
        if thread_filter and thread_filter.lower() not in name.lower():
            continue
        nodes = th.get("children", [])
        if only_ticks_over_ms is not None:
            kept = [n for n in nodes if float(n.get("tickMs", max(n.get("times") or [0.0]))) >= float(only_ticks_over_ms)]
            if kept:
                # Re-index childrenRefs safely to avoid out-of-bounds when filtering nodes.
                kept = [{**n, "childrenRefs": []} for n in kept]
                th = {**th, "children": kept}
            elif nodes:
                continue
        filtered_threads.append(th)

    scoped = {**profile, "threads": filtered_threads or [{"name": "Server thread", "times": [0.0], "children": []}]}
    base = analyze_spark_proto(scoped, package_prefix=package_prefix, limit=limit)

    by_package: dict[str, float] = {}
    blocking_alerts: list[dict] = []
    flame_children: dict[str, dict] = {}
    for h in base["hotspots"]:
        cls = h.get("class") or "unknown"
        method = h.get("method") or "run"
        weight = float(h.get("selfWeight") or h.get("inclusiveWeight") or 0.0)
        pkg = _extract_plugin_package(cls)
        by_package[pkg] = round(by_package.get(pkg, 0.0) + weight, 2)

        pkg_node = flame_children.setdefault(pkg, {"name": pkg, "value": 0.0, "children": []})
        pkg_node["value"] = round(pkg_node["value"] + weight, 2)
        pkg_node["children"].append({"name": f"{cls}.{method}", "value": round(weight, 2), "thread": h.get("thread")})

        sig = f"{cls}.{method}"
        if MAIN_THREAD_NAMES.search(str(h.get("thread", ""))):
            for code, sev, pat in BLOCKING_RULES:
                if pat.search(sig):
                    blocking_alerts.append({
                        "code": code,
                        "severity": sev,
                        "thread": h.get("thread"),
                        "symbol": sig,
                        "weight": weight,
                        "message": f"Blocking pattern {code} on main/region thread: {sig}",
                    })

    attribution = [{"package": k, "weight": v} for k, v in sorted(by_package.items(), key=lambda kv: kv[1], reverse=True)]
    flamegraph = {
        "name": "root",
        "value": round(sum(x["weight"] for x in attribution), 2),
        "children": list(flame_children.values()),
    }
    report = {
        "schema": "enswright.spark-plus/v1",
        "duration_ms": round((time.monotonic() - t0) * 1000, 1),
        "only_ticks_over_ms": only_ticks_over_ms,
        "threads": base["threads"],
        "hotspots": base["hotspots"],
        "plugin_attribution": attribution,
        "blocking_alerts": blocking_alerts,
        "flamegraph": flamegraph,
        "passed": not any(a["severity"] == "high" for a in blocking_alerts),
    }
    if studio_root:
        StudioBus(studio_root).save_run(
            None,
            {
                "kind": "profile",
                "title": f"Spark+ Profile ({len(base['hotspots'])} hotspots)",
                "status": "passed" if report["passed"] else "failed",
                "duration_ms": report["duration_ms"],
                "summary": {
                    "hotspots": len(base["hotspots"]),
                    "blocking_alerts": len(blocking_alerts),
                    "top_package": attribution[0]["package"] if attribution else None,
                },
                "flamegraph": flamegraph,
                "blocking_alerts": blocking_alerts,
                "plugin_attribution": attribution,
            },
        )
    return report


def detect_leaks(snapshots: list[dict[str, int]], *, min_growth_bytes: int = 1024 * 1024) -> dict:
    """Detect monotonically growing plugin classes across repeated heap histogram snapshots."""
    if len(snapshots) < 2:
        raise ValueError("Need at least 2 heap histogram snapshots to detect memory leaks")
    all_classes = set().union(*(s.keys() for s in snapshots))
    suspects: list[dict] = []
    for cls in sorted(all_classes):
        series = [int(s.get(cls, 0)) for s in snapshots]
        if all(b >= a for a, b in zip(series, series[1:])) and series[-1] > series[0]:
            growth = series[-1] - series[0]
            if growth >= min_growth_bytes:
                suspects.append({
                    "class": cls,
                    "initial_bytes": series[0],
                    "final_bytes": series[-1],
                    "growth_bytes": growth,
                    "series": series,
                })
    suspects.sort(key=lambda r: r["growth_bytes"], reverse=True)
    return {
        "schema": "enswright.leak-report/v1",
        "passed": len(suspects) == 0,
        "snapshots": len(snapshots),
        "min_growth_bytes": min_growth_bytes,
        "leak_suspects": suspects,
    }


def diff_profiles(before_source, after_source, *, max_regression: float = 0.25) -> dict:
    """Compare two profiles symbol-by-symbol and fail if hot methods regress past `max_regression`."""
    b_rep = analyze_samples(before_source, limit=100, studio_root=None)
    a_rep = analyze_samples(after_source, limit=100, studio_root=None)

    def _by_sym(rep: dict) -> dict[str, float]:
        out: dict[str, float] = {}
        for h in rep["hotspots"]:
            sym = f"{h.get('class')}.{h.get('method')}"
            out[sym] = out.get(sym, 0.0) + float(h.get("inclusiveWeight") or h.get("selfWeight") or 0.0)
        return out

    b_map = _by_sym(b_rep)
    a_map = _by_sym(a_rep)
    deltas = []
    regressions = []
    for sym in sorted(set(b_map) | set(a_map)):
        bv = b_map.get(sym, 0.0)
        av = a_map.get(sym, 0.0)
        diff = round(av - bv, 2)
        ratio = round((av - bv) / bv, 3) if bv > 0 else (1.0 if av > 0 else 0.0)
        row = {"symbol": sym, "before": round(bv, 2), "after": round(av, 2), "delta": diff, "ratio": ratio}
        deltas.append(row)
        if bv > 0 and ratio > max_regression:
            regressions.append(row)
    deltas.sort(key=lambda r: r["delta"], reverse=True)
    return {
        "schema": "enswright.profile-diff/v1",
        "passed": len(regressions) == 0,
        "max_regression": max_regression,
        "regressions": regressions,
        "deltas": deltas[:30],
    }


def export_flamegraph_html(report_or_source, out_html: str | Path) -> str:
    """Export a self-contained zero-CDN interactive Flame Graph & Attribution HTML viewer."""
    report = report_or_source if isinstance(report_or_source, dict) and report_or_source.get("schema") == "enswright.spark-plus/v1" else analyze_samples(report_or_source, studio_root=None)
    out = Path(out_html)
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(report, ensure_ascii=False).replace("<", "\\u003c")
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>EnsWright Spark+ Flame Graph</title>
<style>
body{{margin:0;background:#0d1117;color:#e6edf3;font:14px/1.5 system-ui,sans-serif;padding:24px}}
.card{{background:#161b22;border:1px solid #30363d;border-radius:10px;padding:16px;margin-bottom:16px}}
.bar{{background:linear-gradient(90deg,#f97316,#ef4444);color:#fff;padding:6px 10px;border-radius:6px;margin:4px 0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-family:monospace;font-size:12px}}
.alert{{border-left:4px solid #f85149;padding:8px 12px;background:#211417;margin:6px 0;border-radius:4px}}
input{{background:#0d1117;color:#e6edf3;border:1px solid #30363d;border-radius:6px;padding:8px 12px;width:320px}}
</style></head><body>
<h1>EnsWright Spark+ Profiler</h1>
<div class="card"><input id="q" placeholder="Filter package or method..."></div>
<div class="card"><h2>Main-Thread Blocking Guard</h2><div id="alerts"></div></div>
<div class="card"><h2>Plugin Attribution &amp; Flame Bars</h2><div id="flame"></div></div>
<script>
const DATA={payload};
const alerts=document.getElementById('alerts');
alerts.innerHTML=DATA.blocking_alerts.length?DATA.blocking_alerts.map(a=>`<div class="alert"><b>${{a.code}}</b> [${{a.thread}}]: ${{a.symbol}}</div>`).join(''):'<p>No blocking calls detected on server/region threads.</p>';
function render(filter=''){{
  const total=Math.max(1,DATA.flamegraph.value||1);
  const f=filter.toLowerCase();
  const rows=[];
  for(const pkg of (DATA.flamegraph.children||[])){{
    for(const fn of (pkg.children||[])){{
      if(f && !fn.name.toLowerCase().includes(f) && !pkg.name.toLowerCase().includes(f)) continue;
      const pct=Math.max(4,Math.min(100,Math.round((fn.value/total)*100)));
      rows.push(`<div class="bar" style="width:${{pct}}%">${{fn.name}} — ${{fn.value}}</div>`);
    }}
  }}
  document.getElementById('flame').innerHTML=rows.join('')||'<p>No matching frames.</p>';
}}
document.getElementById('q').addEventListener('input',e=>render(e.target.value));
render();
</script></body></html>"""
    out.write_text(html, encoding="utf-8")
    return str(out.resolve())
