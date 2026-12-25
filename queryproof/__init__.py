"""Compatibility package: QueryProof AI is now OddRow. Import ``oddrow`` instead."""
import warnings

from oddrow import *  # noqa: F401,F403
from oddrow import __all__, __version__  # noqa: F401

warnings.warn("The 'queryproof' package is now 'oddrow'; the old name will be removed in 1.0.",
              FutureWarning, stacklevel=2)
