"""Fixed-bet river Studio bridge. Full-range explicit locks only."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess  # nosec B404
import time

from studio_strategy_locks import write_once

RANKS, SUITS = "23456789TJQKA", "cdhs"
LIMIT = 64


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def cards(text, count):
    if not isinstance(text, str) or len(text) != 2 * count:
        raise ValueError("invalid card count")
    result = 0
    for i in range(0, len(text), 2):
        rank, suit = text[i], text[i+1]
        if rank not in RANKS or suit not in SUITS:
            raise ValueError("invalid card")
        bit = 1 << (RANKS.index(rank) + 13 * SUITS.index(suit))
        if result & bit:
            raise ValueError("duplicate card")
        result |= bit
    return result


def numeric(value):
    return type(value) in (int, float) and math.isfinite(value)


def validate(config):
    if config.get("schema") != "pe-studio-plo4-native-config/v1":
        raise ValueError("unsupported fixed river configuration")
    board = cards(config["board"], 5)
    ranges = config["ranges"]
    if len(ranges) != 2:
        raise ValueError("two ranges required")
    encoded = []
    for rows in ranges:
        if not 1 <= len(rows) <= LIMIT:
            raise ValueError("range must contain 1..64 combos")
        seen, entries = set(), []
        for row in rows:
            hand, weight = cards(row["hand"], 4), row["weight"]
            if hand & board or hand in seen or not numeric(weight) or weight <= 0:
                raise ValueError("invalid range")
            seen.add(hand)
            entries.append(f"{hand}:{weight}")
        encoded.append(",".join(entries))
    for field in ("pot", "stack", "bet", "big_blind"):
        if not numeric(config[field]) or config[field] <= 0:
            raise ValueError("invalid game amount")
    if config["bet"] > config["stack"] or config["bet"] > config["pot"]:
        raise ValueError("bet exceeds stack or pot")
    if type(config["iterations"]) is not int or not 1 <= config["iterations"] <= 10000:
        raise ValueError("invalid iteration budget")
    if not re.fullmatch(r"[0-9a-f]{40}", config["source_commit"]):
        raise ValueError("full source revision required")
    binary = Path(config["binary"])
    if (not binary.is_absolute() or binary.name not in ("pe-plo4-lock-solve", "pe-plo4-lock-solve.exe") or
            not binary.is_file() or hashlib.sha256(binary.read_bytes()).hexdigest() != config["binary_sha256"]):
        raise ValueError("native binary identity differs")
    return [str(binary), str(board), *encoded, str(config["pot"]), str(config["stack"]),
            str(config["bet"]), str(config["big_blind"]), str(config["iterations"])]


def checked_locks(config, lock):
    if lock is None:
        return []
    locks = [lock] if isinstance(lock, dict) else lock
    if not isinstance(locks, list) or not 1 <= len(locks) <= 4:
        raise ValueError("one to four explicit range locks required")
    seen = set()
    for item in locks:
        key, mix = item["key"], item["action0"]
        if type(key) is not int or not 0 <= key < 4:
            raise ValueError("invalid infoset")
        if key in seen:
            raise ValueError("duplicate infoset")
        seen.add(key)
        width = len(config["ranges"][key // 2])
        if (not isinstance(mix, list) or len(mix) != width or all(p is None for p in mix) or
                any(p is not None and (not numeric(p) or not 0 <= p <= 1) for p in mix)):
            raise ValueError("complete explicit range probabilities required")
    return locks


def run(config, lock=None, cancelled=lambda: False):
    command = validate(config)
    locks = checked_locks(config, lock)
    if not locks:
        command += ["4", "-"]
    for item in locks:
        command += [str(item["key"]), ",".join("-" if p is None else str(p) for p in item["action0"])]
    # nosemgrep
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:  # nosec B603
        deadline = time.monotonic() + 600
        try:
            while True:
                if cancelled():
                    raise InterruptedError("native solve cancelled")
                if time.monotonic() >= deadline:
                    raise TimeoutError("native solve timed out")
                try:
                    stdout, stderr = process.communicate(timeout=.1)
                    break
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    if process.returncode:
        raise ValueError("native solve failed: " + stderr[:500])
    report = json.loads(stdout)
    if report.get("schema") != "pe-plo4-native-lock/v1":
        raise ValueError("unexpected native result")
    rows = report["rows"]
    if [r["key"] for r in rows] != list(range(4)):
        raise ValueError("incomplete native policy")
    for row in rows:
        values = row["action0"]
        if (len(values) != len(config["ranges"][row["key"] // 2]) or
                any(not numeric(p) or not 0 <= p <= 1 for p in values)):
            raise ValueError("invalid native policy")
    for item in locks:
        if any(b is not None and abs(a-b) > 1e-9 for a, b in
               zip(rows[item["key"]]["action0"], item["action0"])):
            raise ValueError("native policy did not enforce the requested lock")
    body = {"schema": "pe-studio-plo4-native-result/v1", "config": digest(config),
            "lock": lock, "native": report}
    return {"body": body, "digest": digest(body)}


def scenario(config, baseline, key, action0):
    return scenario_locks(config, baseline, {"key": key, "action0": action0})


def scenario_locks(config, baseline, lock):
    body = baseline["body"]
    if (digest(body) != baseline["digest"] or body["config"] != digest(config) or
            body["lock"] is not None):
        raise ValueError("stale or invalid baseline")
    if not checked_locks(config, lock):
        raise ValueError("at least one lock required")
    data = {"schema": "pe-studio-plo4-native-scenario/v1", "config": digest(config),
            "baseline": baseline["digest"], "lock": lock}
    return {"body": data, "digest": digest(data)}


def resolve(config, baseline, document, cancelled=lambda: False):
    lock = document["body"]["lock"]
    expected = scenario_locks(config, baseline, lock)
    if document != expected:
        raise ValueError("stale or changed scenario")
    return run(config, lock, cancelled)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("baseline", "scenario", "resolve"))
    parser.add_argument("inputs", nargs="+", type=Path)
    args = parser.parse_args()
    values = args.inputs
    def read(path):
        return json.loads(path.read_text())
    if args.mode == "baseline" and len(values) == 2:
        result = run(read(values[0]))
    elif args.mode == "scenario" and len(values) == 4:
        lock = read(values[2])
        result = scenario_locks(read(values[0]), read(values[1]), lock)
    elif args.mode == "resolve" and len(values) == 4:
        result = resolve(read(values[0]), read(values[1]), read(values[2]))
    else:
        parser.error("baseline CONFIG OUTPUT | scenario CONFIG BASELINE LOCK OUTPUT | resolve CONFIG BASELINE SCENARIO OUTPUT")
    write_once(values[-1], result)


if __name__ == "__main__":
    main()
