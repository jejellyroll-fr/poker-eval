#!/usr/bin/env python3
"""CLI checks for issue #632: frozen multi-size PLO4 tree certification.

The script builds a complete frozen profile through lane A, certifies it with
the independent exact best response, checks mutation rejection, and verifies
the published reproducible report and profile bytes.
"""

from __future__ import annotations

import argparse
import copy
import json
import subprocess
import tempfile
from pathlib import Path

RANGES_TINY = [
    "AsAhKdQd:1.5,AcAd7c6c:0.5",
    "AhAcQdJd:2,KhQhJhTh:1",
]
RANGES_PUBLISHED = [
    "AsAhKdQd:2,AsKhQcJc:0.5,QcQdJcJd:0,KcKd7h6h:1.5",
    "AhAcQdJd:1,KhQhJhTh:2,AcAd7c6c:1,9s9h8s7s:1",
]
TINY_TREE_ARGS = [
    "--pot", "4", "--stack", "5", "--invested", "0", "--big-blind", "2",
    "--bet-fractions", "0.5,1", "--raise-fractions", "1", "--min-raise", "2",
    "--combos", "2",
]


def run(command: list[str], cwd: Path, expect_ok: bool = True):
    result = subprocess.run(
        command, cwd=cwd, text=True, capture_output=True, check=False
    )
    if expect_ok and result.returncode != 0:
        raise AssertionError(
            f"command failed ({result.returncode}): {' '.join(command)}\n"
            f"{result.stderr}"
        )
    return result


def write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def certify(
    solver: Path,
    manifest: Path,
    strategy: Path,
    ranges: list[str],
    cwd: Path,
    extra: list[str] | None = None,
):
    return run(
        [
            str(solver),
            "--tree-manifest", str(manifest),
            "--frozen-strategy", str(strategy),
            "--range0", ranges[0],
            "--range1", ranges[1],
            "--max-iterations", "64",
        ]
        + (extra or []),
        cwd,
        expect_ok=False,
    )


def require_rejected(label: str, result) -> None:
    if result.returncode == 0:
        raise AssertionError(f"mutation was accepted: {label}")


