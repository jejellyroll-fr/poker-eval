#!/bin/sh
# Compare complete PLO4 river solves with only the update backend changed.
set -eu
LC_ALL=C
export LC_ALL
if [ "$#" -ne 4 ]; then
    echo "usage: $0 /path/to/pe-plo4-certify new-output-directory combos iterations" >&2
    exit 2
fi
binary=$1
output=$2
combos=$3
iterations=$4
case "$combos:$iterations" in
    *[!0-9:]*|:*|*:|*:*:*) echo "combos and iterations must be positive integers" >&2; exit 2 ;;
esac
python3 - "$combos" "$iterations" <<'PYLIMIT'
import sys
combos, iterations = map(int, sys.argv[1:])
if not (1 <= combos <= 178365 and 1 <= iterations <= 100000):
    print("combos must be in 1..178365 and iterations in 1..100000", file=sys.stderr)
    raise SystemExit(2)
PYLIMIT
mkdir "$output"
if ! /usr/bin/time -p "$binary" --solve --probe-metrics --preset cfr+ --combos "$combos" \
    --max-iterations "$iterations" --update-backend cpu \
    > "$output/cpu.json" 2> "$output/cpu.time"; then
    cat "$output/cpu.time" >&2
    exit 1
fi
cuda_status=0
/usr/bin/time -p "$binary" --solve --probe-metrics --preset cfr+ --combos "$combos" \
    --max-iterations "$iterations" --update-backend cuda \
    > "$output/cuda.json" 2> "$output/cuda.stderr" || cuda_status=$?
python3 - "$output" "$cuda_status" <<'PYREPORT'
import json
import pathlib
import re
import sys

directory = pathlib.Path(sys.argv[1])
status = int(sys.argv[2])
def wall_seconds(name):
    match = re.search(r"^real\s+([0-9.]+)$", (directory / name).read_text(), re.MULTILINE)
    return float(match.group(1)) if match else None

cpu = json.loads((directory / "cpu.json").read_text())
cpu_wall = wall_seconds("cpu.time")
if cpu_wall is None:
    raise SystemExit("missing or invalid CPU process time")
report = {"schema": "pe-plo4-cuda-solve-comparison/v1", "issue": 239,
          "cpu": cpu, "cuda_exit_status": status,
          "scope": "deterministic generated PLO4 river ranges",
          "measurement": "fixed iterations; exact post-solve best response",
          "cpu_process_seconds": cpu_wall, "cuda_process_seconds": None,
          "process_speedup": None, "solve_speedup": None}
if status:
    report.update(cuda=None, parity=None,
                  reason=(directory / "cuda.stderr").read_text().strip())
else:
    cuda = json.loads((directory / "cuda.json").read_text())
    if (cpu["update_backend"] != "cpu_ref" or cuda["update_backend"] != "cuda"
            or cpu["iterations"] != cuda["iterations"]
            or not cpu["complete"] or not cuda["complete"]):
        raise SystemExit("solve results do not describe matched completed workloads")
    cpu_time = cpu["solve_seconds"]
    cuda_time = cuda["solve_seconds"]
    cuda_wall = wall_seconds("cuda.stderr")
    if cuda_wall is None:
        raise SystemExit("missing or invalid CUDA process time")
    report.update(cuda=cuda,
                  cuda_process_seconds=cuda_wall,
                  process_speedup=cpu_wall / cuda_wall if cpu_wall and cuda_wall else None,
                  solve_speedup=cpu_time / cuda_time if cuda_time > 0 else None,
                  parity={"absolute_exploitability_difference_mbb":
                          abs(cpu["exploitability_mbb_per_game"] -
                              cuda["exploitability_mbb_per_game"])})
(directory / "comparison.json").write_text(json.dumps(report, indent=2) + "\n")
PYREPORT
exit "$cuda_status"
