from __future__ import annotations
import json
import queue
import threading
import time
import urllib.error
import urllib.request
from .errors import LabError, CapabilityError


def decode_response(value, request_id):
    if not isinstance(value, dict) or value.get("id") != request_id:
        raise LabError("PROTOCOL_ERROR", "Response id does not match request")
    if not value.get("ok"):
        err = value.get("error", {})
        cls = CapabilityError if err.get("code") == "UNSUPPORTED" else LabError
        raise cls(err.get("code", "REMOTE_ERROR"), err.get("message", "Remote failure"), err.get("details"))
    return value.get("result")


class StdioTransport:
    """One request at a time; plugin logs cannot corrupt the framed protocol."""
    def __init__(self, process, timeout=30, log=None):
        self.process, self.timeout, self.log = process, timeout, log
        self.responses = queue.Queue()
        self.lock = threading.Lock()
        self.counter = 0
        self.broken = False
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for line in self.process.stdout:
                if line.startswith("@enswright "):
                    try:
                        self.responses.put(json.loads(line[11:]))
                    except ValueError:
                        self.responses.put(LabError("PROTOCOL_ERROR", "Invalid runtime frame"))
                elif self.log:
                    self.log(line.rstrip())
        except UnicodeError as exc:
            self.responses.put(LabError("ENCODING_ERROR", "Runtime RPC stdout is not valid UTF-8", {"reason": str(exc)}))
        except OSError as exc:
            self.responses.put(LabError("TRANSPORT_FAILURE", "Runtime output read failed", {"reason": str(exc)}))
        finally:
            self.responses.put(LabError("PROCESS_EXITED", "Runtime closed its output"))

    def request(self, method, params=None):
        with self.lock:
            if self.broken:
                raise LabError("SESSION_BROKEN", "Restart the session after a transport failure")
            self.counter += 1
            req = {"id": self.counter, "method": method, "params": params or {}}
            try:
                self.process.stdin.write(json.dumps(req) + "\n")
                self.process.stdin.flush()
                result = self.responses.get(timeout=self.timeout)
            except (queue.Empty, BrokenPipeError, OSError) as exc:
                self.broken = True
                raise LabError("TRANSPORT_FAILURE", f"Runtime request failed: {method}") from exc
            if isinstance(result, Exception):
                self.broken = True
                raise result
            return decode_response(result, self.counter)


_LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class HttpTransport:
    def __init__(self, port, token, timeout=30):
        if not isinstance(port, int) or not 0 < port < 65536:
            raise ValueError("Invalid bridge port")
        self.url = f"http://127.0.0.1:{port}/rpc"
        self.token, self.timeout = token, timeout
        self.counter, self.lock = 0, threading.Lock()

    def request(self, method, params=None):
        with self.lock:
            self.counter += 1
            data = json.dumps({"id": self.counter, "method": method, "params": params or {}}).encode()
            request = urllib.request.Request(self.url, data=data, headers={
                "Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
            try:
                with _LOCAL_OPENER.open(request, timeout=self.timeout) as response:
                    value = json.load(response)
            except (OSError, ValueError, urllib.error.URLError) as exc:
                raise LabError("TRANSPORT_FAILURE", f"Bridge request failed: {method}: {exc}") from exc
            return decode_response(value, self.counter)

    def wait_ready(self, process=None, timeout=90):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if process is not None and process.poll() is not None:
                raise LabError("PROCESS_EXITED", "Process exited before bridge became ready")
            try:
                return self.request("capabilities")
            except LabError as exc:
                if exc.code != "TRANSPORT_FAILURE":
                    raise
                time.sleep(.2)
        raise LabError("START_TIMEOUT", "Bridge did not become ready")
