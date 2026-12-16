"""Hot-reload watch runner (`enswright dev`) for rapid edit-build-test loops."""
from __future__ import annotations
from pathlib import Path
import subprocess
import time
from .runner import run_target
from .telemetry_bus import StudioBus

SKIP_DIRS = {".git", ".venv", "venv", "build", "target", ".gradle", ".enswright", "node_modules", "__pycache__"}
DEFAULT_EXTS = (".java", ".kt", ".py", ".yml", ".yaml", ".json", ".sk", ".mcfunction")


def snapshot_tree(paths: tuple[str | Path, ...] | list[str | Path], extensions: tuple[str, ...] = DEFAULT_EXTS) -> dict[str, tuple[int, int]]:
    """Return `{posix_path: (mtime_ns, size)}` for watched source files."""
    state: dict[str, tuple[int, int]] = {}
    exts = {e.lower() for e in extensions}
    for root in paths:
        p = Path(root)
        if p.is_file():
            st = p.stat()
            state[str(p.resolve())] = (st.st_mtime_ns, st.st_size)
            continue
        if not p.is_dir():
            continue
        for item in p.rglob("*"):
            if any(part in SKIP_DIRS or part.startswith(".enslab-") for part in item.parts):
                continue
            if item.is_file() and (not exts or item.suffix.lower() in exts):
                try:
                    st = item.stat()
                    state[str(item.resolve())] = (st.st_mtime_ns, st.st_size)
                except OSError:
                    pass
    return state


def run_dev_cycle(
    test_target: str | Path,
    *,
    build_cmd: str | None = None,
    root: str | Path = ".enswright",
    plugins: tuple[str, ...] = (),
) -> dict:
    """Execute one optional build command + EnsWright test run."""
    t0 = time.monotonic()
    bus = StudioBus(root)
    build_info = None
    if build_cmd:
        proc = subprocess.run(build_cmd, shell=True, capture_output=True, text=True)
        build_info = {
            "command": build_cmd,
            "returncode": proc.returncode,
            "stdout": proc.stdout[-1000:],
            "stderr": proc.stderr[-1000:],
        }
        if proc.returncode != 0:
            res = {"schema": "enswright.dev/v1", "ok": False, "build": build_info, "test": None, "duration_ms": round((time.monotonic() - t0) * 1000, 1)}
            bus.emit("dev.cycle", {"ok": False, "phase": "build"}, level="error")
            return res

    test_res = run_target(test_target, root=root, plugins=plugins)
    ok = bool(test_res.get("passed"))
    dur = round((time.monotonic() - t0) * 1000, 1)
    bus.emit("dev.cycle", {"ok": ok, "target": str(test_target), "duration_ms": dur})
    return {"schema": "enswright.dev/v1", "ok": ok, "build": build_info, "test": test_res, "duration_ms": dur}


def watch_dev(
    paths: tuple[str | Path, ...] | list[str | Path],
    test_target: str | Path,
    *,
    build_cmd: str | None = None,
    interval: float = 1.0,
    once: bool = False,
    root: str | Path = ".enswright",
    plugins: tuple[str, ...] = (),
) -> dict:
    """Run initial dev cycle and optionally poll paths for changes."""
    cycles = [run_dev_cycle(test_target, build_cmd=build_cmd, root=root, plugins=plugins)]
    if once:
        return {"schema": "enswright.dev-watch/v1", "passed": cycles[-1]["ok"], "cycles": len(cycles), "last": cycles[-1]}

    prev = snapshot_tree(paths)
    try:
        while True:
            time.sleep(max(0.2, interval))
            curr = snapshot_tree(paths)
            if curr != prev:
                prev = curr
                cycles.append(run_dev_cycle(test_target, build_cmd=build_cmd, root=root, plugins=plugins))
    except KeyboardInterrupt:
        pass
    return {"schema": "enswright.dev-watch/v1", "passed": cycles[-1]["ok"], "cycles": len(cycles), "last": cycles[-1]}
