from __future__ import annotations
import atexit
from collections import deque
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import signal
import socket
import subprocess
import threading
import time
import uuid
from contextlib import contextmanager
from .transport import StdioTransport, HttpTransport
from .errors import LabError, CapabilityError
from .discovery import inspect_jar
from .artifacts import write_report, render_inventory
from .jvm import command as jvm_command, options as jvm_options, client_command


def unused_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class OwnedProcess:
    def __init__(self, argv, cwd, env=None, stdout_pipe=False, log_path=None):
        self.log = deque(maxlen=2000)
        self.log_path = Path(log_path) if log_path else None
        self._log_lock = threading.Lock()
        self.process = subprocess.Popen([str(x) for x in argv], cwd=cwd, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", bufsize=1, start_new_session=os.name != "nt",
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0)
        # RPC is a strict UTF-8 channel; malformed log bytes must not kill drain threads.
        self.process.stdin.reconfigure(errors="strict")
        if stdout_pipe: self.process.stdout.reconfigure(errors="strict")
        self.threads = []
        for stream in ([self.process.stderr] if stdout_pipe else [self.process.stderr, self.process.stdout]):
            thread = threading.Thread(target=self._drain, args=(stream,), daemon=True)
            thread.start()
            self.threads.append(thread)

    def _drain(self, stream):
        for line in stream:
            self.log.append(line.rstrip())
            if self.log_path:
                with self._log_lock:
                    self.log_path.parent.mkdir(parents=True, exist_ok=True)
                    mode = "w" if self.log_path.exists() and self.log_path.stat().st_size > 10 * 1024 * 1024 else "a"
                    with self.log_path.open(mode, encoding="utf-8") as output: output.write(line)

    def stop(self, graceful=None, timeout=8):
        proc = self.process
        if proc.poll() is None and graceful:
            try:
                proc.stdin.write(graceful + "\n")
                proc.stdin.flush()
                proc.wait(timeout=timeout)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if proc.poll() is None:
            if not graceful and proc.stdin:
                try:
                    proc.stdin.close()
                    proc.wait(timeout=1)
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    pass
        if proc.poll() is None:
            if os.name == "nt":
                try:
                    proc.kill()
                except OSError:
                    pass
                try:
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=2)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            else:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=5)
        for thread in self.threads:
            thread.join(timeout=1)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream:
                stream.close()


