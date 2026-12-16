from pathlib import Path
from enswright.devwatch import snapshot_tree, watch_dev
from enswright.fuzzer import FUZZ_PAYLOADS, GUI_DUPE_STRATEGIES, fuzz_artifact
from enswright.scaffold import init_ci, init_tests


def test_fuzz_artifact_on_reference_plugin(tmp_path):
    out_json = tmp_path / "fuzz-report.json"
    rep = fuzz_artifact(
        "dist/EnsWright-Reference.jar",
        commands=["rtref"],
        gui_command="rtref",
        max_payloads=4,
        output=out_json,
        studio_root=tmp_path / "studio",
    )
    assert rep["schema"] == "enswright.fuzz/v1"
    assert rep["passed"] is True
    assert rep["cases_run"] == 4 + len(GUI_DUPE_STRATEGIES)
    assert len(FUZZ_PAYLOADS) >= 10
    assert out_json.is_file()


def test_scaffold_init_and_ci(tmp_path):
    res = init_tests("dist/EnsWright-Reference.jar", out_dir=tmp_path / "tests")
    assert res["schema"] == "enswright.init/v1"
    assert res["plugin"] == "EnsWrightReference"
    gen = Path(res["generated"])
    assert gen.is_file()
    txt = gen.read_text(encoding="utf-8")
    assert "from enswright import EnsWright, expect" in txt
    assert "rtref" in txt

    ci = init_ci(tmp_path / ".github" / "workflows" / "enswright.yml")
    assert ci["schema"] == "enswright.ci-init/v1"
    ci_path = Path(ci["path"])
    assert ci_path.is_file()
    assert "enswright matrix" in ci_path.read_text(encoding="utf-8")


def test_devwatch_snapshot_and_once_cycle(tmp_path):
    snap = snapshot_tree(["examples"])
    assert any("demo_enswright.py" in k for k in snap)
    res = watch_dev(
        ["examples"],
        "examples/demo_enswright.py",
        once=True,
        root=tmp_path / "studio",
    )
    assert res["schema"] == "enswright.dev-watch/v1"
    assert res["passed"] is True
    assert res["cycles"] == 1
