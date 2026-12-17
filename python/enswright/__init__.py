"""EnsWright: Playwright for Minecraft — agent-controlled Minecraft testing, 3D preview & profiling."""
from .lab import Lab, Session, Player, LiveObject
from .errors import LabError, CapabilityError
from .framework import Sandbox, Scenario, Suite, PluginTestCase
from .deep import DeepTest
from .api import EnsWright, expect, RealClientContext
from .telemetry_bus import StudioBus

__all__ = [
    "EnsWright",
    "expect",
    "RealClientContext",
    "StudioBus",
    "Lab",
    "Session",
    "Player",
    "LiveObject",
    "LabError",
    "CapabilityError",
    "Sandbox",
    "Scenario",
    "Suite",
    "PluginTestCase",
    "DeepTest",
]
__version__ = "1.0.0"
