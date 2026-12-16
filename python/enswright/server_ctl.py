"""Persistent warm server lifecycle controller (`enswright server start|status|exec|logs|stop`)."""
from __future__ import annotations
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import time
from .errors import LabError
from .fastboot import default_cache, default_dist_jar, fast_jvm_args
from . import jdks
from .jvm import command as jvm_command
from .runtimes import canonical_family, family_info, java_policy, prepare
from .telemetry_bus import StudioBus
from .transport import HttpTransport


def _servers_dir(root: str | Path) -> Path:
    d = Path(root).resolve() / "servers"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _state_path(root: str | Path, name: str) -> Path:
    clean = Path(name).name
    if not clean or clean != name or not all(c.isalnum() or c in "-_" for c in clean):
        raise ValueError("Server name must contain only letters, digits, '-' or '_'")
    return _servers_dir(root) / f"{clean}.json"


def _pid_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        if os.name == "nt":
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True, timeout=5)
            return str(pid) in out.stdout
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def start_server(
    *,
    name: str = "default",
    family: str = "paper",
    version: str = "1.21.4",
    plugins: tuple[str, ...] = (),
    mods: tuple[str, ...] = (),
    cache: str | Path | None = None,
    root: str | Path = ".enswright",
    accept_eula: bool = False,
    fast: bool = True,
    memory: str = "2G",
    game_port: int | None = None,
    bridge_jar: str | Path | None = None,
    ready_timeout: int = 180,
) -> dict:
    if not accept_eula:
        raise LabError("EULA_REQUIRED", "Pass --accept-eula / accept_eula=True to start a local Minecraft server")
    state_file = _state_path(root, name)
    if state_file.exists():
        existing = json.loads(state_file.read_text(encoding="utf-8"))
        if _pid_alive(existing.get("pid")):
            raise LabError("ALREADY_RUNNING", f"Server '{name}' is already running (pid={existing['pid']})")

    family = canonical_family(family)
    spec = family_info(family)
    cache_dir = default_cache(cache)
    runtimes_map = jdks.runtimes(cache_dir)
    needed_major = java_policy(family, version)
    java = runtimes_map.get(str(needed_major)) or "java"

    server_dir = _servers_dir(root) / f"{name}-run-{int(time.time())}"
    all_plugins = [str(Path(p).resolve()) for p in plugins]
    rpc_port = None
    rpc_token = None
    use_bridge = bool(spec.get("bridge") and not spec.get("proxy"))
    if use_bridge:
        from .lab import unused_port
        b_jar = Path(bridge_jar).resolve() if bridge_jar else default_dist_jar("EnsWright-PaperBridge.jar")
        if b_jar.is_file():
            all_plugins = [str(b_jar), *all_plugins]
            rpc_port = unused_port()
            rpc_token = secrets.token_urlsafe(32)
        else:
            use_bridge = False

    prepared = prepare(
        family,
        version,
        cache_dir,
        server_dir,
        accept_eula=True,
        plugins=all_plugins,
        mods=mods,
        memory=memory,
        game_port=game_port,
        fast=fast,
    )
    manifest = prepared["runtime"]
    argv = list(manifest["argv"])
    if fast:
        argv = [*fast_jvm_args(), *argv]
    cmd = jvm_command(java, *argv)
    log_path = server_dir / "console.log"
    tmp_dir = server_dir / "tmp"
    tmp_dir.mkdir(exist_ok=True)
    env = dict(os.environ, TEMP=str(tmp_dir), TMP=str(tmp_dir))
    if use_bridge and rpc_port and rpc_token:
        env["ENSWRIGHT_PORT"] = str(rpc_port)
        env["ENSWRIGHT_TOKEN"] = rpc_token

    log_stream = log_path.open("w", encoding="utf-8", errors="replace")
    proc = subprocess.Popen(
        cmd,
        cwd=server_dir,
        env=env,
        stdin=subprocess.PIPE,
        stdout=log_stream,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        start_new_session=os.name != "nt",
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
    )
    log_stream.close()

    deadline = time.monotonic() + ready_timeout
    ready = False
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            logs = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
            raise LabError("SERVER_EXITED", f"Server exited during startup (code={proc.returncode})", {"logs": logs})
        txt = log_path.read_text(encoding="utf-8", errors="replace")
        if "Done (" in txt or "Done!" in txt or (spec.get("proxy") and "Listening on" in txt):
            ready = True
            break
        time.sleep(0.25)
    if not ready:
        stop_server(name=name, root=root, pid_override=proc.pid)
        raise LabError("START_TIMEOUT", "Server did not print ready line within timeout")

    if use_bridge and rpc_port and rpc_token:
        HttpTransport(rpc_port, rpc_token, timeout=15).wait_ready(proc, timeout=20)

    state = {
        "name": name,
        "pid": proc.pid,
        "family": family,
        "version": version,
        "game_port": manifest["port"],
        "rpc_port": rpc_port,
        "rpc_token": rpc_token,
        "server_dir": str(server_dir),
        "log_path": str(log_path),
        "stop_command": spec.get("stop") or "stop",
        "started_ms": int(time.time() * 1000),
        "fast": fast,
    }
    state_file.write_text(json.dumps(state, indent=2), encoding="utf-8")
    StudioBus(root).emit("server.started", {"name": name, "family": family, "version": version, "port": manifest["port"], "rpc_port": rpc_port})
    return {k: v for k, v in state.items() if k != "rpc_token"}