class Session:
    def __init__(self, directory, backend, transport, owned=None, experiment_id=None):
        self.directory, self.backend, self.transport, self.owned = Path(directory), backend, transport, owned
        self.id = self.directory.name
        self.calls, self.clients = [], []
        self.closed = False
        self._call_lock = threading.RLock()
        self.scenario = "interactive"
        self._jfr_active = False
        self.directory.mkdir(parents=True, exist_ok=True)
        from .timeline import Timeline
        self.experiment_id = experiment_id or uuid.uuid4().hex
        self.timeline = Timeline(self.directory / "timeline.sqlite", self.experiment_id)
        self.telemetry_errors = []

    def call(self, operation, **params):
        with self._call_lock:
            return self._call(operation, **params)

    def _call(self, operation, **params):
        if self.closed:
            raise LabError("SESSION_CLOSED", self.id)
        start = time.monotonic_ns()
        record = {"seq": len(self.calls) + 1, "scenario": self.scenario,
                  "backend": self.backend, "method": operation, "params": params}
        try:
            result = self.transport.request(operation, params)
            if operation == "profiler.jfr.start": self._jfr_active = True
            elif operation == "profiler.jfr.stop": self._jfr_active = False
            record.update(ok=True, result=result)
            return result
        except LabError as exc:
            record.update(ok=False, error=exc.as_dict())
            raise
        finally:
            record["controller_elapsed_ns"] = time.monotonic_ns() - start
            self.calls.append(record)
            try:
                self.timeline.emit("operation", {**record, "session": self.id,
                    "timing_scope": "controller-including-transport", "monotonic_start_ns": start})
            except (OSError, ValueError, sqlite3.Error) as telemetry_error:
                self.telemetry_errors.append(str(telemetry_error))
            with (self.directory / "controller.jsonl").open("a", encoding="utf-8") as out:
                out.write(json.dumps(record, ensure_ascii=False) + "\n")

    def capabilities(self):
        return self.call("capabilities")

    def load_plugin(self, jar):
        try:
            return self.call("plugin.load", path=str(Path(jar).resolve()))
        except LabError as exc:
            from .diagnostics import failure_context
            raise LabError(exc.code, str(exc), failure_context(exc,list(self.owned.log) if self.owned else [],jar=jar,backend=self.backend)) from exc

    def player(self, name, create=False):
        if create:
            self.call("player.create", name=name)
        return Player(self, name)

    def object(self, root, name=None):
        params = {"root": root}
        if name is not None:
            params["name"] = name
        return LiveObject(self, self.call("object.get", **params))

    def construct(self, class_name, parameter_types, arguments):
        value = self.call("object.construct", **{"class": class_name, "parameterTypes": parameter_types,
            "arguments": _object_arguments(arguments)})
        return LiveObject(self, value) if isinstance(value, dict) and "handle" in value else value

    def advance(self, ticks):
        return self.call("time.advance", ticks=ticks)

    def wait_for(self, method, predicate, timeout=10, interval=.1, **params):
        deadline = time.monotonic() + timeout
        while True:
            value = self.call(method, **params)
            if predicate(value):
                return value
            if time.monotonic() >= deadline:
                raise LabError("WAIT_TIMEOUT", f"Condition not met: {method}", value)
            time.sleep(interval)

    def launch_client(self, argv, cwd=None, timeout=120, env_overrides=None):
        """Launch an existing Fabric installation. No account credentials are handled here."""
        if not argv or not isinstance(argv, list):
            raise ValueError("argv must be a nonempty list, not a shell command")
        port, token = unused_port(), secrets.token_urlsafe(32)
        env = {**os.environ, **(env_overrides or {}), "ENSWRIGHT_CLIENT_PORT": str(port), "ENSWRIGHT_TOKEN": token}
        client_directory = self.directory / f"client-{len(self.clients)}"
        owner = OwnedProcess(client_command(argv), cwd or self.directory, env, log_path=client_directory / "process.log")
        bridge = HttpTransport(port, token)
        try:
            bridge.wait_ready(owner.process, timeout)
        except Exception as error:
            owner.stop()
            raise LabError("CLIENT_START_FAILED", str(error), {"logs": list(owner.log)[-100:]}) from error
        client = Session(client_directory, "client", bridge, owner, self.experiment_id)
        client.id = f"{self.id}:client-{len(self.clients)}"
        self.clients.append(client)
        return client

    def jfr_start(self, jcmd="jcmd", duration_seconds=30):
        if self.backend in ("mock", "paper"):
            return self.call("profiler.jfr.start", duration_seconds=duration_seconds)
        if self.owned is None:
            raise CapabilityError("UNSUPPORTED", "JFR needs an owned JVM process")
        if not isinstance(duration_seconds, int) or not 1 <= duration_seconds <= 3600:
            raise ValueError("duration_seconds must be 1..3600")
        target = self.directory / "recording.jfr"
        proc = subprocess.run([jcmd, str(self.owned.process.pid), "JFR.start", "name=enswright", "settings=profile",
            f"duration={duration_seconds}s", f"filename={target}"], capture_output=True, text=True, timeout=20)
        if proc.returncode:
            raise LabError("JFR_FAILED", proc.stderr or proc.stdout)
        return {"path": str(target), "output": proc.stdout, "complete": False}

    def jfr_stop(self, jcmd="jcmd"):
        if self.backend in ("mock", "paper"):
            return self.call("profiler.jfr.stop")
        if self.owned is None:
            raise CapabilityError("UNSUPPORTED", "JFR needs an owned JVM process")
        proc = subprocess.run([jcmd, str(self.owned.process.pid), "JFR.stop", "name=enswright"], capture_output=True, text=True, timeout=20)
        if proc.returncode:
            raise LabError("JFR_FAILED", proc.stderr or proc.stdout)
        return {"path": str(self.directory / "recording.jfr"), "output": proc.stdout}

    @contextmanager
    def spark_profile(self, *, package_prefix=None, force_java=True):
        if self.backend != "paper" or self.owned is None:
            raise CapabilityError("UNSUPPORTED", "Automatic profile collection requires an owned Paper session")
        before = {str(file): file.stat().st_mtime_ns for file in self.directory.rglob("*.sparkprofile")}
        self.call("console.command", command="spark profiler start --thread *" + (" --force-java-sampler" if force_java else ""))
        evidence = {}
        try: yield evidence
        finally:
            self.call("console.command", command="spark profiler stop --save-to-file")
            from .spark import read_profile, analyze
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                changed = [file for file in self.directory.rglob("*.sparkprofile") if before.get(str(file)) != file.stat().st_mtime_ns]
                if changed:
                    try:
                        file = max(changed, key=lambda f: f.stat().st_mtime_ns)
                        evidence.update(path=str(file), analysis=analyze(read_profile(file), package_prefix))
                        (self.directory / "spark-analysis.json").write_text(json.dumps(evidence, indent=2))
                        break
                    except (ValueError, OSError): pass
                time.sleep(.1)
            else: raise LabError("PROFILE_NOT_EXPORTED", "spark did not export a readable local profile; inspect server logs")

    def report(self):
        try:
            remote = self.call("report") if not self.closed else None
        except LabError as exc:
            remote = {"unavailable": exc.as_dict()}
        report = {"schema": "enswright.report/v1", "session": self.id, "backend": self.backend,
                  "remote": remote, "calls": list(self.calls), "experiment": self.experiment_id,
                  "telemetry_complete": not self.telemetry_errors, "telemetry_errors": self.telemetry_errors,
                  "logs": list(self.owned.log) if self.owned else [],
                  "notes": ["Controller elapsed time includes transport; it is not a method benchmark.",
                            "Unsupported operations are failures, never successful simulations."],
                  "clients": [client.report() for client in self.clients]}
        report["artifacts"] = [{"path": str(file.relative_to(self.directory)), "bytes": file.stat().st_size}
            for file in self.directory.rglob("*") if file.is_file() and file.name not in ("report.json", "report.html")][:2000]
        self.timeline.export(self.directory / "timeline.jsonl")
        write_report(report, self.directory)
        return report

    def close(self):
        if self.closed:
            return
        try:
            if self._jfr_active:
                try: self.jfr_stop()
                except LabError: pass
            if getattr(self,'_hooks_agent',False):
                try:
                    from .hooks import snapshot_agent
                    self.hook_snapshot=snapshot_agent(self.directory)
                except Exception as error:self.hook_snapshot={'snapshot':False,'error':str(error)}
            self.report()
        finally:
            for client in self.clients:
                client.close()
            try:
                if self.owned:
                    self.owned.stop("stop" if self.backend in ("paper","legacy") else None)
            finally:
                self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class Player:
    def __init__(self, session, name):
        self.session, self.name = session, name

    def call(self, method, **params):
        return self.session.call(method, player=self.name, **params)

    def command(self, command):
        return self.call("player.command", command=command.lstrip("/"))

    def inventory(self):
        return self.call("inventory.snapshot")

    def click(self, slot, button=0, action="PICKUP"):
        return self.call("inventory.click", slot=slot, button=button, action=action)

    def close_inventory(self):
        return self.call("inventory.close")

    def messages(self):
        return self.call("player.messages")

    def preview(self, path):
        return render_inventory(self.inventory(), path)


