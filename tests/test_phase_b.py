import json
from enswright.spark_plus import (
    analyze_samples,
    detect_leaks,
    diff_profiles,
    export_flamegraph_html,
    health_snapshot,
)
from enswright.studio import StudioServer
from enswright.trace import TraceRecorder, export_trace_html, inspect_trace
import urllib.request


def _sample_profile(sql_weight: float = 80.0):
    return {
        "metadata": {"interval": 4},
        "threads": [
            {
                "name": "Server thread",
                "times": [100.0],
                "children": [
                    {
                        "className": "dev.myplugin.economy.SqliteStorage",
                        "methodName": "saveBalance",
                        "times": [sql_weight],
                        "childrenRefs": [],
                        "tickMs": 72.0,
                    },
                    {
                        "className": "dev.myplugin.commands.HelpCommand",
                        "methodName": "onCommand",
                        "times": [10.0],
                        "childrenRefs": [],
                        "tickMs": 12.0,
                    },
                ],
            }
        ],
    }


def test_spark_plus_blocking_attribution_spikes_leaks_and_diff(tmp_path):
    h = health_snapshot({"tps": {"1m": 19.8}, "mspt": {"p95": 18.0}})
    assert h["healthy"] is True

    rep = analyze_samples(
        _sample_profile(80.0),
        only_ticks_over_ms=50.0,
        studio_root=tmp_path / "studio",
    )
    assert rep["schema"] == "enswright.spark-plus/v1"
    assert rep["passed"] is False
    assert any(a["code"] == "SYNC_SQL_ON_MAIN" for a in rep["blocking_alerts"])
    assert rep["plugin_attribution"][0]["package"] == "dev.myplugin.economy"

    html_path = export_flamegraph_html(rep, tmp_path / "flame.html")
    assert "SYNC_SQL_ON_MAIN" in open(html_path, encoding="utf-8").read()

    leaks = detect_leaks(
        [
            {"dev.myplugin.GuiSession": 100_000, "java.lang.String": 500_000},
            {"dev.myplugin.GuiSession": 1_500_000, "java.lang.String": 480_000},
            {"dev.myplugin.GuiSession": 3_200_000, "java.lang.String": 510_000},
        ],
        min_growth_bytes=1_000_000,
    )
    assert leaks["passed"] is False
    assert leaks["leak_suspects"][0]["class"] == "dev.myplugin.GuiSession"

    diff = diff_profiles(_sample_profile(20.0), _sample_profile(80.0), max_regression=0.25)
    assert diff["passed"] is False
    assert diff["regressions"][0]["symbol"] == "dev.myplugin.economy.SqliteStorage.saveBalance"


def test_trace_recorder_and_studio_endpoints(tmp_path):
    studio_root = tmp_path / "studio"
    analyze_samples(_sample_profile(20.0), studio_root=studio_root)

    rec = TraceRecorder("Shop Flow Trace", studio_root=studio_root)
    rec.record("command", {"cmd": "/shop"}, tick=1, player="Bot1")
    rec.record("gui", {"title": "Market", "size": 27}, tick=2, player="Bot1")
    rec.attach("note.txt", b"trace-attachment")
    saved = rec.save(tmp_path / "trace.zip")
    assert saved["frame_count"] == 2

    inspected = inspect_trace(saved["path"])
    assert inspected["manifest"]["schema"] == "enswright.trace/v1"
    assert len(inspected["frames"]) == 2
    html = export_trace_html(saved["path"], tmp_path / "trace.html")
    assert "Shop Flow Trace" in open(html, encoding="utf-8").read()

    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with StudioServer(root=studio_root, port=0) as srv:
        sparks = json.loads(op.open(srv.url + "api/profiles/spark", timeout=5).read())
        traces = json.loads(op.open(srv.url + "api/traces", timeout=5).read())
        assert len(sparks["profiles"]) >= 1
        assert len(traces["traces"]) >= 1
