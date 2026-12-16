"""Crash-recovery & persistence integrity runner: simulates kill -9 mid-flight and verifies clean reboot."""
from __future__ import annotations
import json
from pathlib import Path
import time
from .fastboot import default_cache
from . import jdks
from .lab import Lab
from .runtimes import canonical_family, prepare, start
from .telemetry_bus import StudioBus


def run_crash_recovery(
    family: str = "paper",
    version: str = "1.21.4",
    *,
    plugins: tuple[str | Path, ...] | list[str | Path] = (),
    commands_before: tuple[str, ...] = ("say BeforeCrashProbe",),
    commands_after: tuple[str, ...] = ("plugins", "say AfterCrashProbe"),
    cache: str | Path | None = None,
    output: str | Path = ".enswright/crash-recovery",
    accept_eula: bool = False,
    fast: bool = True,
    studio_root: str | Path = ".enswright",
    ready_timeout: int = 180,
) -> dict:
    """Boot server, execute commands, hard-kill JVM (`kill`), reboot same directory, and verify clean recovery."""
    t0 = time.monotonic()
    fam = canonical_family(family)
    cache_dir = str(default_cache(cache))
    out_dir = Path(output).resolve()
    if out_dir.exists():
        import shutil
        shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    java_runtimes = jdks.cached_runtimes(cache_dir)
    prepared = prepare(fam, version, cache_dir, out_dir / "server", accept_eula=accept_eula, plugins=tuple(plugins), fast=fast)
    manifest = prepared["manifest"]

    lab = Lab(out_dir / "lab")
    phase1_ready = False
    phase2_ready = False
    after_logs: list[str] = []
    try:
        # 1. Start and send pre-crash commands, then kill abruptly (no graceful stop!)
        first = start(lab, manifest, mode="console", ready_timeout=ready_timeout, java_runtimes=java_runtimes, allow_java_mismatch=True, fast=fast)
        phase1_ready = bool(first.get("ready"))
        for cmd in commands_before:
            lab.profiler.call("process.send", capture=first["capture"], text=cmd)
            time.sleep(0.3)
        proc = lab.profiler.processes.get(first["capture"])
        if proc and proc.owner.process.poll() is None:
            proc.owner.process.kill()
            proc.owner.process.wait(timeout=15)
            proc.closed = True
        time.sleep(0.5)

        # 2. Server rewrites server.properties timestamps/world state on boot; refresh non-JAR manifest hashes before reboot
        import hashlib
        mf_path = Path(manifest)
        mf = json.loads(mf_path.read_text(encoding="utf-8"))
        srv_root = Path(mf["cwd"])
        updated_files = []
        for entry in mf.get("files", []):
            fp = srv_root / entry["path"]
            if fp.is_file():
                with fp.open("rb") as fh:
                    h = hashlib.file_digest(fh, "sha256").hexdigest()
                if entry["path"] == "server.jar" or entry["path"].startswith("plugins/"):
                    if h != entry["sha256"]:
                        raise RuntimeError(f"Artifact tampered across crash: {entry['path']}")
                else:
                    entry["sha256"] = h
                    entry["bytes"] = fp.stat().st_size
                updated_files.append(entry)
        mf["files"] = updated_files
        mf_path.write_text(json.dumps(mf, indent=2), encoding="utf-8")

        # 3. Boot the exact same server directory again and verify clean recovery
        second = start(lab, manifest, mode="console", ready_timeout=ready_timeout, java_runtimes=java_runtimes, allow_java_mismatch=True, fast=fast)
        phase2_ready = bool(second.get("ready"))
        for cmd in commands_after:
            lab.profiler.call("process.send", capture=second["capture"], text=cmd)
            time.sleep(0.6)
        status = lab.profiler.call("process.status", capture=second["capture"])
        after_logs = list(status.get("logs", []))
        lab.profiler.call("process.stop", capture=second["capture"])
    finally:
        lab.close()

    corrupt_signals = [ln for ln in after_logs if "corrupt" in ln.lower() or "fatal" in ln.lower()]
    passed = phase1_ready and phase2_ready and not corrupt_signals
    dur = round((time.monotonic() - t0) * 1000, 1)
    report = {
        "schema": "enswright.crash-recovery/v1",
        "family": fam,
        "version": version,
        "phase1_ready": phase1_ready,
        "phase2_ready": phase2_ready,
        "corrupt_signals": corrupt_signals,
        "passed": passed,
        "duration_ms": dur,
    }
    (out_dir / "crash-report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    StudioBus(studio_root).save_run(
        None,
        {
            "kind": "crash-recovery",
            "title": f"Crash Recovery {fam} {version}",
            "status": "passed" if passed else "failed",
            "duration_ms": dur,
            "summary": {"phase1_ready": phase1_ready, "phase2_ready": phase2_ready, "corrupt": len(corrupt_signals)},
        },
    )
    return report
