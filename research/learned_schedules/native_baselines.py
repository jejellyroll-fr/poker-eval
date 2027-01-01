"""Evaluate native PCFR+ baselines on the Kuhn fixture with OpenSpiel BR."""

import argparse
import json
import subprocess  # nosec B404
import time
from pathlib import Path

import pyspiel
from open_spiel.python import policy
from open_spiel.python.algorithms import exploitability


class KuhnPolicy(policy.Policy):
    def __init__(self, game, rows):
        super().__init__(game, [0, 1])
        self.rows = {}
        histories = ("", "p", "b", "pb")
        for row in rows:
            card, tag = divmod(row["key"], 16)
            if card not in range(3) or tag not in range(4):
                raise ValueError("unexpected information set")
            actions = row["actions"]
            if len(actions) != 2 or min(actions) < 0 or abs(sum(actions) - 1) > 1e-8:
                raise ValueError("invalid strategy")
            self.rows[str(card) + histories[tag]] = dict(enumerate(actions))
        if len(self.rows) != 12:
            raise ValueError("incomplete Kuhn policy")

    def action_probabilities(self, state, player_id=None):
        del player_id
        return self.rows[state.information_state_string()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=1000)
    parser.add_argument("--target-nashconv", type=float, default=0.002)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.iterations <= 100000 or not 0 < args.target_nashconv < float("inf"):
        parser.error("invalid iterations")
    game = pyspiel.load_game("kuhn_poker")
    results = []
    for name in ("lcfr", "pcfr_plus", "hs_pcfr_plus_15", "hs_pcfr_plus_30"):
        start = time.perf_counter()
        # nosemgrep
        proc = subprocess.run([str(args.binary.resolve(strict=True)), str(args.iterations),
                               name, str(args.target_nashconv)],  # nosec B603
                              check=True, capture_output=True, text=True)
        elapsed = time.perf_counter() - start
        row = json.loads(proc.stdout)
        gap = 2 * exploitability.exploitability(game, KuhnPolicy(game, row["policy"]))
        if abs(gap - row["nashconv"]) > 1e-8:
            raise ValueError("native and independent BR disagree")
        reached = gap <= args.target_nashconv
        results.append({"method": name, "iterations": row["iterations"],
                        "nashconv": gap, "process_wall_seconds": elapsed,
                        "first_target_iteration": row["iterations"] if reached else None,
                        "time_to_target_seconds": elapsed if reached else None,
                        "censored": not reached, "peak_process_rss_bytes":
                        row["peak_process_rss_bytes"] or None, "model_bytes": 0,
                        "inference_seconds": 0., "br_samples": 0})
    report = {"schema": "pe-native-schedule-baselines/v1", "game": "kuhn_poker",
              "target_nashconv": args.target_nashconv, "max_iterations": args.iterations,
              "results": results, "scope": "native fixed and heuristic schedules",
              "timing_note": "Wall time includes process startup and exact BR every iteration; "
              "compare with upstream exploitability target after multiplying it by two."}
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
