"""Summarize repeated native empirical games without claiming full-deck BR."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import struct
import subprocess  # nosec B404: local CLI execution

HERE = Path(__file__).resolve().parent
FIXTURES = ("five-player-bomb-smoke-v1.json", "six-player-plo4-smoke-v1.json")


def study(binary, samples, seeds, *, streets=1, capacity=256, max_br_nodes=10000000,
          extended=False, fold_or_allin=False, fixtures=FIXTURES):
    if (type(samples) is not int or not 1 <= samples <= 4096 or not seeds
            or any(type(seed) is not int or not 0 <= seed < 2**64 for seed in seeds)
            or len(set(seeds)) != len(seeds) or type(streets) is not int or streets not in (1, 3)
            or type(capacity) is not int or not 1 <= capacity <= 256
            or type(max_br_nodes) is not int or not 1 <= max_br_nodes < 2**64
            or type(fold_or_allin) is not bool or not fixtures or len(set(fixtures)) != len(fixtures)):
        raise ValueError("invalid study samples, seeds, streets or resource limits")
    extended = extended or streets != 1 or capacity != 256 or max_br_nodes != 10000000 or fold_or_allin
    rows = []
    for name in fixtures:
        fixture = HERE / name
        runs = []
        for seed in seeds:
            command = [str(binary), "--fixture", str(fixture), "--samples", str(samples), "--seed", str(seed),
                       "--streets", str(streets), "--capacity", str(capacity),
                       "--max-br-nodes", str(max_br_nodes), "--fold-or-allin", str(int(fold_or_allin))]
            # The caller selects the local executable. Arguments are passed without a shell.
            result = subprocess.run(command, check=False, capture_output=True, text=True)  # nosemgrep # nosec B603
            if result.returncode:
                raise ValueError(f"{name} seed {seed}: {result.stderr.strip() or 'native study refused'}")
            report = json.loads(result.stdout)
            if report["schema"] != "pe-multiboard-sampled-report/v1":
                raise ValueError("unexpected report schema")
            if (report.get("fold_or_allin", False) is not fold_or_allin or
                    report["seed"] != seed or report["samples"] != samples or report["streets"] != streets
                    or report["max_br_nodes"] != max_br_nodes or not report["players"]
                    or report["distinct_deals"] != len(report["deals"])
                    or not 1 <= len(report["deals"]) <= capacity
                    or sum(d["weight"] for d in report["deals"]) != samples):
                raise ValueError("native report does not match study parameters")
            fixture_data = json.loads(fixture.read_text(encoding="utf-8"))
            if (len(report["players"]) != len(fixture_data["stacks"]) or
                    report["variant"] != fixture_data["variant"] or report["stacks"] != fixture_data["stacks"]
                    or report["button"] != fixture_data["button"] or report["ante"] != fixture_data["ante"]):
                raise ValueError("native game differs from fixture")
            for seat, player in enumerate(report["players"]):
                if (player["seat"] != seat or not all(math.isfinite(player[k]) for k in
                        ("policy_ev", "br_ev", "br_gap")) or player["br_gap"] < -1e-10
                        or not math.isclose(player["br_ev"] - player["policy_ev"], player["br_gap"],
                                            rel_tol=1e-9, abs_tol=1e-8)):
                    raise ValueError("invalid native player result")
            if abs(sum(p["policy_ev"] for p in report["players"])) > 1e-8:
                raise ValueError("native policy values do not conserve utility")
            deals = json.dumps(report["deals"], sort_keys=True, separators=(",", ":")).encode()
            runs.append({"seed": seed, "distinct_deals": report["distinct_deals"],
                         "deals_sha256": hashlib.sha256(deals).hexdigest(),
                         "footprint_bytes": report["footprint_bytes"], "players": report["players"]})
            if extended:
                runs[-1].update(deals=report["deals"], schedule=report["schedule"],
                                private=report["private"], variant=report["variant"], limit=report["limit"])
        ranges = []
        for p in range(len(runs[0]["players"])):
            gaps = [run["players"][p]["br_gap"] for run in runs]
            ranges.append({"seat": p, "mean_br_gap": sum(gaps) / len(gaps),
                           "min_br_gap": min(gaps), "max_br_gap": max(gaps)})
        rows.append({"fixture": name, "fixture_sha256": hashlib.sha256(fixture.read_bytes()).hexdigest(),
                     "runs": runs, "gap_ranges": ranges})
    result = {"schema": "pe-multiboard-sampled-study/v1", "samples_per_run": samples,
            "platform": {"system": platform.system(), "machine": platform.machine(),
                         "pointer_bits": struct.calcsize("P") * 8},
            "scope": "exact BR within each empirical flop game; no full-deck certificate",
            "fixtures": rows}
    if extended:
        result.update(schema="pe-multiboard-sampled-study/v2", streets=streets,
                      capacity=capacity, max_br_nodes=max_br_nodes,
                      binary_sha256=hashlib.sha256(Path(binary).read_bytes()).hexdigest(),
                      scope=f"exact BR within each empirical {streets}-street game; no full-deck certificate")
    if fold_or_allin:
        result.update(schema="pe-multiboard-sampled-study/v3", fold_or_allin=True)
    return result


def compare_restriction(binary, samples, seeds, *, streets=1, capacity=256, max_br_nodes=10000000):
    """Compare two legal trees on identical sampled deals and fixed private hands."""
    fixtures = ("five-player-fold-or-allin-v1.json", FIXTURES[1])
    options = dict(streets=streets, capacity=capacity, max_br_nodes=max_br_nodes,
                   extended=True, fixtures=fixtures)
    ordinary = study(binary, samples, seeds, **options)
    restricted = study(binary, samples, seeds, fold_or_allin=True, **options)
    comparisons = []
    for a, b in zip(ordinary["fixtures"], restricted["fixtures"], strict=True):
        if a["fixture_sha256"] != b["fixture_sha256"]:
            raise ValueError("fixture changed between restriction runs")
        paired = []
        for x, y in zip(a["runs"], b["runs"], strict=True):
            if any(x[k] != y[k] for k in ("seed", "deals_sha256", "deals", "private", "schedule", "variant")):
                raise ValueError("restriction runs do not share the same sampled game")
            seats = []
            for p, q in zip(x["players"], y["players"], strict=True):
                if p["seat"] != q["seat"]:
                    raise ValueError("restriction seat identities differ")
                seats.append({"seat": p["seat"], **{key + "_change": q[key] - p[key]
                              for key in ("policy_ev", "br_ev", "br_gap")}})
            paired.append({"seed": x["seed"], "seats": seats})
        ranges = []
        for seat in range(len(paired[0]["seats"])):
            metrics = {}
            for key in ("policy_ev_change", "br_ev_change", "br_gap_change"):
                values = [run["seats"][seat][key] for run in paired]
                metrics[key] = {"mean": sum(values) / len(values), "min": min(values), "max": max(values)}
            ranges.append({"seat": seat, **metrics})
        comparisons.append({"fixture": a["fixture"], "paired_runs": paired, "seat_ranges": ranges})
    return {"schema": "pe-multiboard-restriction-comparison/v1", "ordinary": ordinary,
            "restricted": restricted, "comparisons": comparisons,
            "scope": "restricted minus ordinary on matched empirical deals; descriptive seed ranges only"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--samples", type=int, default=256)
    parser.add_argument("--seeds", type=int, nargs="+", default=[123, 456, 789])
    parser.add_argument("--streets", type=int, choices=(1, 3), default=1)
    parser.add_argument("--capacity", type=int, default=256)
    parser.add_argument("--max-br-nodes", type=int, default=10000000)
    parser.add_argument("--compare-restriction", action="store_true")
    args = parser.parse_args()
    try:
        operation = compare_restriction if args.compare_restriction else study
        result = operation(args.binary.resolve(strict=True), args.samples, args.seeds, streets=args.streets,
                           capacity=args.capacity, max_br_nodes=args.max_br_nodes)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(2, f"multi-board study: {error}\n")
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
