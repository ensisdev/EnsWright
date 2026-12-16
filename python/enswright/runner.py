"""Direct script & scenario runner (`enswright run script.py | scenario.json`)."""
from __future__ import annotations
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import sys
import time
import traceback
import uuid
from .fastboot import default_cache, default_dist_jar, default_java
from .lab import Lab
from .scenario import execute
from .telemetry_bus import StudioBus


def run_target(
    target: str | Path,
    *,
    root: str | Path = ".enswright",
    java: str | None = None,
    backend: str = "mock",
    runtime_jar: str | Path | None = None,
    server_jar: str | Path | None = None,
    bridge_jar: str | Path | None = None,
    plugins: tuple[str, ...] = (),
    accept_eula: bool = False,
    script_args: tuple[str, ...] = (),
) -> dict:
    path = Path(target).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Target file not found: {path}")

    bus = StudioBus(root)
    run_id = uuid.uuid4().hex[:12]
    started_ms = int(time.time() * 1000)
    t0 = time.monotonic()

    if path.suffix.lower() == ".py":
        bus.emit("runner.python.start", {"path": str(path)}, run_id=run_id)
        old_argv = sys.argv
        old_env = dict(os.environ)
        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        ok = True
        err_info = None
        try:
            os.environ["ENSWRIGHT_ROOT"] = str(Path(root).resolve())
            os.environ["ENSWRIGHT_CACHE"] = str(default_cache())
            os.environ["ENSWRIGHT_JAVA"] = str(java or default_java())
            sys.argv = [str(path), *script_args]
            with contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
                runpy.run_path(str(path), run_name="__main__")
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
            if code != 0:
                ok = False
                err_info = {"type": "SystemExit", "code": code}
        except BaseException as exc:
            ok = False
            err_info = {"type": type(exc).__name__, "message": str(exc), "traceback": traceback.format_exc()}
        finally:
            sys.argv = old_argv
            os.environ.clear()
            os.environ.update(old_env)
        duration_ms = round((time.monotonic() - t0) * 1000, 1)
        out_text = stdout_buf.getvalue()
        err_text = stderr_buf.getvalue()
        report = {
            "schema": "enswright.python-run/v1",
            "run_id": run_id,
            "kind": "python-script",
            "title": path.name,
            "path": str(path),
            "passed": ok,
            "status": "passed" if ok else "failed",
            "started_ms": started_ms,
            "duration_ms": duration_ms,
            "stdout": out_text[-8000:],
            "stderr": err_text[-4000:],
            "error": err_info,
            "summary": {"duration_ms": duration_ms, "script": path.name},
        }
        bus.save_run(run_id, report)
        return report

    lab = Lab(root, java or default_java())
    try:
        if backend == "mock":
            rjar = Path(runtime_jar).resolve() if runtime_jar else default_dist_jar("EnsWright-MockRuntime.jar")
            session = lab.mock(rjar, plugins)
        else:
            if not server_jar:
                raise ValueError("--server-jar is required for paper backend")
            bjar = Path(bridge_jar).resolve() if bridge_jar else default_dist_jar("EnsWright-PaperBridge.jar")
            session = lab.paper(server_jar, bjar, plugins, accept_eula)
        plan = json.loads(path.read_text(encoding="utf-8"))
        bus.emit("runner.scenario.start", {"path": str(path), "backend": backend}, run_id=run_id)
        result = execute(session, plan)
        (session.directory / "scenario-result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        result["evidence"] = str(session.directory)
        duration_ms = round((time.monotonic() - t0) * 1000, 1)
        bus.save_run(run_id, {
            "kind": "scenario",
            "title": plan.get("name", path.name),
            "status": "passed" if result.get("passed") else "failed",
            "started_ms": started_ms,
            "duration_ms": duration_ms,
            "steps": result.get("steps", []),
            "evidence": str(session.directory),
            "summary": {"backend": backend, "steps": len(result.get("steps", []))},
        })
        return result
    finally:
        lab.close()
