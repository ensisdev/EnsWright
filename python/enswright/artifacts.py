from __future__ import annotations
import html
import json
from pathlib import Path


def render_inventory(snapshot, path):
    """Semantic preview; explicitly not a Minecraft/resource-pack renderer."""
    items = {int(item["slot"]): item for item in snapshot.get("items", [])}
    size = int(snapshot.get("size", 0))
    if not 0 <= size <= 256:
        raise ValueError("Invalid inventory size")
    cells = []
    for slot in range(size):
        item = items.get(slot, {})
        title = item.get("name") or item.get("material", "")
        tip = json.dumps(item, ensure_ascii=False, indent=2)
        cells.append(f'<div class="slot" title="{html.escape(tip, quote=True)}"><small>{slot}</small>'
                     f'<b>{html.escape(str(title))}</b><span>{html.escape(str(item.get("material", "")))}</span>'
                     f'<em>{html.escape(str(item.get("amount", "")))}</em></div>')
    text = '<!doctype html><meta charset="utf-8"><title>EnsWright Inventory</title><style>' \
        'body{background:#101117;color:#ededf5;font:15px system-ui;padding:32px}' \
        'main{max-width:900px;margin:auto}.grid{display:grid;grid-template-columns:repeat(9,1fr);gap:5px}' \
        '.slot{background:#292b36;border:2px solid #444756;min-height:78px;padding:7px;position:relative;overflow:hidden}' \
        'small,span{display:block;color:#a6a8b8;font-size:10px}b{font-size:11px;overflow-wrap:anywhere}' \
        'em{position:absolute;right:5px;bottom:3px}p{color:#a6a8b8}</style><main>' \
        f'<h1>{html.escape(str(snapshot.get("title", "Inventory")))}</h1>' \
        '<p>Semantic preview · material labels · no resource-pack or pixel accuracy</p>' \
        '<div class="grid">' + ''.join(cells) + '</div></main>'
    Path(path).write_text(text, encoding="utf-8")
    return str(Path(path).resolve())


def write_report(report, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    escaped = html.escape(json.dumps(report, ensure_ascii=False, indent=2))
    (directory / "report.html").write_text('<!doctype html><meta charset="utf-8"><title>EnsWright report</title>'
        '<style>body{background:#11131b;color:#e3e5f0;font:14px ui-monospace,monospace;padding:32px}'
        'pre{white-space:pre-wrap;overflow-wrap:anywhere}h1{font-family:system-ui;color:#b6a1ff}</style>'
        '<h1>EnsWright execution evidence</h1><pre>' + escaped + '</pre>', encoding="utf-8")
    return str((directory / "report.json").resolve())
