"""DeepTest: persistent parallel experiments, bounded resource scheduling and evidence."""
from .engine import DeepTest
from .planning import discover,generate,plan
__all__=['DeepTest','discover','generate','plan']
