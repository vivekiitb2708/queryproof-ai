"""Compatibility alias for oddrow.batch."""
import sys

from oddrow import batch as _module

sys.modules[__name__] = _module