def assert_close(actual, expected, path: str = "") -> None:
    """Compare JSON values with cross-platform floating-point tolerance."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict) or actual.keys() != expected.keys():
            raise AssertionError(f"JSON object differs at {path or 'root'}")
        for key, value in expected.items():
            child = f"{path}.{key}" if path else key
            if key == "strategy_hash":
                if not (isinstance(actual[key], str) and
                        actual[key].startswith("sha256:") and
                        len(actual[key]) == 71):
                    raise AssertionError(f"invalid strategy hash at {child}")
                continue
            assert_close(actual[key], value, child)
        return
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            raise AssertionError(f"JSON array length differs at {path or 'root'}")
        for index, value in enumerate(expected):
            assert_close(actual[index], value, f"{path}[{index}]")
        return
    if isinstance(expected, bool) or expected is None or isinstance(
            expected, str):
        if actual != expected:
            raise AssertionError(
                f"JSON value differs at {path or 'root'}: {actual!r} != "
                f"{expected!r}"
            )
        return
    if isinstance(expected, (int, float)):
        if not isinstance(actual, (int, float)) or isinstance(actual, bool):
            raise AssertionError(f"JSON number type differs at {path or 'root'}")
        tolerance = 1e-9 + 1e-9 * max(abs(actual), abs(expected))
        if abs(actual - expected) > tolerance:
            raise AssertionError(
                f"JSON number differs at {path or 'root'}: {actual!r} != "
                f"{expected!r}"
            )
        return
    raise AssertionError(f"unsupported JSON value at {path or 'root'}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--certify", required=True, type=Path)
    parser.add_argument("--lane-a", required=True, type=Path)
    parser.add_argument("--repo", required=True, type=Path)
    args = parser.parse_args()
    repo = args.repo.resolve()
    certify_bin = args.certify.resolve()
    lane_bin = args.lane_a.resolve()

    with tempfile.TemporaryDirectory(prefix="pe632-") as raw_tmp:
        tmp = Path(raw_tmp)
        manifest = tmp / "tree.json"
        strategy = tmp / "strategy.json"
        lane = run(
            [
                str(lane_bin),
                *TINY_TREE_ARGS,
                "--iterations", "2",
                "--exploitability-interval", "2",
                "--range0", RANGES_TINY[0],
                "--range1", RANGES_TINY[1],
                "--tree-manifest", str(manifest),
                "--frozen-strategy", str(strategy),
            ],
            repo,
        )
        lane_report = json.loads(lane.stdout)
        base = certify(certify_bin, manifest, strategy, RANGES_TINY, repo)
        if base.returncode != 0:
            raise AssertionError(f"tiny profile certification failed: {base.stderr}")
        certificate = json.loads(base.stdout)
        if certificate["schema"] != "pe-plo4-tree-certification/v1":
            raise AssertionError("wrong tree certificate schema")
        if certificate["verdict"] != "certified" or not certificate["converged"]:
            raise AssertionError("tiny complete profile was not certified")
        tree = json.loads(manifest.read_text(encoding="utf-8"))
        if certificate["tree_hash"] != tree["tree_hash"]:
            raise AssertionError("certificate tree hash differs from manifest")
        if certificate["range_hashes"] != [r["hash"] for r in tree["ranges"]]:
            raise AssertionError("certificate range hashes differ from manifest")
        if abs(lane_report["metrics"]["nash_conv"] -
               certificate["nashconv"]["chips"]) > 1e-9:
            raise AssertionError("NashConv differs from lane A solve report")
        if abs(lane_report["metrics"]["exploitability_chips"] -
               certificate["exploitability"]["chips"]) > 1e-9:
            raise AssertionError("exploitability differs from lane A report")
        if not certificate["strategy_hash"].startswith("sha256:"):
            raise AssertionError("missing strategy hash")
        if certificate["averaging"] != "average_policy" or \
                certificate["quantization"] != "float64":
            raise AssertionError("profile averaging/quantization metadata differs")

        original_manifest = json.loads(manifest.read_text(encoding="utf-8"))
        original_strategy = json.loads(strategy.read_text(encoding="utf-8"))

        # Wrong weights: changed range text must fail the manifest range hash.
        wrong_weights = list(RANGES_TINY)
        wrong_weights[0] = "AsAhKdQd:1.25,AcAd7c6c:0.5"
        require_rejected(
            "wrong range weight",
            certify(certify_bin, manifest, strategy, wrong_weights, repo),
        )

        # Manifest mutations: each copy changes one declared fact.
        manifest_mutations = []
        mutated = copy.deepcopy(original_manifest)
        mutated["tree_hash"] = "sha256:" + "0" * 64
        manifest_mutations.append(("incompatible tree hash", mutated))
        mutated = copy.deepcopy(original_manifest)
        mutated["pot"] = 5.0
        manifest_mutations.append(("wrong pot accounting", mutated))
        mutated = copy.deepcopy(original_manifest)
        mutated["raise_fractions"] = []
        manifest_mutations.append(("omitted raises", mutated))
        mutated = copy.deepcopy(original_manifest)
        fold = next(node for node in mutated["nodes"]
                    if node.get("terminal_kind") == "fold")
        fold["payoff"][0] += 1.0
        manifest_mutations.append(("wrong terminal payoff", mutated))
        mutated = copy.deepcopy(original_manifest)
        mutated["ranges"][0]["hash"] = "sha256:" + "1" * 64
        manifest_mutations.append(("incompatible range hash", mutated))

        for index, (label, data) in enumerate(manifest_mutations):
            bad_manifest = tmp / f"bad-manifest-{index}.json"
            write_json(bad_manifest, data)
            require_rejected(
                f"manifest {label}",
                certify(certify_bin, bad_manifest, strategy,
                        RANGES_TINY, repo),
            )

        # Profile mutations: action order, normalization, missing/off-tree rows,
        # tree identity and strategy hash.
        profile_mutations = []
        mutated = copy.deepcopy(original_strategy)
        ids = mutated["decisions"][0]["action_ids"]
        ids[0], ids[1] = ids[1], ids[0]
        profile_mutations.append(("mismatched action order", mutated))

        mutated = copy.deepcopy(original_strategy)
        row = mutated["decisions"][0]["probabilities"][0]
        row[0] = 0.999 if abs(row[0] - 0.999) > 1e-6 else 0.5
        profile_mutations.append(("non-normalized row", mutated))

        mutated = copy.deepcopy(original_strategy)
        mutated["decisions"] = mutated["decisions"][:-1]
        profile_mutations.append(("missing decision row", mutated))

        mutated = copy.deepcopy(original_strategy)
        mutated["decisions"][-1]["node"] = 999
        profile_mutations.append(("off-tree decision", mutated))

        mutated = copy.deepcopy(original_strategy)
        mutated["tree_hash"] = "sha256:" + "2" * 64
        profile_mutations.append(("incompatible profile tree hash", mutated))

        mutated = copy.deepcopy(original_strategy)
        mutated["strategy_hash"] = "sha256:" + "3" * 64
        profile_mutations.append(("wrong strategy hash", mutated))

        for index, (label, data) in enumerate(profile_mutations):
            bad_strategy = tmp / f"bad-strategy-{index}.json"
            write_json(bad_strategy, data)
            require_rejected(
                f"profile {label}",
                certify(certify_bin, manifest, bad_strategy,
                        RANGES_TINY, repo),
            )

        # A complete profile for a different declared range set is incompatible.
        incompatible = certify(
            certify_bin,
            repo / "docs/cfr/research/plo4_river_multi_size_manifest.json",
            strategy,
            RANGES_TINY,
            repo,
        )
        require_rejected("incompatible manifest/profile", incompatible)

    # Published reproduction: profile bytes and certificate agree with the
    # committed artifacts when the documented commands are rerun.
    docs = repo / "docs/cfr/research"
    published_manifest = docs / "plo4_river_multi_size_manifest.json"
    published_profile = docs / "plo4_river_frozen_strategy.json"
    published_certificate = docs / "plo4_river_tree_certificate.json"
    if not published_profile.exists() or not published_certificate.exists():
        raise AssertionError("published issue #632 artifacts are missing")
    with tempfile.TemporaryDirectory(prefix="pe632-published-") as raw_tmp:
        tmp = Path(raw_tmp)
        fresh_profile = tmp / "fresh-profile.json"
        run(
            [
                str(lane_bin),
                "--pot", "20", "--stack", "80", "--invested", "0",
                "--big-blind", "2", "--bet-fractions", "0.5,1",
                "--min-raise", "2", "--combos", "8", "--iterations", "64",
                "--exploitability-interval", "64",
                "--range0", RANGES_PUBLISHED[0],
                "--range1", RANGES_PUBLISHED[1],
                "--training-priors", "legacy-unweighted",
                "--frozen-strategy", str(fresh_profile),
            ],
            repo,
        )
        fresh_profile_data = json.loads(
            fresh_profile.read_text(encoding="utf-8")
        )
        published_profile_data = json.loads(
            published_profile.read_text(encoding="utf-8")
        )
        assert_close(fresh_profile_data, published_profile_data,
                     "frozen_strategy")
        fresh = run(
            [
                str(certify_bin),
                "--tree-manifest",
                "docs/cfr/research/plo4_river_multi_size_manifest.json",
                "--frozen-strategy",
                "docs/cfr/research/plo4_river_frozen_strategy.json",
                "--range0", RANGES_PUBLISHED[0],
                "--range1", RANGES_PUBLISHED[1],
                "--max-iterations", "64",
            ],
            repo,
            expect_ok=False,
        )
        if fresh.returncode != 0:
            raise AssertionError(
                f"published certificate generation failed: {fresh.stderr}"
            )
        fresh_certificate = json.loads(fresh.stdout)
        expected = json.loads(published_certificate.read_text(encoding="utf-8"))
        assert_close(fresh_certificate, expected, "certificate")
        if fresh_certificate["strategy_hash"] != \
                published_profile_data["strategy_hash"]:
            raise AssertionError("fresh certificate strategy hash mismatch")
        if expected["strategy_hash"] != published_profile_data["strategy_hash"]:
            raise AssertionError("published certificate strategy hash mismatch")
        if expected["verdict"] != "certified":
            raise AssertionError("published frozen strategy is not certified")

    print("check_plo4_tree_certification: frozen tree profile certified and "
          "mutations rejected")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