def list_servers(root: str | Path = ".enswright") -> list[dict]:
    out = []
    for path in sorted(_servers_dir(root).glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            data["running"] = _pid_alive(data.get("pid"))
            data.pop("rpc_token", None)
            out.append(data)
        except (OSError, ValueError):
            continue
    return out


def server_status(name: str = "default", *, root: str | Path = ".enswright") -> dict:
    path = _state_path(root, name)
    if not path.is_file():
        raise LabError("UNKNOWN_SERVER", f"No server named '{name}'")
    data = json.loads(path.read_text(encoding="utf-8"))
    data["running"] = _pid_alive(data.get("pid"))
    if data["running"] and data.get("rpc_port") and data.get("rpc_token"):
        try:
            data["metrics"] = HttpTransport(data["rpc_port"], data["rpc_token"], timeout=5).request("metrics")
        except LabError as exc:
            data["rpc_error"] = str(exc)
    data.pop("rpc_token", None)
    return data


def exec_command(command: str, *, name: str = "default", root: str | Path = ".enswright") -> dict:
    path = _state_path(root, name)
    if not path.is_file():
        raise LabError("UNKNOWN_SERVER", f"No server named '{name}'")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not _pid_alive(data.get("pid")):
        raise LabError("SERVER_NOT_RUNNING", f"Server '{name}' is not running")
    if not data.get("rpc_port") or not data.get("rpc_token"):
        raise LabError("UNSUPPORTED", "Warm exec requires an active bridge-enabled server")
    res = HttpTransport(data["rpc_port"], data["rpc_token"], timeout=15).request("console.command", {"command": command.lstrip("/")})
    StudioBus(root).emit("server.exec", {"name": name, "command": command, "result": res})
    return {"server": name, "command": command, "result": res}


def read_logs(name: str = "default", *, lines: int = 80, root: str | Path = ".enswright") -> dict:
    path = _state_path(root, name)
    if not path.is_file():
        raise LabError("UNKNOWN_SERVER", f"No server named '{name}'")
    data = json.loads(path.read_text(encoding="utf-8"))
    log_path = Path(data["log_path"])
    content = log_path.read_text(encoding="utf-8", errors="replace").splitlines() if log_path.is_file() else []
    return {"server": name, "lines": content[-max(1, min(lines, 2000)):]}


def stop_server(*, name: str = "default", root: str | Path = ".enswright", pid_override: int | None = None) -> dict:
    path = _state_path(root, name)
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    pid = pid_override or data.get("pid")
    if data.get("rpc_port") and data.get("rpc_token") and _pid_alive(pid):
        try:
            HttpTransport(data["rpc_port"], data["rpc_token"], timeout=5).request("console.command", {"command": data.get("stop_command", "stop")})
            for _ in range(30):
                if not _pid_alive(pid):
                    break
                time.sleep(0.2)
        except LabError:
            pass
    if pid and _pid_alive(pid):
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        else:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
    if path.is_file():
        path.unlink(missing_ok=True)
    StudioBus(root).emit("server.stopped", {"name": name, "pid": pid})
    return {"server": name, "stopped": True, "pid": pid}
