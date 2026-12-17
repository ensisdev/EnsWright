"""Offline tests for the client-version table and its build-script wiring.

No network: table integrity, pinpoint values, unknown-version errors,
provision.py consistency for 1.21.4, and build_client_portable's
version parameter (signature + early CLI failure only).
"""
import importlib.util
import inspect
import subprocess
import sys
from pathlib import Path

import pytest

from enswright.client_versions import (
    CLIENT_VERSIONS,
    DEFAULT_CLIENT_VERSION,
    ClientVersion,
    get_client_version,
    supported_versions,
)
from enswright.errors import LabError

ROOT = Path(__file__).resolve().parents[1]
BUILD_SCRIPT = ROOT / "scripts" / "build_client_portable.py"

EXPECTED = {
    "1.20.4": dict(loader="0.20.1", yarn="1.20.4+build.3",
                   fabric_api="0.97.3+1.20.4", tiny_remapper="0.10.4",
                   status="experimental"),
    "1.21.4": dict(loader="0.20.1", yarn="1.21.4+build.8",
                   fabric_api="0.119.3+1.21.4", tiny_remapper="0.10.4",
                   status="supported"),
    "1.21.8": dict(loader="0.20.1", yarn="1.21.8+build.1",
                   fabric_api="0.136.1+1.21.8", tiny_remapper="0.10.4",
                   status="experimental"),
}


def load_build_module():
    spec = importlib.util.spec_from_file_location("build_client_portable", BUILD_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_table_integrity():
    assert set(CLIENT_VERSIONS) == set(EXPECTED)
    for version, row in CLIENT_VERSIONS.items():
        assert isinstance(row, ClientVersion)
        assert row.minecraft_version == version
        assert row.version == version
        for value in (row.loader, row.yarn, row.fabric_api, row.tiny_remapper, row.bridge_jar):
            assert value and value.strip()
        assert row.status in ("supported", "experimental")
        assert row.fabric_api.endswith("+" + version)
        assert row.yarn.startswith(version + "+build.")
        assert row.bridge_jar_name() == f"EnsWright-ClientBridge-{version}.jar"


def test_pinned_values():
    for version, expected in EXPECTED.items():
        row = get_client_version(version)
        for field, value in expected.items():
            assert getattr(row, field) == value, (version, field)


def test_default_and_supported_versions():
    assert DEFAULT_CLIENT_VERSION == "1.21.4"
    assert get_client_version().minecraft_version == "1.21.4"
    assert get_client_version(None).minecraft_version == "1.21.4"
    assert set(supported_versions()) == {"1.20.4", "1.21.4", "1.21.8"}
    assert supported_versions(status="supported") == ("1.21.4",)
    assert set(supported_versions(status="experimental")) == {"1.20.4", "1.21.8"}


def test_unknown_version_raises_coded_lab_error_listing_supported():
    with pytest.raises(LabError) as caught:
        get_client_version("9.9.9")
    error = caught.value
    assert error.code == "CLIENT_VERSION_UNSUPPORTED"
    message = str(error)
    assert "9.9.9" in message
    for version in EXPECTED:
        assert version in message
    assert error.details["supported"] == list(supported_versions())
    assert error.as_dict()["code"] == "CLIENT_VERSION_UNSUPPORTED"


def test_1214_row_consistent_with_provision_pins():
    # Import compatibility only; provision.py is not changed by Faz 5.
    from enswright import provision

    row = get_client_version("1.21.4")
    assert provision.FABRIC_API_RELEASES["1.21.4"] == row.fabric_api
    assert provision.BRIDGE_PATTERN == row.bridge_jar


def test_build_script_accepts_version_parameter(tmp_path):
    module = load_build_module()
    signature = inspect.signature(module.build)
    params = list(signature.parameters.values())
    assert [p.name for p in params[:3]] == ["cache", "java_home", "version"]
    assert params[2].default == DEFAULT_CLIENT_VERSION
    # Constants come from client_versions, not hard-coded pins.
    source = BUILD_SCRIPT.read_text(encoding="utf-8")
    assert "get_client_version" in source
    assert "client_version.loader" in source
    assert "client_version.fabric_api" in source
    assert "client_version.bridge_jar_name()" in source
    assert "0.16.10" not in source
    assert "EnsWright-ClientBridge-1.21.4.jar" not in source


def test_build_rejects_unknown_version_before_touching_cache(tmp_path):
    module = load_build_module()
    cache = tmp_path / "cache"
    with pytest.raises(LabError) as caught:
        module.build(cache, tmp_path / "missing-jdk", version="9.9.9")
    assert caught.value.code == "CLIENT_VERSION_UNSUPPORTED"
    assert not cache.exists()


def test_build_cli_rejects_unknown_version(tmp_path):
    result = subprocess.run(
        [sys.executable, str(BUILD_SCRIPT), "--version", "9.9.9",
         "--cache", str(tmp_path / "cache"), "--java-home", str(tmp_path / "jdk")],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode != 0
    output = result.stdout + result.stderr
    assert "9.9.9" in output
    assert "1.21.4" in output
