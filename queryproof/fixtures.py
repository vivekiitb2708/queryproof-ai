"""Compatibility alias for oddrow.fixtures."""
import sys

from oddrow import fixtures as _module

sys.modules[__name__] = _module
