"""Exercise the bounded native raised A/B/C reporting path."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    executable = sys.argv[1]
    compare = Path(__file__).with_name("plo4_weighted_raised_compare.py")
    with tempfile.TemporaryDirectory() as directory:
        reports = []
        for mode in ("A", "B"):
            path = Path(directory) / f"{mode}.log"
            run = subprocess.run([executable, "--solve-raises", mode, "1", "1"],
                                 text=True, capture_output=True)
            if run.returncode != 2 or "street raise player=" not in run.stdout:
                raise RuntimeError(f"{mode}: exit {run.returncode}\n{run.stdout}\n{run.stderr}")
            path.write_text(run.stdout)
            reports.append(path)
        result = subprocess.run([sys.executable, str(compare), *map(str, reports)],
                                text=True, capture_output=True)
        if result.returncode != 2:
            raise RuntimeError(f"comparison: exit {result.returncode}\n{result.stderr}")
        report = json.loads(result.stdout)
        if report["residuals_within_tolerance"] or not report["C"]["target_reach"]:
            raise RuntimeError("unexpected convergence or missing response reach")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
