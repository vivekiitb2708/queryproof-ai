"""Compatibility alias for oddrow.plans."""
import sys

from oddrow import plans as _module

sys.modules[__name__] = _module
