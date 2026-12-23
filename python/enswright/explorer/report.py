"""JSON for machines, one self-contained HTML page for people, and one replay file per finding."""
from __future__ import annotations
from html import escape
import json
from pathlib import Path

STYLE = """
:root{--bg:#f7f7f5;--card:#fff;--ink:#1d1f1e;--dim:#5f6663;--line:#dcdfdc;--bug:#b3261e;--review:#8a5a00;--info:#3d5a80;--ok:#2e6b3f}
@media(prefers-color-scheme:dark){:root{--bg:#151716;--card:#1e2120;--ink:#e8eae8;--dim:#a0a7a3;--line:#343937;--bug:#ff8a80;--review:#f0b95b;--info:#9dbfe6;--ok:#8fd19e}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,sans-serif}
main{max-width:920px;margin:0 auto;padding:32px 20px 64px}h1{font-size:1.7rem;margin:0 0 4px}h2{font-size:1.2rem;margin:40px 0 12px}
h3{font-size:1.05rem;margin:0;overflow-wrap:anywhere}.dim{color:var(--dim)}.totals{display:flex;flex-wrap:wrap;gap:8px 28px;margin:20px 0;padding:0;list-style:none}
.totals b{font-size:1.5rem;display:block;line-height:1.2}article{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:16px 18px;margin:12px 0}
.head{display:flex;gap:12px;align-items:baseline;justify-content:space-between}.score{font-weight:700;white-space:nowrap}.bug{color:var(--bug)}.review{color:var(--review)}.info{color:var(--info)}
ol,ul{padding-left:22px;margin:8px 0}code,pre{font:13px/1.5 ui-monospace,monospace}pre{overflow:auto;max-height:260px;background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:10px}
summary{cursor:pointer}svg{display:block;width:100%;max-width:420px;height:70px;margin:8px 0}polyline{fill:none;stroke:var(--review);stroke-width:2}
table{border-collapse:collapse;width:100%}td{border-top:1px solid var(--line);padding:6px 8px 6px 0;vertical-align:top;overflow-wrap:anywhere}td:first-child{color:var(--dim);width:220px}
"""


def _chart(samples) -> str:
    if len(samples) < 2:
        return ""
    ticks, counts = [s["tick"] for s in samples], [s["entities"] for s in samples]
    width, top = max(1, ticks[-1] - ticks[0]), max(1, *counts)
    points = " ".join(f"{(t - ticks[0]) / width * 400 + 5:.1f},{62 - c / top * 54:.1f}" for t, c in zip(ticks, counts))
    return (f'<svg viewBox="0 0 410 70" role="img" aria-label="Entities over time, from {counts[0]} to {counts[-1]}, peak {top}">'
            f'<polyline points="{points}"/></svg><p class="dim">Entities while nobody acted: {counts[0]} → {counts[-1]}, peak {top}, over {width} ticks</p>')


def _finding(f) -> str:
    tries = f["reproduced"]
    state = {"confirmed": f"Seen again in {tries.get('hits')} of {tries.get('attempts')} clean starts",
             "flaky": f"Seen again in only {tries.get('hits')} of {tries.get('attempts')} clean starts",
             "not-reproduced": f"Not seen again in {tries.get('attempts')} clean starts", "unconfirmed": "Not retried"}[f["status"]]
    if f["status"] == "confirmed":
        state += "; these steps are the shortest found" if tries.get("shortest_proven") else "; shortening stopped at its budget"
    evidence = {k: v for k, v in f["evidence"].items() if k != "samples"}
    text = evidence.pop("log", None) or evidence.pop("detail", None)
    return (f'<article><div class="head"><h3>{escape(f["title"])}</h3><span class="score {f["tier"]}">{f["score"]}/100</span></div>'
            f'<p class="dim">{escape(f["kind"])} · {escape(state)} · <code>{f["id"]}</code></p>'
            + (f'<p>Known event: {escape(f["known"])}</p>' if f["known"] else "")
            + "<ol>" + "".join(f"<li><code>{escape(s)}</code></li>" for s in f["steps_text"][:60]) + "</ol>"
            + (f'<p class="dim">and {len(f["steps_text"]) - 60} more steps in the replay file</p>' if len(f["steps_text"]) > 60 else "")
            + _chart(f["evidence"].get("samples", []))
            + "<ul>" + "".join(f'<li>{escape(r["why"])} <span class="dim">({r["points"]:+d})</span></li>' for r in f["reasons"] if r["points"]) + "</ul>"
            + (f"<details><summary>Log</summary><pre>{escape(str(text))}</pre></details>" if text else "")
            + (f"<details><summary>Measurements</summary><pre>{escape(json.dumps(evidence, indent=2, ensure_ascii=False, default=str))}</pre></details>" if evidence else "")
            + "</article>")


