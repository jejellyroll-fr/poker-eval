"""Validation and staging for a separately attested development projection."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path

from native_process import NativeProcessError, strict_json, verified_reference_lane

DEVELOPMENT_IDS = frozenset(
    f"development-{kind}-{number}"
    for kind in ("positive", "negative") for number in (1, 2)
)
IDENTITIES = (
    "r1_runner_sha256", "r1_protocol_sha256", "parent_protocol_sha256",
    "fixture_sha256", "native_lane_sha256", "launcher_sha256",
)
CONTEXT_FIELDS = frozenset((
    "context_id", "split", "coverage_expectation", "board", "range0", "range1",
    "pot", "stack", "invested", "big_blind", "min_raise", "first_to_act",
    "bet_fractions", "seed", "solver",
))


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _verify_projection(raw: bytes, manifest: dict) -> dict:
    """Verify captured bytes against an independently pinned projection identity."""
    expected = manifest.get("production_projection_sha256")
    if not isinstance(expected, str) or len(expected) != 64:
        raise ValueError("independent development projection identity unavailable")
    if digest(raw) != expected:
        raise ValueError("development projection identity mismatch")
    document = strict_json(raw.decode("utf-8"))
    if set(document) != {"schema", "identities", "contexts"}:
        raise ValueError("invalid projection fields")
    if document["schema"] != "pe-555-development-projection/r2":
        raise ValueError("invalid projection schema")
    identities = document["identities"]
    if (not isinstance(identities, dict) or set(identities) != set(IDENTITIES)
            or any(identities[k] != manifest.get(k) for k in IDENTITIES)):
        raise ValueError("projection provenance mismatch")
    contexts = document["contexts"]
    if not isinstance(contexts, list) or len(contexts) != 4:
        raise ValueError("exactly four development contexts required")
    seen = set()
    for row in contexts:
        if not isinstance(row, dict) or set(row) != CONTEXT_FIELDS:
            raise ValueError("invalid development context fields")
        ident = row["context_id"]
        if not isinstance(ident, str) or ident not in DEVELOPMENT_IDS or ident in seen:
            raise ValueError("invalid or duplicate development identity")
        seen.add(ident)
        expected_coverage = "positive" if "-positive-" in ident else "negative_control"
        if row["split"] != "development" or row["coverage_expectation"] != expected_coverage:
            raise ValueError("non-development context or coverage mismatch")
        if (type(row["first_to_act"]) is not int or row["first_to_act"] not in (0, 1)
                or type(row["seed"]) is not int or row["seed"] < 0):
            raise ValueError("invalid context parameters")
        invested = row["invested"]
        if not isinstance(invested, list) or len(invested) != 2 or invested[0] != invested[1]:
            raise ValueError("invalid investments")
        numbers = [row[k] for k in ("pot", "stack", "big_blind", "min_raise")] + invested
        fractions = row["bet_fractions"]
        if (not isinstance(fractions, list) or not fractions or any(
                type(v) not in (int, float) or not math.isfinite(v) or v < 0
                for v in numbers + fractions)):
            raise ValueError("invalid numeric parameters")
        solver = row["solver"]
        if (not isinstance(solver, dict)
                or set(solver) != {"iterations", "exploitability_interval", "algorithm"}
                or type(solver["iterations"]) is not int or solver["iterations"] < 1
                or type(solver["exploitability_interval"]) is not int
                or solver["exploitability_interval"] < 1
                or not isinstance(solver["algorithm"], str) or not solver["algorithm"]):
            raise ValueError("invalid solver parameters")
        if any(not isinstance(row[k], str) or not row[k] or chr(0) in row[k]
               for k in ("board", "range0", "range1")):
            raise ValueError("invalid board or ranges")
        if any(row[k].startswith("@") for k in ("range0", "range1")):
            raise ValueError("file-backed ranges are prohibited")
    if seen != DEVELOPMENT_IDS:
        raise ValueError("missing development identity")
    return document


def _arguments(row: dict, directory: Path) -> list[str]:
    ident = row["context_id"]
    solver = row["solver"]
    values = (
        ("--board", row["board"]), ("--range0", row["range0"]),
        ("--range1", row["range1"]), ("--pot", row["pot"]), ("--stack", row["stack"]),
        ("--invested", row["invested"][0]), ("--big-blind", row["big_blind"]),
        ("--min-raise", row["min_raise"]), ("--first-to-act", row["first_to_act"]),
        ("--bet-fractions", ",".join(map(str, row["bet_fractions"]))),
        ("--raise-fractions", "none"), ("--iterations", solver["iterations"]),
        ("--exploitability-interval", solver["exploitability_interval"]),
        ("--seed", row["seed"]), ("--algorithm", solver["algorithm"]),
        ("--tree-manifest", directory / (ident + ".tree.json")),
        ("--frozen-strategy", directory / (ident + ".profile.json")),
        ("--output", directory / (ident + ".solver.json")),
    )
    return [str(value) for pair in values for value in pair]


def _validate_outputs(files: list[Path], row: dict) -> dict[str, str]:
    if any(p.is_symlink() or not p.is_file() or p.stat().st_size > 64 * 1024 * 1024
           for p in files):
        raise ValueError("incomplete or oversized reference outputs")
    captured = [path.read_bytes() for path in files]
    tree, profile, report = [strict_json(data.decode("utf-8")) for data in captured]
    if (tree.get("schema") != "pe-plo4-river-tree/v1"
            or profile.get("schema") != "pe-plo4-frozen-strategy/v1"
            or report.get("schema") != "pe-plo4-lane-a/v6"):
        raise ValueError("invalid native output schema")
    board = "".join(sorted(row["board"][i:i + 2] for i in range(0, 10, 2)))
    for document in (tree, profile, report):
        value = document.get("board")
        if isinstance(value, str):
            cards = value.replace(",", "")
            cards = [cards[i:i + 2] for i in range(0, len(cards), 2)]
        elif isinstance(value, list):
            cards = value
        else:
            raise NativeProcessError("missing native output board")
        if (len(cards) != 5 or any(not isinstance(card, str) or
                re.fullmatch(r"[23456789TJQKA][cdhs]", card) is None for card in cards)
                or "".join(sorted(cards)) != board):
            raise ValueError("native output board mismatch")
    tree_hash = tree.get("tree_hash")
    range_hashes = ([r.get("hash") for r in tree["ranges"]]
                    if isinstance(tree.get("ranges"), list)
                    and all(isinstance(r, dict) for r in tree["ranges"]) else None)
    def valid_hash(value):
        return isinstance(value, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", value) is not None

    report_tree = report.get("tree")
    if (not valid_hash(tree_hash) or not isinstance(report_tree, dict)
            or report_tree.get("hash") != tree_hash
            or not range_hashes or len(range_hashes) != 2 or not all(map(valid_hash, range_hashes))
            or report.get("range_hashes") != range_hashes
            or tree_hash != profile.get("tree_hash")
            or range_hashes != profile.get("range_hashes")
            or report.get("seed") != row["seed"]
            or report.get("first_to_act") != row["first_to_act"]
            or any(report.get(k) != row[k] for k in ("pot", "stack", "big_blind"))
            or tree.get("pot") != row["pot"] or tree.get("big_blind") != row["big_blind"]
            or tree.get("stacks") != [row["stack"], row["stack"]]
            or tree.get("first_to_act") != row["first_to_act"]):
        raise ValueError("inconsistent native output identities")
    return {path.name: digest(data) for path, data in zip(files, captured)}


@contextmanager
def _publication_lock(path: Path):
    """Keep the lock inode stable across publishers; the OS releases it on exit."""
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
        if os.name == "nt":
            import msvcrt
            if os.fstat(fd).st_size == 0:
                os.write(fd, b"0")
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _run_reference(raw: bytes, manifest: dict, binary: bytes, destination: Path) -> dict:
    """Publish a complete new generation only after all invocations succeed."""
    projection = _verify_projection(raw, manifest)
    if digest(binary) != manifest["native_lane_sha256"]:
        raise NativeProcessError("native lane identity mismatch")
    destination = destination.absolute()
    if destination.exists() or destination.is_symlink() or destination.parent.is_symlink():
        raise FileExistsError("reference destination must be absent")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".reference-r2-", dir=destination.parent) as temp:
        stage = Path(temp).resolve() / "generation"
        stage.mkdir(mode=0o700)
        records = []
        with verified_reference_lane(binary, manifest["native_lane_sha256"]) as launch:
            for row in projection["contexts"]:
                args = _arguments(row, stage)
                launch(args, output_dir=stage, timeout=86400)
                files = [Path(p) for p in args[-5::2]]
                records.append({"context_id": row["context_id"],
                                "output_sha256": _validate_outputs(files, row)})
        report = {"schema": "pe-555-reference-r2-report/v1",
                  "projection_sha256": digest(raw), "identities": projection["identities"],
                  "execution_status": "NOT EXECUTED", "validation_or_final_contexts_permitted": False,
                  "candidate_economic_ev_permitted": False, "records": records}
        (stage / "manifest.json").write_text(json.dumps(report, sort_keys=True) + "\n",
                                             encoding="utf-8")
        # The lock file persists so concurrent publishers always lock the same inode.
        lock = destination.with_name(destination.name + ".lock")
        with _publication_lock(lock):
            if destination.exists() or destination.is_symlink():
                raise FileExistsError("reference destination already exists")
            os.rename(stage, destination)
    return report
