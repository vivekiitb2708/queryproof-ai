"""Compatibility alias for oddrow.catalog."""
import sys

from oddrow import catalog as _module

sys.modules[__name__] = _module
