"""Local-only deterministic fault fixtures for plugin HTTP dependencies."""
from __future__ import annotations
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time


class HttpFixture:
    def __init__(self, responses):
        if not responses: raise ValueError("Provide at least one response")
        self.responses, self.requests = list(responses), []
        self.total_requests, self.closed = 0, False
        self._lock = threading.Lock()
        fixture = self
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self): self.respond()
            def do_POST(self): self.respond()
            def respond(self):
                try: length = int(self.headers.get("Content-Length", 0))
                except ValueError: self.send_error(400); return
                if not 0 <= length <= 1024 * 1024: self.send_error(413); return
                self.connection.settimeout(5)
                body = self.rfile.read(length)
                with fixture._lock:
                    index = fixture.total_requests
                    fixture.total_requests += 1
                    if len(fixture.requests) == 1000: fixture.requests.pop(0)
                    fixture.requests.append({"method": self.command, "path": self.path, "body": body[:16384].decode("utf-8", errors="replace"), "body_truncated": len(body) > 16384})
                    spec = fixture.responses[min(index, len(fixture.responses) - 1)]
                delay = spec.get("delay_ms", 0)
                if not 0 <= delay <= 10000: raise ValueError("delay_ms must be 0..10000")
                if delay: time.sleep(delay / 1000)
                if spec.get("disconnect"):
                    self.close_connection = True; return
                payload = spec.get("body", "")
                if not isinstance(payload, str): payload = json.dumps(payload)
                payload = payload.encode()
                self.send_response(spec.get("status", 200))
                self.send_header("Content-Type", spec.get("content_type", "application/json"))
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                try: self.wfile.write(payload)
                except (BrokenPipeError, ConnectionResetError): pass
            def log_message(self, *_): pass
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        if self.closed: return
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=2)
        self.closed = True

    def __enter__(self): return self
    def __exit__(self, *_): self.close()
