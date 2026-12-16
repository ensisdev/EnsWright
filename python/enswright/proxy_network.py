"""Multi-server & proxy network orchestrator (Velocity/BungeeCord/Waterfall + Paper/Folia backends)."""
from __future__ import annotations
import json
from pathlib import Path
import secrets
import time
from .fastboot import default_cache
from . import jdks
from .lab import Lab, unused_port
from .runtimes import canonical_family, prepare, start
from .telemetry_bus import StudioBus


def run_network_test(
    backends_spec: list[dict] | None = None,
    *,
    proxy: str = "velocity",
    proxy_version: str = "3.4.0-SNAPSHOT",
    forwarding: str = "modern",
    cache: str | Path | None = None,
    output: str | Path = ".enswright/network",
    accept_eula: bool = False,
    fast: bool = True,
    studio_root: str | Path = ".enswright",
    ready_timeout: int = 180,
) -> dict:
    """Prepare and boot a multi-server proxy network, verify cross-server readiness, and stop cleanly."""
    t0 = time.monotonic()
    cache_dir = str(default_cache(cache))
    proxy_fam = canonical_family(proxy)
    if proxy_fam not in ("velocity", "bungeecord", "waterfall"):
        raise ValueError(f"Unsupported proxy family: {proxy}")

    out_dir = Path(output).resolve()
    if out_dir.exists():
        import shutil
        shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    backends_spec = backends_spec or [
        {"name": "lobby", "family": "paper", "version": "1.21.4", "plugins": []},
        {"name": "survival", "family": "paper", "version": "1.21.4", "plugins": []},
    ]
    secret = secrets.token_urlsafe(16)
    java_runtimes = jdks.cached_runtimes(cache_dir)
    backend_endpoints: dict[str, str] = {}
    prepared_backends: list[dict] = []

    for spec in backends_spec:
        bname = spec["name"]
        fam = canonical_family(spec.get("family", "paper"))
        ver = spec.get("version", "1.21.4")
        port = spec.get("port") or unused_port()
        backend_endpoints[bname] = f"127.0.0.1:{port}"
        prep = prepare(
            fam,
            ver,
            cache_dir,
            out_dir / f"backend-{bname}",
            accept_eula=accept_eula,
            plugins=tuple(spec.get("plugins") or ()),
            game_port=port,
            forwarding=forwarding,
            forwarding_secret=secret if forwarding == "modern" else None,
            fast=fast,
        )
        prepared_backends.append({"name": bname, "family": fam, "version": ver, "port": port, "manifest": prep["manifest"]})

    proxy_port = unused_port()
    prep_proxy = prepare(
        proxy_fam,
        proxy_version,
        cache_dir,
        out_dir / f"proxy-{proxy_fam}",
        accept_eula=True,
        game_port=proxy_port,
        backends=backend_endpoints,
        forwarding=forwarding,
        forwarding_secret=secret if forwarding == "modern" else None,
        fast=fast,
    )

    lab = Lab(out_dir / "lab")
    started_captures: list[dict] = []
    node_results: list[dict] = []
    try:
        for b in prepared_backends:
            res = start(lab, b["manifest"], mode="console", ready_timeout=ready_timeout, java_runtimes=java_runtimes, allow_java_mismatch=True, fast=fast)
            started_captures.append(res)
            node_results.append({"name": b["name"], "role": "backend", "family": b["family"], "version": b["version"], "port": b["port"], "ready": bool(res.get("ready"))})

        p_res = start(lab, prep_proxy["manifest"], mode="console", ready_timeout=ready_timeout, java_runtimes=java_runtimes, allow_java_mismatch=True, fast=fast)
        started_captures.append(p_res)
        node_results.append({"name": proxy_fam, "role": "proxy", "family": proxy_fam, "version": proxy_version, "port": proxy_port, "ready": bool(p_res.get("ready"))})
    finally:
        for cap in reversed(started_captures):
            try:
                lab.profiler.call("process.stop", capture=cap["capture"])
            except Exception:
                pass
        lab.close()

    passed = bool(node_results) and all(n["ready"] for n in node_results)
    dur = round((time.monotonic() - t0) * 1000, 1)
    report = {
        "schema": "enswright.network/v1",
        "proxy": {"family": proxy_fam, "version": proxy_version, "port": proxy_port, "forwarding": forwarding},
        "backends": backend_endpoints,
        "nodes": node_results,
        "passed": passed,
        "duration_ms": dur,
    }
    (out_dir / "network-report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    StudioBus(studio_root).save_run(
        None,
        {
            "kind": "network",
            "title": f"Network {proxy_fam} + {len(prepared_backends)} backends",
            "status": "passed" if passed else "failed",
            "duration_ms": dur,
            "summary": {"proxy": proxy_fam, "backends": list(backend_endpoints.keys()), "forwarding": forwarding},
            "nodes": node_results,
        },
    )
    return report
