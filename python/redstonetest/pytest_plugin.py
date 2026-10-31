"""Opt-in pytest integration: pytest -p redstonetest.pytest_plugin."""
import pytest
from . import Sandbox

def pytest_addoption(parser):
 group=parser.getgroup('redstonetest');group.addoption('--rt-runtime',required=False);group.addoption('--rt-plugin',action='append',default=[]);group.addoption('--rt-java',default=None)
@pytest.fixture
def redstone(request,tmp_path):
 runtime=request.config.getoption('--rt-runtime')
 if not runtime:pytest.skip('--rt-runtime is required for a mock session')
 with Sandbox(runtime,request.config.getoption('--rt-plugin'),root=tmp_path/'lab',java=request.config.getoption('--rt-java')) as session:yield session
