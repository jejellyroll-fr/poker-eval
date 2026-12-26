"""Create a controlled POSIX native-tool stand-in for process tests."""
import os
import sys
from pathlib import Path

import pytest


def native_script(directory: Path, code: str) -> Path:
    if os.name == "nt":
        pytest.skip("Synthetic executable scripts require POSIX")
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "pe-plo4-lane-a"
    path.write_text("#!" + sys.executable + chr(10) + code + chr(10), encoding="utf-8")
    path.chmod(0o700)
    return path
