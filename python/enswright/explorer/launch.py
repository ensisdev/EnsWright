"""Start disposable copies of a prepared server, each from the same untouched state."""
from __future__ import annotations
import os
from pathlib import Path
import re
import secrets
import shutil
import time
from ..errors import LabError
from ..lab import OwnedProcess, Session, unused_port
from ..transport import HttpTransport
from .workspace import _set_properties, inspect_server

BUKKIT = {"paper", "purpur", "folia", "pufferfish", "leaf", "spigot", "craftbukkit"}
READY = re.compile(r"Done \(|Done!|For help, type")
BRIDGE_SECONDS = 15
SKIP = {"logs", "crash-reports", "session.lock"}


def _numbers(version) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", str(version or ""))[:3])


class RunningServer:
    """One server process: its log since the last look, its console, and the bridge if there is one."""

    def __init__(self, argv, folder, port, *, bridge=None, can_command=True, ready=READY, timeout=300, stop="stop"):
        self.folder, self.port, self.can_command, self.stop_word = Path(folder), port, can_command, stop
        self.log_file, self.offset, self.bridge = self.folder / "enswright-console.log", 0, None
        self.bridge_error = ""
        env = dict(os.environ)
        if bridge:
            env.update(ENSWRIGHT_PORT=str(bridge[0]), ENSWRIGHT_TOKEN=bridge[1])
        try:
            self.owned = OwnedProcess(argv, self.folder, env, log_path=self.log_file)
        except OSError as error:
            raise LabError("SERVER_START_FAILED", f"Could not run {argv[0]}: {error}") from error
        try:
            self._wait(ready, timeout)
            if bridge:
                self._connect(bridge)
        except LabError as error:
            tail = self.tail()
            self.close()
            raise LabError("SERVER_START_FAILED", str(error), {"log": tail}) from error
        self.boot_log = self.new_lines()

    def _connect(self, bridge):
        transport = HttpTransport(*bridge)
        try:
            transport.wait_ready(self.owned.process, BRIDGE_SECONDS)
        except LabError as error:
            if not self.alive:
                raise
            self.bridge_error = str(error)
            return
        self.bridge = Session(self.folder / "enswright-bridge", "paper", transport)

    def _wait(self, ready, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if any(ready.search(line) for line in list(self.owned.log)):
                return
            if not self.alive:
                raise LabError("PROCESS_EXITED", "The server stopped before it was ready")
            time.sleep(0.1)
        raise LabError("START_TIMEOUT", f"No ready line within {timeout} seconds")

    @property
    def alive(self) -> bool:
        return self.owned.process.poll() is None

    def command(self, text: str) -> None:
        if "\n" in text or "\r" in text:
            raise ValueError("One console command per call")
        try:
            self.owned.process.stdin.write(text + "\n")
            self.owned.process.stdin.flush()
        except OSError:
            pass            # the next look reports that the process is gone

    def new_lines(self) -> list[str]:
        """Complete lines since the last call; at most two megabytes, so an error flood cannot stall the search."""
        if not self.log_file.is_file():
            return []
        size = self.log_file.stat().st_size
        start = 0 if size < self.offset else max(self.offset, size - 2_000_000)
        with self.log_file.open("rb") as log:
            log.seek(start)
            data = log.read(size - start)
        end = data.rfind(b"\n") + 1
        self.offset = start + end
        return data[:end].decode("utf-8", errors="replace").splitlines()

    def tail(self) -> list[str]:
        return list(self.owned.log)[-60:]

    def close(self) -> None:
        if self.bridge is not None:
            try:
                self.bridge.close()
            except (LabError, OSError):
                pass            # a dead server cannot send its closing report
        self.owned.stop(self.stop_word if self.alive else None, timeout=20)


class ServerLauncher:
    """Calling it gives a fresh server. `workspace` is the pristine copy and is never started itself."""

    def __init__(self, workspace, *, accept_eula=False, java="java", memory="2G", bridge_jar=None, argv=None, jvm_args=(), ready_timeout=300, ready=None, version=None):
        self.workspace = Path(workspace).resolve()
        self.info = inspect_server(self.workspace)
        if not accept_eula and argv is None:
            raise LabError("EULA_REQUIRED", "Starting a Minecraft server needs --accept-eula; use it only if you accept Minecraft's EULA")
        if not re.fullmatch(r"[1-9][0-9]*[MG]", memory):
            raise ValueError("memory must be a JVM size such as 2G")
        self.accept_eula, self.java, self.memory, self.jvm_args = accept_eula, java, memory, tuple(jvm_args)
        self.argv, self.ready_timeout, self.ready = argv, ready_timeout, re.compile(ready) if ready else READY
        self.version, self.family = version or self.info["version"], self.info["family"]
        self.notes: list[str] = []
        self.bridge_jar = self._usable_bridge(bridge_jar)
        self.run_folder = self.workspace.with_name(self.workspace.name + "-run")
        self.command = self._command()

    def _usable_bridge(self, jar):
        if jar is None:
            why = "no bridge JAR was given"
        elif not Path(jar).is_file():
            why = f"the bridge JAR was not found: {jar}"
        elif self.family not in BUKKIT:
            why = f"it does not run on {self.family or 'this software'}"
        elif _numbers(self.version) < (1, 13):
            why = f"it needs Minecraft 1.13 or newer, this is {self.version or 'unknown'}"
        else:
            return Path(jar).resolve()
        self.notes.append(f"The bridge is not used: {why}")
        return None

    def _command(self) -> list[str]:
        if self.argv:
            return [str(a) for a in self.argv]
        base = [self.java, f"-Xmx{self.memory}", "-Djava.awt.headless=true", *self.jvm_args]
        root = self.workspace
        if self.family in ("forge", "neoforge"):
            wanted = "win_args.txt" if os.name == "nt" else "unix_args.txt"
            for folder in ("neoforged/neoforge", "minecraftforge/forge"):
                for args in sorted((root / "libraries/net" / folder).glob(f"*/{wanted}"), reverse=True):
                    extra = ["@user_jvm_args.txt"] if (root / "user_jvm_args.txt").is_file() else []
                    return [*base, *extra, f"@{args.relative_to(root).as_posix()}", "nogui"]
        if self.family == "quilt" and (root / "quilt-server-launch.jar").is_file():
            return [*base, "-jar", "quilt-server-launch.jar", "nogui"]
        fabric = next((p.name for p in sorted(root.glob("*.jar")) if re.match(r"fabric-server.*\.jar$", p.name, re.I)), None)
        launcher = fabric if self.family == "fabric" else self.info["launcher"]
        if not launcher:
            raise LabError("NO_LAUNCHER", "Could not tell how this server starts; give the start command yourself")
        return [*base, "-jar", launcher, "nogui"]

    def __call__(self) -> RunningServer:
        for attempt in range(20):
            try:
                if self.run_folder.exists():
                    shutil.rmtree(self.run_folder)
                break
            except OSError:         # Windows keeps files locked for a moment after the process ends
                if attempt == 19:
                    raise
                time.sleep(0.25)
        shutil.copytree(self.workspace, self.run_folder, ignore=shutil.ignore_patterns(*SKIP))
        port, bridge = unused_port(), None
        _set_properties(self.run_folder / "server.properties", {"server-ip": "127.0.0.1", "server-port": str(port), "query.port": str(port), "online-mode": "false"})
        if self.accept_eula:
            (self.run_folder / "eula.txt").write_text("eula=true\n", encoding="utf-8")
        if self.bridge_jar:
            (self.run_folder / "plugins").mkdir(exist_ok=True)
            shutil.copy2(self.bridge_jar, self.run_folder / "plugins" / "000-EnsWright-PaperBridge.jar")
            bridge = (unused_port(), secrets.token_urlsafe(32))
        argv = [a.replace("{port}", str(port)) for a in self.command]
        server = RunningServer(argv, self.run_folder, port, bridge=bridge, ready=self.ready, timeout=self.ready_timeout)
        if server.bridge_error:
            self.bridge_jar = None      # do not wait for it again on every start
            self.notes.append(f"The bridge is not used: it was installed but did not answer ({server.bridge_error})")
        return server

    def discard(self) -> None:
        shutil.rmtree(self.run_folder, ignore_errors=True)
