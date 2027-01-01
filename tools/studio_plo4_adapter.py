"""Generate and execute bounded synthetic PLO4 studies for Studio batch runs."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess  # nosec B404
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(__file__).resolve()


def binary_name(name):
    return name + (".exe" if sys.platform == "win32" else "")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def number(value, positive=True):
    if type(value) not in (int, float) or not math.isfinite(value) or (value <= 0 if positive else value < 0):
        raise ValueError("invalid numeric value")
    return str(value)


def validate(config):
    if config.get("schema") != "pe-studio-plo4-board/v1":
        raise ValueError("unsupported board configuration")
    board = config["board"]
    cards = [board[i:i+2] for i in range(0, len(board), 2)]
    if len(board) != 10 or len(set(cards)) != 5 or any(not re.fullmatch(r"[2-9TJQKA][cdhs]", c) for c in cards):
        raise ValueError("invalid river board")
    ranges = config["ranges"]
    if len(ranges) != 2:
        raise ValueError("two ranges required")
    for rows in ranges:
        if not 1 <= len(rows) <= 512:
            raise ValueError("Studio supports 1..512 explicit combos per seat")
        seen = set()
        for row in rows:
            hand = row["hand"]
            hole = [hand[i:i+2] for i in range(0, len(hand), 2)]
            key = frozenset(hole)
            if (len(hand) != 8 or len(key) != 4 or key & set(cards) or key in seen or
                    any(not re.fullmatch(r"[2-9TJQKA][cdhs]", c) for c in hole)):
                raise ValueError("invalid or duplicate private hand")
            seen.add(key)
            number(row["weight"])
    for key in ("pot", "stack", "big_blind", "min_raise", "target_percent"):
        number(config[key])
    for key in ("bet_fractions", "raise_fractions"):
        values = config[key]
        if not isinstance(values, list) or not values or len(values) > 4:
            raise ValueError("invalid betting fractions")
        for value in values:
            number(value)
            if value > 1:
                raise ValueError("PLO fraction exceeds pot")
    for key in ("iterations", "seed"):
        if type(config[key]) is not int or config[key] < (1 if key == "iterations" else 0):
            raise ValueError("invalid iteration or seed")
    if type(config.get("memory_budget_bytes")) is not int or config["memory_budget_bytes"] <= 0:
        raise ValueError("invalid memory budget")
    if not re.fullmatch(r"[0-9a-f]{40}", config["source_commit"]):
        raise ValueError("source_commit must be a full revision")
    for key in ("lane", "certify"):
        path = Path(config[key])
        expected = binary_name("pe-plo4-lane-a" if key == "lane" else "pe-plo4-certify")
        if not path.is_absolute() or path.name != expected or not path.is_file() or digest(path) != config[key + "_sha256"]:
            raise ValueError("native binary identity differs")
    return config


def range_text(rows):
    return ",".join(row["hand"] + ":" + str(row["weight"]) for row in rows)


def lane_args(c):
    return [c["lane"], "--board", c["board"], "--pot", str(c["pot"]),
            "--stack", str(c["stack"]), "--invested", "0", "--big-blind", str(c["big_blind"]),
            "--min-raise", str(c["min_raise"]),
            "--bet-fractions", ",".join(map(str, c["bet_fractions"])),
            "--raise-fractions", ",".join(map(str, c["raise_fractions"])),
            "--range0", range_text(c["ranges"][0]), "--range1", range_text(c["ranges"][1]),
            "--iterations", str(c["iterations"]), "--seed", str(c["seed"]),
            "--algorithm", "dcfr", "--precision", "f64"]


def preflight(c, budget, cancelled=lambda: False):
    command = lane_args(c) + ["--preflight-only", "--preflight-host-bytes", str(budget),
                               "--frozen-strategy", "unused"]
    # nosemgrep
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)  # nosec B603
    with process:
        deadline = time.monotonic() + 60
        try:
            while True:
                if cancelled():
                    raise InterruptedError("Preview cancelled")
                if time.monotonic() >= deadline:
                    raise TimeoutError("Native preflight timed out")
                try:
                    stdout, stderr = process.communicate(timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    if process.returncode:
        raise ValueError("native preflight refused: " + (stderr or stdout)[:500])
    report = json.loads(stdout)
    if report.get("schema") != "pe-plo4-lane-a-preflight/v1" or report.get("verdict") != "fits":
        raise ValueError("native preflight did not certify the estimate")
    return report


def solve(path, expected, output, profile):
    if digest(path) != expected:
        raise ValueError("board configuration changed")
    c = validate(read(path))
    tree = profile + ".tree.json"
    native = output + ".native.json"
    command = lane_args(c) + ["--preflight-host-bytes", str(c["memory_budget_bytes"]),
                             "--tree-manifest", tree, "--frozen-strategy", profile, "--output", native]
    # nosemgrep
    subprocess.run(command, check=True)  # nosec B603
    report = read(native)
    write(output, {"quality": {"metric": "exploitability_percent_of_pot",
          "direction": "lower_is_better", "estimate": 100 * report["metrics"]["exploitability_chips"] / c["pot"],
          "target": c["target_percent"], "method": "exact frozen PLO4 river BR"}})


def verify(path, expected, profile, output, solver_output):
    if digest(path) != expected:
        raise ValueError("board configuration changed")
    c = validate(read(path))
    command = [c["certify"], "--tree-manifest", profile + ".tree.json",
        "--frozen-strategy", profile, "--range0", range_text(c["ranges"][0]),
        "--range1", range_text(c["ranges"][1])]
    # nosemgrep
    result = subprocess.run(command, capture_output=True, text=True, check=True)  # nosec B603
    cert = json.loads(result.stdout)
    tree = read(profile + ".tree.json")
    frozen = read(profile)
    native = read(solver_output + ".native.json")
    quality = read(solver_output)["quality"]
    if (cert.get("verdict") != "certified" or not cert.get("converged") or
            cert["tree_hash"] != tree["tree_hash"] or cert["strategy_hash"] != frozen["strategy_hash"] or
            cert["range_hashes"] != native["range_hashes"] or cert["averaging"] != "average_policy" or
            not math.isclose(cert["nashconv"]["chips"], native["metrics"]["nash_conv"], abs_tol=1e-8) or
            not math.isclose(cert["exploitability"]["percent_of_reference_pot"], quality["estimate"], abs_tol=1e-8)):
        raise ValueError("independent certificate does not match the frozen solve")
    write(output, {"status": "verified", "verifier": "pe-plo4-certify",
                   "limitations": ["Exact only for the declared finite river game."],
                   "certificate": cert})


def prepare(plan, destination, binaries, budget):
    plan = Path(plan).resolve(strict=True)
    destination = Path(destination).absolute()
    binaries = Path(binaries).resolve(strict=True)
    if destination.exists() and any(destination.iterdir()):
        raise ValueError("choose a fresh input directory")
    if destination != destination.resolve():
        raise ValueError("unsafe input directory")
    doc = read(plan)
    if doc.get("schema") != "pe-studio-board-plan/v1":
        raise ValueError("unsupported study plan")
    destination.mkdir(parents=True, exist_ok=True)
    jobs = []
    for index, entry in enumerate(doc["boards"]):
        if not entry.get("enabled", True):
            continue
        c = dict(entry)
        c.pop("enabled", None)
        c["schema"] = "pe-studio-plo4-board/v1"
        c["memory_budget_bytes"] = int(budget)
        for key, name in (("lane", "pe-plo4-lane-a"), ("certify", "pe-plo4-certify")):
            c[key] = str(binaries / binary_name(name))
            c[key + "_sha256"] = digest(c[key])
        validate(c)
        stem = "board-" + str(index)
        config = destination / (stem + ".json")
        write(config, c)
        sha = digest(config)
        game = destination / (stem + "-game.json")
        board = [c["board"][i:i+2] for i in range(0, 10, 2)]
        write(game, {"schema": "pe-benchmark-game/v1", "game_id": stem, "track": "A",
            "rules": {"variant": "PLO4", "deck": "standard 52", "hole_cards": 4,
                      "board_cards": 5, "betting_structure": "pot-limit river"},
            "players": [{"position": str(i), "stack": c["stack"]} for i in range(2)],
            "ranges": c["ranges"], "state": {"street": "river", "board": board,
                "pot": c["pot"], "next_to_act": 1},
            "payoff": {"units": "chips", "rake": 0, "zero_sum": True},
            "action_tree": {"format": "studio-plo4-config/v1", "sha256": sha, "artifact": str(config)},
            "precision": "f64", "abstraction": {"kind": "none"},
            "normalization": {"range_weights": "raw", "utility": "chips"},
            "oracle": {"available": True, "method": "independent exact PLO4 river BR"}})
        spec = destination / (stem + "-command.json")
        common = [sys.executable, str(SCRIPT)]
        write(spec, {"schema": "pe-benchmark-command/v1", "run_id": stem,
            "game_manifest": str(game), "solver": {"name": "pe-plo4-lane-a", "version": "studio/v1",
                "commit": c["source_commit"], "algorithm": "dcfr", "parameters": {"config_sha256": sha}},
            "conditions": {"hardware": {"cpu": "local", "os": sys.platform}, "threads": 1,
                "precision": "f64", "seed": c["seed"], "temperature": "cold"},
            "command": common + ["solve", str(config), sha, "{solver_output}", "{strategy_artifact}"],
            "solver_output": "solver.json", "strategy_artifact": "strategy.json",
            "verifier_command": common + ["verify", str(config), sha, "{strategy_artifact}",
                                          "{verifier_output}", "{solver_output}"],
            "verifier_output": "verifier.json", "stop_cause": "iteration_limit"})
        jobs.append({"label": stem, "command_spec": str(spec), "weight": 1})
    if not jobs:
        raise ValueError("no enabled boards")
    campaign = destination / "campaign.json"
    write(campaign, {"schema": "pe-solver-batch-campaign/v1", "campaign_id": "studio-boards",
                     "workers": 1, "max_total_threads": 1, "max_attempts": 2, "jobs": jobs})
    return campaign


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "solve", "verify"))
    parser.add_argument("args", nargs="+")
    args = parser.parse_args()
    if args.mode == "prepare":
        print(prepare(*args.args))
    elif args.mode == "solve":
        solve(*args.args)
    else:
        verify(*args.args)


if __name__ == "__main__":
    main()
