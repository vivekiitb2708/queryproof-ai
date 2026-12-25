"""Compatibility alias for oddrow.engine."""
import sys

from oddrow import engine as _module

sys.modules[__name__] = _module