def html(report: dict) -> str:
    summary, cover = report["summary"], report["coverage"]
    totals = [(summary["bugs"], "confirmed, likely bugs"), (summary["review"], "to review"), (summary["known"], "known events"),
              (summary["observations"], "harmless observations"), (cover["steps"], "actions tried")]

    def section(title, items, empty):
        return f"<h2>{title}</h2>" + ("".join(_finding(f) for f in items) or f'<p class="dim">{empty}</p>')
    rows = [("Backend", report["target"]), ("Seed", report["seed"]), ("Clean starts", cover["episodes"] + cover["replays"]),
            ("Commands tried", f'{len(cover["commands_tried"])} of {cover["commands_known"]}'), ("Not tried", ", ".join(cover["commands_untried"][:60]) or "none"),
            ("Places visited", f'{cover["places_visited"]} of {cover["places_known"]}'), ("Distinct behaviours", cover["distinct_behaviours"]),
            ("Actions this backend cannot do", ", ".join(cover["actions_unavailable"]) or "none"),
            ("Errors already present at startup", "; ".join(report["baseline"]["startup_errors"][:20]) or "none")]
    return ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>EnsWright exploration</title><style>{STYLE}</style></head><body><main><h1>EnsWright exploration</h1>"
            '<p class="dim">What random players managed to break, most suspicious first.</p>'
            '<ul class="totals">' + "".join(f"<li><b>{n}</b>{escape(label)}</li>" for n, label in totals) + "</ul>"
            + section("Findings", report["findings"], "Nothing suspicious within this budget. That is not proof of a bug-free server.")
            + (section("Known events", report["known_events"], "") if report["known_events"] else "")
            + (f'<h2>Harmless observations</h2><details><summary>{len(report["observations"])} entries</summary>'
               + "".join(_finding(f) for f in report["observations"]) + "</details>" if report["observations"] else "")
            + "<h2>What was covered</h2><table>" + "".join(f"<tr><td>{escape(str(k))}</td><td>{escape(str(v))}</td></tr>" for k, v in rows) + "</table>"
            + "<h2>Limits</h2><ul>" + "".join(f"<li>{escape(str(n))}</li>" for n in [*report["notes"], *report["limits"]]) + "</ul></main></body></html>")


def write(report: dict, output) -> dict:
    output = Path(output)
    (output / "replays").mkdir(parents=True, exist_ok=True)
    replays = []
    for finding in [*report["findings"], *report["known_events"]]:
        path = output / "replays" / f"{finding['kind']}-{finding['id']}.json"
        path.write_text(json.dumps({"schema": "enswright.explore-replay/v1", "id": finding["id"], "title": finding["title"], "target": report["target"],
                                    "steps": finding["steps"]}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        replays.append(str(path))
    files = {"json": str(output / "explore-report.json"), "html": str(output / "explore-report.html"), "replays": replays}
    Path(files["json"]).write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    Path(files["html"]).write_text(html(report), encoding="utf-8")
    return files
