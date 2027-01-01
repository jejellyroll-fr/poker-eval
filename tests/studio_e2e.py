"""Replay the recorded Studio commands and check the synthetic river oracle."""
import argparse
import itertools
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1] / "docs/studio-validation"
NAMES = ("holdem-river", "plo4-river", "plo4-turn", "plo4-flop",
         "plo4-turn-multistreet", "plo4-flop-multistreet")
SEED = 0x50455F5052464C42
RANKS = "23456789TJQKA"


def cards(text):
    return tuple(text[i:i + 2] for i in range(0, len(text), 2))


def five_score(hand):
    ranks = sorted((RANKS.index(c[0]) + 2 for c in hand), reverse=True)
    groups = sorted(((ranks.count(r), r) for r in set(ranks)), reverse=True)
    flush = len({c[1] for c in hand}) == 1
    unique = sorted(set(ranks), reverse=True)
    straight = (unique[0] if len(unique) == 5 and unique[0] - unique[-1] == 4
                else 5 if unique == [14, 5, 4, 3, 2] else 0)
    if flush and straight:
        return (8, straight)
    if groups[0][0] == 4:
        return (7, groups[0][1], groups[1][1])
    if [g[0] for g in groups] == [3, 2]:
        return (6, groups[0][1], groups[1][1])
    if flush:
        return (5, *ranks)
    if straight:
        return (4, straight)
    if groups[0][0] == 3:
        return (3, *(r for _, r in groups))
    if groups[0][0] == groups[1][0] == 2:
        return (2, *(r for _, r in groups))
    if groups[0][0] == 2:
        return (1, *(r for _, r in groups))
    return (0, *ranks)


def score(hand, board):
    if len(hand) == 4:
        candidates = (a + b for a in itertools.combinations(hand, 2)
                      for b in itertools.combinations(board, 3))
    else:
        candidates = itertools.combinations(hand + board, 5)
    return max(map(five_score, candidates))


def report(text):
    match = re.search(r"STRATEGY REPORT.*?report_phase=complete[^\n]*", text, re.S)
    if not match:
        raise AssertionError("Missing complete report")
    return match.group()


def rows(text):
    result = []
    for line in report(text).splitlines():
        if line.startswith("ev_update\t"):
            _, hand, node, actor, values = line.split("\t")
            assert result and result[-1][:3] == (hand, node, actor)
            result[-1][4].update(dict(v.split("=", 1) for v in values.split(",")))
        elif re.match(r"^(?:[2-9TJQKA][cdhs]){2,4}\t", line):
            hand, node, actor, frequencies, _, *_ = line.split("\t")
            freq = {k: float(v.rstrip("%")) / 100
                    for k, v in (x.split("=") for x in frequencies.split(","))}
            assert abs(sum(freq.values()) - 1) <= 0.002
            result.append((hand, node, actor, freq, {}))
    assert result and all(set(r[3]) == set(r[4]) for r in result)
    return result


def river_oracle(name, data, args):
    board = cards(args[args.index("--board") + 1].replace(" ", ""))
    ranges = [tuple(map(cards, args[args.index("--range" + str(i)) + 1].split(",")))
              for i in range(2)]
    exact = 0
    for hand, node, actor, _, ev in data:
        if node not in ("3", "6") or "call" not in ev:
            continue
        h = cards(hand)
        p = int(actor[1:]) - 1
        own = score(h, board)
        outcomes = set()
        for opponent in ranges[1 - p]:
            if set(h + board) & set(opponent):
                continue
            other = score(opponent, board)
            outcomes.add(6.0 if own > other else -2.0 if own < other else 2.0)
        assert outcomes
        call = float(ev["call"].split("+/-")[0])
        fold = float(ev["fold"].split("+/-")[0])
        assert abs(fold) <= 0.0005
        assert min(outcomes) - 0.0005 <= call <= max(outcomes) + 0.0005
        if len(outcomes) == 1:
            assert abs(call - next(iter(outcomes))) <= 0.0005
            exact += 1
    return exact


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, help="Replay using this pe-preflop-solve")
    opts = parser.parse_args()
    for name in NAMES:
        evidence = ROOT / "evidence"
        args = json.loads((evidence / f"{name}-argv.json").read_text())
        args[args.index("--tree") + 1] = str(ROOT / "fixtures" / f"{name}.json")
        original = (evidence / f"{name}-studio.txt").read_text()
        cli = (evidence / f"{name}-cli.txt").read_text()
        assert report(original) == report(cli), name
        metric = next(x for x in original.splitlines() if x.startswith("guarantee="))
        assert metric == next(x for x in cli.splitlines() if x.startswith("guarantee="))
        assert "guarantee=empirical" in metric and "unit=chips/game" in metric
        data = rows(original)
        exact = river_oracle(name, data, args) if name.endswith("river") else 0
        if opts.binary:
            args.remove("--interactive")
            with tempfile.TemporaryDirectory() as tmp:
                args[args.index("--checkpoint") + 1] = str(Path(tmp) / "solve.ckpt")
                args.extend(["--seed", str(SEED)])
                run = subprocess.run([str(opts.binary.resolve()), *args], capture_output=True,
                                     text=True, timeout=120, check=True)
                assert report(run.stdout) == report(original), name
                if name.endswith("multistreet"):
                    prefix = name.split("-multistreet")[0]
                    for query_file in sorted(evidence.glob(f"{prefix}-query*.txt")):
                        expected = query_file.read_text().split("query_done")[0].strip()
                        board = re.search(r"BOARD QUERY board=(\S+)", expected).group(1)
                        query = subprocess.run([str(opts.binary.resolve()), *args,
                                                "--query-board", board],
                                               capture_output=True, text=True,
                                               timeout=120, check=True).stdout
                        actual = re.search(r"BOARD QUERY.*?report_phase=complete[^\n]*",
                                           query, re.S).group().strip()
                        assert actual == expected, str(query_file)
                if name == "plo4-river":
                    checkpoint = str(Path(tmp) / "solve.ckpt")
                    resumed = args.copy()
                    resumed[resumed.index("--iterations") + 1] = "250"
                    resumed += ["--resume", checkpoint]
                    continuation = subprocess.run([str(opts.binary.resolve()), *resumed],
                                                  capture_output=True, text=True, timeout=120,
                                                  check=True)
                    rows(continuation.stdout)
                    changed = args.copy()
                    changed[changed.index("--pot") + 1] = "5"
                    changed += ["--resume", checkpoint]
                    bad = subprocess.run([str(opts.binary.resolve()), *changed],
                                         capture_output=True, text=True, timeout=120)
                    assert bad.returncode != 0, "Incompatible checkpoint accepted"
        print(f"{name}: {len(data)} rows, {exact} exact terminal calls, {metric}")


if __name__ == "__main__":
    main()
