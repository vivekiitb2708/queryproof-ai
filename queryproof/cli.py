"""Compatibility alias for oddrow.cli."""
import sys

from oddrow import cli as _module

if __name__ == "__main__":
    raise SystemExit(_module.main())
sys.modules[__name__] = _module
