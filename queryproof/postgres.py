"""Compatibility alias for oddrow.postgres."""
import sys

from oddrow import postgres as _module

if __name__ == "__main__":
    raise SystemExit(_module.main())
sys.modules[__name__] = _module
