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


def native_lane_arguments(directory: Path, marker: str = "AsAhKdKc:1") -> list[str]:
    """Supply the complete lane invocation for a synthetic executable."""
    return [
        "--board", "AsKhQdJcTs", "--pot", "100", "--stack", "100",
        "--invested", "0", "--big-blind", "1", "--bet-fractions", "0.5",
        "--raise-fractions", "1", "--min-raise", "1", "--combos", "1",
        "--iterations", "1", "--exploitability-interval", "1", "--algorithm", "cfr",
        "--seed", "1", "--range0", marker, "--range1", "AsAhKdKc:1",
        "--tree-manifest", str(directory / "tree.json"),
        "--frozen-strategy", str(directory / "profile.json"),
    ]


def test_native_script_is_executable(tmp_path):
    path = native_script(tmp_path / "tool directory", "print('{}')")
    assert path.name == "pe-plo4-lane-a"
    assert os.access(path, os.X_OK)
    assert path.read_text(encoding="utf-8").splitlines() == [
        "#!" + sys.executable, "print('{}')",
    ]
