"""Playwright-style tick-by-tick Trace Recorder and portable ZIP / HTML viewer."""
from __future__ import annotations
import json
from pathlib import Path
import time
import zipfile
from .telemetry_bus import StudioBus


class TraceRecorder:
    """Record timestamped gameplay/server frames (chat, gui, scoreboard, tps, log, scene3d) and save to ZIP."""

    def __init__(self, title: str = "EnsWright Trace", *, studio_root: str | Path = ".enswright"):
        self.title = title
        self.studio_root = Path(studio_root)
        self.started_ms = int(time.time() * 1000)
        self.frames: list[dict] = []
        self.attachments: dict[str, bytes] = {}

    def record(self, kind: str, payload: dict | None = None, *, tick: int | None = None, player: str | None = None) -> dict:
        frame = {
            "index": len(self.frames),
            "ts_ms": int(time.time() * 1000),
            "elapsed_ms": int(time.time() * 1000) - self.started_ms,
            "kind": str(kind),
            "tick": tick,
            "player": player,
            "payload": payload or {},
        }
        self.frames.append(frame)
        return frame

    def attach(self, name: str, data: bytes) -> None:
        safe = Path(name).name
        self.attachments[f"assets/{safe}"] = data

    def save(self, out_zip: str | Path) -> dict:
        out = Path(out_zip).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        manifest = {
            "schema": "enswright.trace/v1",
            "title": self.title,
            "started_ms": self.started_ms,
            "frame_count": len(self.frames),
            "kinds": sorted({f["kind"] for f in self.frames}),
            "attachments": sorted(self.attachments.keys()),
        }
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
            z.writestr("frames.jsonl", "\n".join(json.dumps(f, ensure_ascii=False) for f in self.frames) + "\n")
            for rel, raw in self.attachments.items():
                z.writestr(rel, raw)

        StudioBus(self.studio_root).save_run(
            None,
            {
                "kind": "trace",
                "title": self.title,
                "status": "passed",
                "summary": {"frames": len(self.frames), "kinds": manifest["kinds"], "zip": str(out)},
                "frames": self.frames[:100],
            },
        )
        return {**manifest, "path": str(out)}


def inspect_trace(zip_path: str | Path) -> dict:
    """Read manifest and frames from a saved EnsWright trace ZIP."""
    p = Path(zip_path).resolve()
    with zipfile.ZipFile(p) as z:
        manifest = json.loads(z.read("manifest.json").decode("utf-8"))
        lines = z.read("frames.jsonl").decode("utf-8", errors="replace").splitlines()
        frames = [json.loads(ln) for ln in lines if ln.strip()]
    return {"manifest": manifest, "frames": frames, "path": str(p)}


def export_trace_html(zip_path: str | Path, out_html: str | Path) -> str:
    """Render a standalone HTML timeline scrubber from an EnsWright trace ZIP."""
    data = inspect_trace(zip_path)
    out = Path(out_html)
    out.parent.mkdir(parents=True, exist_ok=True)
    blob = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>EnsWright Trace Viewer</title>
<style>
body{{margin:0;background:#0d1117;color:#e6edf3;font:14px/1.5 system-ui,sans-serif;padding:24px}}
.card{{background:#161b22;border:1px solid #30363d;border-radius:10px;padding:16px;margin-bottom:16px}}
.frame{{padding:8px 10px;border-bottom:1px solid #21262d;cursor:pointer;font-family:monospace;font-size:12px}}
.frame:hover,.frame.active{{background:#1f2937}}
pre{{background:#0d1117;padding:12px;border-radius:8px;overflow:auto}}
</style></head><body>
<h1>EnsWright Trace Viewer</h1>
<div class="card"><input id="scrub" type="range" min="0" max="0" value="0" style="width:100%"><div id="meta"></div></div>
<div style="display:grid;grid-template-columns:1fr 1fr;gap:16px">
  <div class="card" id="list" style="max-height:420px;overflow:auto"></div>
  <div class="card"><h3>Frame Inspector</h3><pre id="detail"></pre></div>
</div>
<script>
const TRACE={blob};
const frames=TRACE.frames||[];
const scrub=document.getElementById('scrub');
scrub.max=Math.max(0,frames.length-1);
document.getElementById('meta').textContent=`${{TRACE.manifest.title}} — ${{frames.length}} frames`;
function show(idx){{
  scrub.value=idx;
  const f=frames[idx];
  document.getElementById('detail').textContent=JSON.stringify(f||{{}},null,2);
  document.querySelectorAll('.frame').forEach((el,i)=>el.classList.toggle('active',i===idx));
}}
document.getElementById('list').innerHTML=frames.map((f,i)=>`<div class="frame" onclick="show(${{i}})">#${{f.index}} +${{f.elapsed_ms}}ms [${{f.kind}}] ${{f.player||''}}</div>`).join('');
scrub.addEventListener('input',e=>show(Number(e.target.value)));
if(frames.length) show(0);
</script></body></html>"""
    out.write_text(html, encoding="utf-8")
    return str(out.resolve())
