"""Independent, fixture-based SQLite verification."""
from .diff import diff
from .engine import verify
__version__ = "0.5.0.dev0"
__all__ = ["diff", "verify"]
