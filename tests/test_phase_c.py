import json
import pytest
from enswright.cli import guide_payload
from enswright.crash_recovery import run_crash_recovery
from enswright.proxy_network import run_network_test
from enswright.preview3d import audit_gui_layout, load_scene


def test_preview3d_custom_model_data_bbmodel_anim_and_gui_audit():
    rp = load_scene({
        "textures": {"0": "item/diamond_sword"},
        "elements": [{"from": [4, 0, 4], "to": [12, 16, 12]}],
        "overrides": [{"predicate": {"custom_model_data": 1001}, "model": "item/fire_sword"}],
    })
    assert rp["custom_model_data_overrides"] == [{"custom_model_data": 1001, "model": "item/fire_sword"}]

    bb = load_scene({
        "meta": {"model_format": "free"},
        "elements": [{"name": "blade", "from": [0, 0, 0], "to": [4, 16, 4]}],
        "animations": [{"name": "swing", "length": 0.75, "loop": "loop", "animators": {"a": {}}}],
    })
    assert bb["animations"][0]["name"] == "swing"

    ok = audit_gui_layout({"title": "Shop", "size": 27, "items": [{"slot": 13, "font_offset": -16}]})
    assert ok["passed"] is True
    bad = audit_gui_layout({"title": "Broken", "size": 27, "items": [{"slot": 30}, {"slot": 1}, {"slot": 1}]})
    assert bad["passed"] is False
    codes = {i["code"] for i in bad["issues"]}
    assert {"SLOT_OUT_OF_BOUNDS", "DUPLICATE_SLOT"} <= codes


def test_guide_exposes_all_new_commands():
    g = guide_payload()
    for key in ("fuzz_plugin", "init_tests", "init_ci", "dev_watch", "spark_plus_profile", "trace_viewer", "proxy_network", "crash_recovery"):
        assert key in g["quick_commands"]


def test_network_validates_proxy_name(tmp_path):
    with pytest.raises(ValueError):
        run_network_test(proxy="invalid_proxy", accept_eula=True, output=tmp_path / "net", studio_root=tmp_path)


def test_real_velocity_paper_network_and_crash_recovery(tmp_path):
    # Live verification using cached Paper 1.21.4 + Velocity 3.4.0-SNAPSHOT in .enslab-downloads
    net = run_network_test(
        backends_spec=[{"name": "lobby", "family": "paper", "version": "1.21.4"}],
        proxy="velocity",
        proxy_version="3.4.0-SNAPSHOT",
        forwarding="modern",
        cache=".enslab-downloads",
        output=tmp_path / "net",
        accept_eula=True,
        fast=True,
        studio_root=tmp_path / "studio",
    )
    assert net["schema"] == "enswright.network/v1"
    assert net["passed"] is True

    crash = run_crash_recovery(
        "paper",
        "1.21.4",
        cache=".enslab-downloads",
        output=tmp_path / "crash",
        accept_eula=True,
        fast=True,
        studio_root=tmp_path / "studio",
    )
    assert crash["schema"] == "enswright.crash-recovery/v1"
    assert crash["passed"] is True
