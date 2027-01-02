"""Reconstruct frozen safety policies and independently traverse their root EVs."""
import argparse
import hashlib
import json
import math
from pathlib import Path

from hybrid_oracle_independent import RANGES, load_inputs, traverse
from hybrid_semantic_transfer import joint_policy
from policy_interventions import validate_evaluation_context
from safety_semantic_holdout import HELD_RANGES, apply_semantic, load_heldout, semantic_rules
from solver_profiles import canonical_profile_hash


def read(path):
    return json.loads(path.read_text())


def native_index(root):
    index = {}
    base = root / "research/strategy_generalization/results"
    for folder in ("hybrid-semantic-transfer-v1", "safety-semantic-holdout-v1"):
        directory = base / folder
        for path in (directory / "certificates").glob("*.json"):
            raw = path.read_bytes()
            cert = json.loads(raw)
            policy = read(directory / "policies" / path.name)
            index[hashlib.sha256(raw).hexdigest()] = (cert, policy)
    return index


def validate_training_opponents(manifest, training, ranges):
    opponents = training["opponent_model_policy_documents"]
    provenance = training["model_provenance"]
    if set(opponents) != set(provenance):
        raise ValueError("training opponent provenance coverage differs")
    for name, opponent in opponents.items():
        validate_evaluation_context(manifest, opponent, ranges)
        if (canonical_profile_hash(opponent) != opponent["strategy_hash"] or
                opponent["strategy_hash"] != provenance[name]["policy_hash"]):
            raise ValueError("training opponent provenance hash differs")


def validate_native_certificate(cert, saved, joint, tree):
    scope = cert.get("exactness_scope", {})
    board = cert.get("board")
    compact = board.replace(",", "") if isinstance(board, str) else ""
    cards = [compact[i:i + 2] for i in range(0, len(compact), 2)]
    if (cert.get("schema") != "pe-plo4-tree-certification/v1" or
            len(compact) != 10 or sorted(cards) != sorted(tree["board"].split(",")) or
            cert.get("mode") != "exact" or cert.get("guarantee") != "nash" or
            scope.get("br_mode") != "exact_best_response" or scope.get("all_legal_deviations") is not True or
            canonical_profile_hash(saved) != joint["strategy_hash"] or
            saved["strategy_hash"] != joint["strategy_hash"] or
            cert.get("strategy_hash") != joint["strategy_hash"] or cert.get("tree_hash") != tree["tree_hash"] or
            cert.get("range_hashes") != joint["range_hashes"] or cert.get("verdict") != "certified"):
        raise ValueError("native certificate identity or scope differs")


def audit(root, report):
    if report.get("schema") != "pe-safety-semantic-holdout/v1":
        raise ValueError("unexpected report schema")
    manifest, reference, _, donor, training = load_inputs(root)
    validate_training_opponents(manifest, training, RANGES)
    rules = [None, *semantic_rules(reference, donor, manifest["board"].split(","))]
    if report["rules"] != {f"r{i}": rule for i, rule in enumerate(rules)}:
        raise ValueError("training rule identity differs")
    candidates = {f"r{i}" for i in range(len(rules))}
    for key in ("training_policy_hashes", "training_ev", "heldout_ev", "heldout_policies"):
        if set(report[key]) != candidates:
            raise ValueError("candidate coverage differs")
    held_manifest, held_reference, held_donor = load_heldout(root)
    if (report["training_tree"] != manifest["tree_hash"]
            or report["heldout_tree"] != held_manifest["tree_hash"]
            or manifest["tree_hash"] == held_manifest["tree_hash"]):
        raise ValueError("tree identity differs")
    certificates = native_index(root)
    certified_strategies = {cert["strategy_hash"] for cert, _ in certificates.values()}
    counts = {"training": 0, "heldout": 0, "native_certificates": 0,
              "heldout_without_native_certificate": 0}
    max_error = 0.0
    for i, rule in enumerate(rules):
        candidate = f"r{i}"
        if set(report["heldout_policies"][candidate]["native_certificate_sha256"]) != {"target_solver", "certified_transfer"}:
            raise ValueError("native certificate coverage differs")
        for split, tree, ref, source, ranges, opponents in (
            ("training", manifest, reference, donor, RANGES, training["opponent_model_policy_documents"]),
            ("heldout", held_manifest, held_reference, held_donor, HELD_RANGES,
             {"target_solver": held_reference, "certified_transfer": held_donor}),
        ):
            hero, changes = apply_semantic(ref, source, tree["board"].split(","), ranges, rule)
            if split == "training":
                expected_hash = report["training_policy_hashes"][candidate]
            else:
                record = report["heldout_policies"][candidate]
                expected_hash = record["policy_hash"]
                if changes != record["changed_cells"]:
                    raise ValueError("held-out changed cells differ")
            if hero["strategy_hash"] != expected_hash:
                raise ValueError("candidate policy hash differs")
            if set(report[f"{split}_ev"][candidate]) != set(opponents):
                raise ValueError("opponent coverage differs")
            for name, opponent in opponents.items():
                joint = joint_policy(ref, hero, opponent)
                validate_evaluation_context(tree, joint, ranges)
                actual = traverse(tree, joint, ranges)[1]
                expected = float(report[f"{split}_ev"][candidate][name])
                if not math.isfinite(actual) or not math.isfinite(expected):
                    raise ValueError("nonfinite root EV")
                error = abs(actual - expected)
                max_error = max(max_error, error)
                if error > 1e-8:
                    raise ValueError(f"{split} {candidate} {name}: root EV differs")
                counts[split] += 1
                if split == "heldout":
                    digest = record["native_certificate_sha256"][name]
                    if digest is None:
                        if joint["strategy_hash"] in certified_strategies:
                            raise ValueError("available native certificate omitted")
                        counts["heldout_without_native_certificate"] += 1
                        continue
                    if digest not in certificates:
                        raise ValueError("referenced native certificate missing")
                    cert, saved = certificates[digest]
                    validate_native_certificate(cert, saved, joint, tree)
                    native = cert["policy_value"]["chips"][1]
                    if not math.isfinite(native) or abs(native - actual) > 1e-8:
                        raise ValueError("native root EV differs")
                    counts["native_certificates"] += 1
    return {"schema": "pe-safety-root-ev-audit/v1", "counts": counts,
            "max_absolute_root_ev_error_chips": max_error,
            "scope": "Reconstructed frozen policies and independent Python traversal; native checks where archived."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(audit(args.root, read(args.report)), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
