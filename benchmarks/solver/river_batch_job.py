#!/usr/bin/env python3
"""Pinned adapter for explicit-range PLO4 river batch jobs."""
import argparse
import base64
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess


OPTIONS = {
    "--board", "--pot", "--stack", "--first-to-act", "--big-blind",
    "--bet-fractions", "--raise-fractions", "--range0", "--range1",
    "--precision", "--iterations", "--exploitability-interval", "--seed",
}


def validate(config):
    keys = {"binary", "binary_sha256", "options", "estimate_hash",
            "report_sha256", "host_bytes", "target_mbb", "game_sha256"}
    if not isinstance(config, dict) or set(config) != keys:
        raise ValueError("invalid river job configuration")
    binary = Path(config["binary"])
    if not binary.is_absolute() or binary.name not in ("pe-plo4-lane-a", "pe-plo4-lane-a.exe"):
        raise ValueError("river job requires an absolute lane A binary")
    for key in ("binary_sha256", "report_sha256", "game_sha256"):
        if not isinstance(config[key], str) or not re.fullmatch(r"[a-f0-9]{64}", config[key]):
            raise ValueError("invalid " + key)
    if not isinstance(config["estimate_hash"], str) or not re.fullmatch(
            r"sha256:[a-f0-9]{64}", config["estimate_hash"]):
        raise ValueError("invalid estimate hash")
    if type(config["host_bytes"]) is not int or config["host_bytes"] <= 0:
        raise ValueError("invalid host reservation")
    if type(config["target_mbb"]) not in (int, float) or not math.isfinite(config["target_mbb"]) or config["target_mbb"] <= 0:
        raise ValueError("invalid quality target")
    args = config["options"]
    if not isinstance(args, list) or len(args) % 2:
        raise ValueError("invalid river options")
    options = {}
    for key, value in zip(args[::2], args[1::2]):
        if key not in OPTIONS or key in options or not isinstance(value, str) or not value or value.startswith(("-", "@")):
            raise ValueError("unsupported or mutable river option")
        options[key] = value
    if set(options) != OPTIONS or options["--precision"] not in ("f64", "f32"):
        raise ValueError("explicit river options and supported precision required")
    if not re.fullmatch(r"(?:[2-9TJQKA][hdcs]){5}", options["--board"]):
        raise ValueError("five-card river board required")
    board = re.findall(r"[2-9TJQKA][hdcs]", options["--board"])
    if len(set(board)) != 5:
        raise ValueError("duplicate board card")
    for key in ("--range0", "--range1"):
        if not re.fullmatch(r"(?:[2-9TJQKA][hdcs]){4}(?::[0-9]+(?:\.[0-9]+)?)?(?:,(?:[2-9TJQKA][hdcs]){4}(?::[0-9]+(?:\.[0-9]+)?)?)*", options[key]):
            raise ValueError("explicit inline PLO4 ranges required")
        seen = set()
        for item in options[key].split(","):
            hand, _, weight = item.partition(":")
            cards = re.findall(r"[2-9TJQKA][hdcs]", hand)
            identity = frozenset(cards)
            if identity.intersection(board):
                raise ValueError("PLO4 hole cards overlap the board")
            if len(identity) != 4 or identity in seen:
                raise ValueError("duplicate card or hand in PLO4 range")
            if weight and (not math.isfinite(float(weight)) or float(weight) <= 0):
                raise ValueError("range weight must be finite and positive")
            seen.add(identity)
    return options


def command_for(config):
    validate(config)
    encoded = base64.urlsafe_b64encode(
        json.dumps(config, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).decode()
    return ["{python}", "{repo_root}/benchmarks/solver/river_batch_job.py",
            "--config", encoded, "--output", "{solver_output}", "--strategy", "{strategy_artifact}"]


def preflight(config):
    validate(config)
    binary = Path(config["binary"])
    if hashlib.sha256(binary.read_bytes()).hexdigest() != config["binary_sha256"]:
        raise ValueError("river binary digest mismatch")
    raw = subprocess.check_output([str(binary), *config["options"], "--preflight-only", "--preflight-profile"],
                                  timeout=60)
    report = json.loads(raw)
    if (hashlib.sha256(raw).hexdigest() != config["report_sha256"]
            or report.get("schema") != "pe-plo4-lane-a-preflight/v1"
            or report.get("verdict") != "fits" or report.get("model") != "plo4"
            or report.get("street") != "river" or report.get("device_peak_bytes") != 0
            or report.get("estimate_hash") != config["estimate_hash"]
            or report.get("host_peak_bytes") != config["host_bytes"]
            or not report.get("profile_bytes")):
        raise ValueError("river preflight does not match the pinned job")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=lambda s: json.loads(base64.urlsafe_b64decode(s)))
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--strategy", required=True, type=Path)
    args = parser.parse_args()
    preflight(args.config)
    result = subprocess.run([args.config["binary"], *args.config["options"],
                             "--frozen-strategy", str(args.strategy),
                             "--preflight-host-bytes", str(args.config["host_bytes"])],
                            check=True, capture_output=True, text=True)
    native = json.loads(result.stdout)
    options = validate(args.config)
    if (native.get("schema") != "pe-plo4-lane-a/v6" or not args.strategy.is_file()
            or native.get("board") != options["--board"]
            or native.get("precision") != options["--precision"]
            or native.get("seed") != int(options["--seed"])
            or native.get("metrics", {}).get("br_mode") != "exact"):
        raise ValueError("native river solve did not export its strategy")
    payload = {"quality": {"metric": "exploitability_mbb_per_game",
                           "direction": "lower_is_better",
                           "estimate": native["metrics"]["exploitability_mbb_per_game"],
                           "target": args.config["target_mbb"], "method": "exact river BR"}}
    args.output.write_text(json.dumps(payload, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
