"""Shared live telemetry bus for EnsWright Studio (runs, events, and 3D scenes)."""
from __future__ import annotations
import json
from pathlib import Path
import threading
import time
import uuid
from .timeline import scrub

_LOCK = threading.RLock()


class StudioBus:
    def __init__(self, root: str | Path = ".enswright"):
        self.root = Path(root).resolve()
        self.studio_dir = self.root / "studio"
        self.runs_dir = self.studio_dir / "runs"
        self.scenes_dir = self.studio_dir / "scenes3d"
        self.events_path = self.studio_dir / "events.jsonl"
        self._seq_path = self.studio_dir / "seq.txt"
        self.studio_dir.mkdir(parents=True, exist_ok=True)
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.scenes_dir.mkdir(parents=True, exist_ok=True)

    def _next_seq(self) -> int:
        current = 0
        if self._seq_path.exists():
            try:
                current = int(self._seq_path.read_text(encoding="utf-8").strip() or "0")
            except ValueError:
                current = 0
        elif self.events_path.exists():
            try:
                lines = [ln for ln in self.events_path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
                if lines:
                    current = int(json.loads(lines[-1]).get("seq", len(lines)))
            except (OSError, ValueError):
                current = 0
        nxt = current + 1
        self._seq_path.write_text(str(nxt), encoding="utf-8")
        return nxt

    def emit(self, kind: str, payload: dict | None = None, *, run_id: str | None = None, level: str = "info") -> dict:
        with _LOCK:
            event = {
                "seq": self._next_seq(),
                "ts_ms": int(time.time() * 1000),
                "kind": kind,
                "level": level,
                "run_id": run_id,
                "payload": scrub(payload or {}),
            }
            with self.events_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
            return event

    def read_events(self, after_seq: int = 0, limit: int = 500) -> list[dict]:
        if not self.events_path.exists():
            return []
        out: list[dict] = []
        with _LOCK:
            for line in self.events_path.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if int(item.get("seq", 0)) > after_seq:
                    out.append(item)
        return out[-limit:] if len(out) > limit else out

    def save_run(self, run_id: str | None, data: dict) -> dict:
        ident = (run_id or uuid.uuid4().hex).replace("/", "_").replace("\\", "_")
        payload = {
            "id": ident,
            "updated_ms": int(time.time() * 1000),
            **scrub(data),
        }
        target = self.runs_dir / f"{ident}.json"
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(target)
        self.emit(
            "run.saved",
            {"id": ident, "kind": payload.get("kind"), "status": payload.get("status"), "title": payload.get("title")},
            run_id=ident,
            level="error" if payload.get("status") == "failed" else "info",
        )
        return payload

    def list_runs(self, limit: int = 100) -> list[dict]:
        rows: list[dict] = []
        for path in self.runs_dir.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                rows.append({
                    "id": data.get("id", path.stem),
                    "kind": data.get("kind", "run"),
                    "status": data.get("status", "unknown"),
                    "title": data.get("title", path.stem),
                    "started_ms": data.get("started_ms") or data.get("updated_ms"),
                    "updated_ms": data.get("updated_ms", 0),
                    "duration_ms": data.get("duration_ms"),
                    "summary": data.get("summary", {}),
                })
            except (OSError, ValueError):
                continue
        rows.sort(key=lambda r: r.get("updated_ms") or 0, reverse=True)
        return rows[:limit]

    def get_run(self, run_id: str) -> dict:
        clean = Path(run_id).name
        target = (self.runs_dir / f"{clean}.json").resolve()
        if not target.is_relative_to(self.runs_dir.resolve()) or not target.is_file():
            raise KeyError(f"Unknown run: {run_id}")
        return json.loads(target.read_text(encoding="utf-8"))

    def save_scene3d(self, scene_id: str | None, data: dict) -> dict:
        ident = (scene_id or uuid.uuid4().hex[:12]).replace("/", "_").replace("\\", "_")
        payload = {
            "id": ident,
            "updated_ms": int(time.time() * 1000),
            **scrub(data),
        }
        target = self.scenes_dir / f"{ident}.json"
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(target)
        self.emit(
            "scene3d.saved",
            {
                "id": ident,
                "title": payload.get("title"),
                "parts": len(payload.get("parts", [])),
                "frame_count": len(payload.get("frames", [])) if isinstance(payload.get("frames"), list) else 1,
                "sheet": payload.get("sheet"),
            },
            run_id=ident,
        )
        return payload

    def list_scenes3d(self, limit: int = 100) -> list[dict]:
        rows: list[dict] = []
        for path in self.scenes_dir.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                rows.append({
                    "id": data.get("id", path.stem),
                    "title": data.get("title", path.stem),
                    "updated_ms": data.get("updated_ms", 0),
                    "parts": len(data.get("parts", [])),
                    "frame_count": len(data.get("frames", [])) if isinstance(data.get("frames"), list) else 1,
                    "analysis": data.get("analysis", {}),
                    "sheet": data.get("sheet"),
                    "html": data.get("html"),
                })
            except (OSError, ValueError):
                continue
        rows.sort(key=lambda r: r.get("updated_ms") or 0, reverse=True)
        return rows[:limit]

    def get_scene3d(self, scene_id: str) -> dict:
        clean = Path(scene_id).name
        target = (self.scenes_dir / f"{clean}.json").resolve()
        if not target.is_relative_to(self.scenes_dir.resolve()) or not target.is_file():
            raise KeyError(f"Unknown 3D scene: {scene_id}")
        return json.loads(target.read_text(encoding="utf-8"))
