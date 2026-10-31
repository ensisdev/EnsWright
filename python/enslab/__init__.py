"""EnsLab: agent-controlled Minecraft environments."""
from .lab import Lab, Session, Player, LiveObject
from .errors import LabError, CapabilityError

__all__ = ["Lab", "Session", "Player", "LiveObject", "LabError", "CapabilityError"]
__version__ = "0.10.0"

from .deep import DeepTest
__all__.append('DeepTest')
