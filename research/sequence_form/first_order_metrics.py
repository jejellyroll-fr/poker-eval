"""Process-level diagnostics for optional reference benchmarks."""

import platform
from importlib.metadata import version
import sys


def peak_rss_bytes():
    try:
        import resource
    except ImportError:
        return None
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(rss if sys.platform == "darwin" else rss * 1024)


def environment():
    import numpy
    import scipy
    return {"python": platform.python_version(), "platform": platform.platform(),
            "numpy": numpy.__version__, "scipy": scipy.__version__,
            "open_spiel": version("open-spiel"),
            "precision": "float64", "peak_process_rss_bytes": peak_rss_bytes()}
