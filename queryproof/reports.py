"""Compatibility alias for oddrow.reports."""
import sys

from oddrow import reports as _module

sys.modules[__name__] = _module