def _object_arguments(value):
    if isinstance(value, LiveObject):
        return {"handle": value.handle}
    if isinstance(value, list):
        return [_object_arguments(item) for item in value]
    if isinstance(value, dict):
        return {key: _object_arguments(item) for key, item in value.items()}
    return value


class LiveObject:
    """Access public APIs through explicit Java signatures, on the server thread."""
    def __init__(self, session, descriptor):
        self.session, self.handle, self.class_name = session, descriptor["handle"], descriptor["class"]

    def methods(self):
        return self.session.call("object.methods", handle=self.handle)

    def invoke(self, method, parameter_types=(), arguments=()):
        value = self.session.call("object.invoke", handle=self.handle, method=method,
            parameterTypes=list(parameter_types), arguments=_object_arguments(list(arguments)))
        return LiveObject(self.session, value) if isinstance(value, dict) and "handle" in value else value

    def elements(self, offset=0, limit=100):
        values = self.session.call("object.elements", handle=self.handle, offset=offset, limit=limit)
        return [LiveObject(self.session, value) if isinstance(value, dict) and "handle" in value else value for value in values]

    def release(self):
        return self.session.call("object.release", handle=self.handle)


class Lab:
    def __init__(self, root=".enswright", java=None, jvm_args=()):
        java = java or os.environ.get("ENSWRIGHT_JAVA") or (str(Path(os.environ["JAVA_HOME"]) / "bin" / ("java.exe" if os.name == "nt" else "java")) if os.environ.get("JAVA_HOME") else "java")
        if '/' in str(java) or '\\' in str(java):java=str(Path(java).resolve())
        self.root, self.java = Path(root).resolve(), str(java)
        self.jvm_args = jvm_options(jvm_args)
        self.root.mkdir(parents=True, exist_ok=True)
        self.sessions = {}
        self.experiment_id = uuid.uuid4().hex
        self._workbench = None
        self._profiler = None
        self._deep = None
        self.fixtures = []
        self._client_hosts = []
        atexit.register(self.close)

    @property
    def deep(self):
        if self._deep is None:
            from .deep import DeepTest
            self._deep=DeepTest(self.root/'deep')
        return self._deep

    @property
    def profiler(self):
        if self._profiler is None:
            from .profiler import Profiler
            self._profiler=Profiler(self.root / "profiler",self)
        return self._profiler

    @property
    def workbench(self):
        if self._workbench is None:
            from .workbench import Workbench
            self._workbench = Workbench(self)
        return self._workbench

    def _directory(self):
        path = self.root / (time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8])
        path.mkdir()
        return path

    def http_fixture(self, responses):
        from .faults import HttpFixture
        fixture = HttpFixture(responses)
        self.fixtures.append(fixture)
        return fixture

    def bots(self, driver, node="node", timeout=40):
        directory = self._directory()
        owned = OwnedProcess([node, Path(driver).resolve()], directory, stdout_pipe=True)
        session = Session(directory, "bot", StdioTransport(owned.process, timeout, owned.log.append), owned, self.experiment_id)
        try: session.capabilities()
        except Exception:
            session.close(); raise
        self.sessions[session.id] = session
        return session

    def mock(self, runtime_jar, plugins=(), timeout=30, jvm_args=()):
        directory = self._directory()
        tmp_dir = directory / "tmp"; tmp_dir.mkdir(exist_ok=True)
        env = dict(os.environ, TEMP=str(tmp_dir), TMP=str(tmp_dir))
        owned = OwnedProcess(jvm_command(self.java, "-jar", Path(runtime_jar).resolve(), extra=(*self.jvm_args, *jvm_options(jvm_args))), directory, env=env, stdout_pipe=True)
        transport = StdioTransport(owned.process, timeout, owned.log.append)
        session = Session(directory, "mock", transport, owned, self.experiment_id)
        try:
            session.capabilities()
            for plugin in plugins:
                session.load_plugin(plugin)
        except LabError as exc:
            session.close()
            from .diagnostics import failure_context
            raise LabError(exc.code, str(exc), failure_context(exc,list(owned.log),backend="mock")) from exc
        except Exception:
            session.close()
            raise
        self.sessions[session.id] = session
        return session

    def method(self, runtime_jar, jar, dependencies=(), timeout=30, jvm_args=()):
        directory = self._directory()
        tmp_dir = directory / "tmp"; tmp_dir.mkdir(exist_ok=True)
        env = dict(os.environ, TEMP=str(tmp_dir), TMP=str(tmp_dir))
        owned = OwnedProcess(jvm_command(self.java, "-jar", Path(runtime_jar).resolve(), extra=(*self.jvm_args, *jvm_options(jvm_args))), directory, env=env, stdout_pipe=True)
        session = Session(directory, "method", StdioTransport(owned.process, timeout, owned.log.append), owned, self.experiment_id)
        try:
            session.capabilities()
            session.call("jar.load", path=str(Path(jar).resolve()), dependencies=[str(Path(p).resolve()) for p in dependencies])
        except Exception:
            session.close()
            raise
        self.sessions[session.id] = session
        return session

    def paper(self, server_jar, bridge_jar, plugins=(), accept_eula=False, timeout=120,
              game_port=None, memory="1G", agent_jar=None, trace_package=None, jvm_args=(), hooks=(), bootstrap_cache=None):
        if not accept_eula:
            raise LabError("EULA_REQUIRED", "Set accept_eula=True only after accepting Minecraft's EULA")
        import re
        if not re.fullmatch(r"[1-9][0-9]*[MG]", memory):
            raise ValueError("memory must be a JVM size such as 1G")
        directory = self._directory()
        plugin_dir = directory / "plugins"
        plugin_dir.mkdir()
        for index, plugin in enumerate((bridge_jar, *plugins)):
            shutil.copy2(Path(plugin).resolve(), plugin_dir / f"{index:03d}-{Path(plugin).name}")
        shutil.copy2(Path(server_jar).resolve(), directory / "server.jar")
        if bootstrap_cache:
            from .provision import paperclip_bootstrap
            paperclip_bootstrap(server_jar,directory,bootstrap_cache)
        port, token = unused_port(), secrets.token_urlsafe(32)
        game_port = game_port or unused_port()
        (directory / "eula.txt").write_text("eula=true\n")
        (directory / "server.properties").write_text(
            f"server-ip=127.0.0.1\nserver-port={game_port}\nonline-mode=false\n"
            "spawn-protection=0\nview-distance=3\nsimulation-distance=3\nlevel-type=minecraft:flat\n"
            'generator-settings={"layers":[{"block":"minecraft:bedrock","height":1},{"block":"minecraft:dirt","height":2},{"block":"minecraft:grass_block","height":1}],"biome":"minecraft:plains"}\n')
        env = dict(os.environ, ENSWRIGHT_PORT=str(port), ENSWRIGHT_TOKEN=token)
        args = jvm_command(self.java, extra=(*self.jvm_args, f"-Xmx{memory}", "-Djava.awt.headless=true", *jvm_options(jvm_args)))
        if hooks and not agent_jar:raise ValueError("hooks require agent_jar")
        if agent_jar:
            if hooks:
                from .hooks import launch_plan
                args += launch_plan(agent_jar,directory,categories=hooks,trace_prefix=trace_package)['jvm_options']
            else:
                if not trace_package:raise ValueError("trace_package is required for legacy method tracing")
                args += [f"-javaagent:{Path(agent_jar).resolve()}={trace_package}",
                         f"-Denswright.trace.file={directory / 'method-trace.jsonl'}"]
        args += ["-jar", "server.jar", "--nogui"]
        owned = OwnedProcess(args, directory, env)
        session = Session(directory, "paper", HttpTransport(port, token), owned, self.experiment_id)
        session._hooks_agent=bool(hooks)
        try:
            session.transport.wait_ready(owned.process, timeout)
        except Exception as error:
            session.close()
            raise LabError("PAPER_START_FAILED", str(error), {"logs": list(owned.log)[-100:]}) from error
        (directory / "environment.json").write_text(json.dumps({"backend": "paper", "game_port": game_port,
            "server": inspect_jar(server_jar)["sha256"], "plugins": [inspect_jar(p)["sha256"] for p in plugins]}, indent=2))
        self.sessions[session.id] = session
        return session

    def attach(self, port, token, backend="paper"):
        session = Session(self._directory(), backend, HttpTransport(port, token), experiment_id=self.experiment_id)
        session.capabilities()
        self.sessions[session.id] = session
        return session

    def launch_client(self, argv, cwd=None, timeout=120, env_overrides=None):
        """Launch a real client without a server Session (e.g. console-mode servers).

        Delegates to `Session.launch_client` via a lightweight host session so the
        returned client session is tracked and closed by this Lab.
        """
        host = Session(self._directory(), "client-host", None, experiment_id=self.experiment_id)
        host.id = f"{self.root.name}:client-host-{len(self._client_hosts)}"
        self._client_hosts.append(host)
        client = host.launch_client(argv, cwd, timeout=timeout, env_overrides=env_overrides)
        client._host = host
        return client

    def close(self):
        if self._deep is not None:self._deep.close()
        failures=[]
        for fixture in self.fixtures:
            if getattr(fixture,"before_sessions",False):
                try: fixture.close()
                except Exception as exc: failures.append(str(exc))
        for host in getattr(self, "_client_hosts", []):
            for client in list(getattr(host, "clients", [])):
                try: client.close()
                except Exception as exc: failures.append(str(exc))
        for session in list(self.sessions.values()):
            try: session.close()
            except Exception as exc: failures.append(str(exc))
        for fixture in self.fixtures:
            if not getattr(fixture,"before_sessions",False):
                try: fixture.close()
                except Exception as exc: failures.append(str(exc))
        self.fixtures.clear()
        if failures: raise LabError("CLEANUP_FAILED","One or more owned resources did not close cleanly",failures)
