"""Compatibility alias for oddrow.api."""
import sys

from oddrow import api as _module

if __name__ == "__main__":
    raise SystemExit(_module.main())
sys.modules[__name__] = _module
