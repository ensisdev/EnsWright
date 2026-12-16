"""Opt-in pytest integration: pytest -p enswright.pytest_plugin."""
import pytest
from .framework import Sandbox


def pytest_addoption(parser):
    group = parser.getgroup("enswright")
    group.addoption("--ew-runtime", "--rt-runtime", dest="ew_runtime", required=False)
    group.addoption("--ew-plugin", "--rt-plugin", dest="ew_plugin", action="append", default=[])
    group.addoption("--ew-java", "--rt-java", dest="ew_java", default=None)


@pytest.fixture
def enswright(request, tmp_path):
    runtime = request.config.getoption("ew_runtime")
    if not runtime:
        pytest.skip("--ew-runtime is required for a mock session")
    with Sandbox(
        runtime,
        request.config.getoption("ew_plugin"),
        root=tmp_path / "lab",
        java=request.config.getoption("ew_java"),
    ) as session:
        yield session
