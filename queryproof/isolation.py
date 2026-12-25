"""Compatibility alias for oddrow.isolation."""
import sys

from oddrow import isolation as _module

sys.modules[__name__] = _module
