#!/usr/bin/env python3
"""Review the frozen bounded PLO4 neural evidence without training or native builds."""
import argparse
import hashlib
import json
import math
import os
import tempfile
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "research/discounted_deep_cfr/results"
EVIDENCE = {
    "transfer": ("research/discounted_deep_cfr/results/plo4-transfer-v1.json",
                 "fa86ec3e16b3533dc2da2afdecf09b93dec888b46a921ebb13d6cb307cc1b569"),
    "time_summary": ("research/discounted_deep_cfr/results/plo4-time-to-target-v1/summary.json",
                     "ee7cfe62a18b18c992781be37b1c11d32735628254a9a73933f29bf43d825d20"),
    "time_policies": ("research/discounted_deep_cfr/results/plo4-time-to-target-v1/policies.jsonl",
                      "8df78c18d95f114e6de8ee590a733bf2bddadcf4f4fec65f4ce9458b6809f80c"),
    "transfer_fixture": ("research/sequence_form/fixtures/plo4_transfer_v1.json",
                         "02802e7aa4e1f708591fdcee5b5d91f5b515db1e647afb0b64df6daae5abea56"),
    "time_fixture": ("research/sequence_form/fixtures/weighted_plo4_showdown_v1.json",
                     "6a5a81ab9e5c9106c0aa68b8f6e229adb53b0f77bf9bdb83c03a35a5892fef8b"),
}
VARIANTS = ("discounted", "predictive")
BASELINES = ("learned", "zero")
SEEDS = (1, 2, 3)
SPLITS = ("source", "board-heldout-a", "board-heldout-b", "ranges-heldout-a",
          "ranges-heldout-b", "both-heldout-a", "both-heldout-b")
TARGET = 0.05


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read_evidence(root):
    data = {}
    for key, (path, expected) in EVIDENCE.items():
        raw = (root / path).read_bytes()
        if sha(raw) != expected:
            raise ValueError(f"frozen evidence changed: {key}")
        data[key] = raw
    return data


def policy_digest(policy):
    return sha(json.dumps(policy, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def check_certificate(certificate, quality, pot):
    a, b = certificate["sequence_form_exploitability"], certificate["openspiel_exploitability"]
    if not all(math.isfinite(x) for x in (a, b, quality, pot)) or pot <= 0:
        raise ValueError("invalid certificate value")
    if abs(a - b) > 1e-6 or abs(a / pot - quality) > 1e-6:
        raise ValueError("certificate disagreement or normalization mismatch")


def identities(runs):
    keys = [(r["variant"], r["baseline"], r["seed"]) for r in runs]
    expected = {(v, b, s) for v in VARIANTS for b in BASELINES for s in SEEDS}
    if len(keys) != len(set(keys)) or set(keys) != expected:
        raise ValueError("incomplete or duplicate campaign identities")
    return keys


def build(root=ROOT):
    raw = read_evidence(root)
    transfer, timing = json.loads(raw["transfer"]), json.loads(raw["time_summary"])
    if transfer["schema"] != "plo4-transfer-campaign/v1" or timing["schema"] != "neural-plo4-time-to-target-campaign/v1":
        raise ValueError("unexpected evidence schema")
    identities(transfer["runs"])
    identities(timing["runs"])
    transfer_fixture = json.loads(raw["transfer_fixture"])
    if tuple(x["name"] for x in transfer_fixture["evaluation"]) != SPLITS:
        raise ValueError("unexpected transfer split definitions")
    transfer_groups = {}
    count = 0
    for run in transfer["runs"]:
        if run["fixture_sha256"] != EVIDENCE["transfer_fixture"][1] or run["training_split"] != transfer_fixture["training"]:
            raise ValueError("transfer lineage differs")
        if tuple(e["name"] for e in run["evaluations"]) != SPLITS:
            raise ValueError("transfer split coverage differs")
        scores = {}
        for evaluation in run["evaluations"]:
            if policy_digest(evaluation["policy"]) != evaluation["policy_sha256"]:
                raise ValueError("transfer policy hash differs")
            quality = evaluation["pot_normalized_exploitability"]
            check_certificate(evaluation["certificate"], quality, 2)
            scores[evaluation["name"]] = quality
            count += 1
        transfer_groups[(run["variant"], run["baseline"], run["seed"])] = scores

    bundle = {}
    for line in raw["time_policies"].splitlines():
        item = json.loads(line)
        key = (item["variant"], item["baseline"], item["seed"], item["iteration"])
        if key in bundle:
            raise ValueError("duplicate checkpoint policy")
        bundle[key] = (json.dumps(item["policy"], sort_keys=True, indent=2) + "\n").encode()
    groups = {}
    checkpoint_count = 0
    for run in timing["runs"]:
        key = (run["variant"], run["baseline"], run["seed"])
        if run["fixture_sha256"] != EVIDENCE["time_fixture"][1]:
            raise ValueError("timing fixture differs")
        points = run["checkpoints"]
        if [p["iteration"] for p in points] != [1, 5, 10, 20] or run["initial_pot_units"] != 2:
            raise ValueError("unexpected timing checkpoint schedule or pot")
        for point in points:
            policy = bundle.pop((*key, point["iteration"]), None)
            if policy is None or sha(policy) != point["policy_sha256"]:
                raise ValueError("checkpoint policy hash differs")
            check_certificate(point["independent_check"], point["pot_normalized_exploitability"], 2)
            checkpoint_count += 1
        hit = next((p for p in points if p["pot_normalized_exploitability"] <= TARGET), None)
        declared = run["targets"][str(TARGET)]
        if (declared["status"] != ("reached" if hit else "censored")
                or declared["first_observed_iteration"] != (hit["iteration"] if hit else None)):
            raise ValueError("target result differs from checkpoints")
        rss = run["peak_rss_native"]
        if run["peak_rss_unit"] != "bytes" or not math.isfinite(rss) or rss <= 0:
            raise ValueError("unsupported memory unit or value")
        group = groups.setdefault(key[:2], [])
        scores = transfer_groups[key]
        joint_delta = statistics.mean(scores[s] for s in ("both-heldout-a", "both-heldout-b")) - scores["source"]
        group.append({"seed": key[2], "target_reached": hit is not None,
                      "final_pot_fraction": points[-1]["pot_normalized_exploitability"],
                      "peak_rss_bytes": rss, "process_wall_seconds": run["process_wall_seconds"],
                      "joint_minus_source_pot_fraction": joint_delta})
    if bundle:
        raise ValueError("unexpected checkpoint policies")
    summaries = []
    for (variant, baseline), rows in sorted(groups.items()):
        rows.sort(key=lambda r: r["seed"])
        summaries.append({"variant": variant, "baseline": baseline, "runs": rows,
                          "target_hits": sum(r["target_reached"] for r in rows),
                          "median_process_wall_seconds": statistics.median(r["process_wall_seconds"] for r in rows),
                          "mean_joint_minus_source_pot_fraction": statistics.mean(
                              r["joint_minus_source_pot_fraction"] for r in rows)})
    target_pass = all(r["target_reached"] for rows in groups.values() for r in rows)
    gates = {"all_runs_reach_five_percent_pot": "PASS" if target_pass else "FAIL",
             "native_cross_solver_comparison": "NOT_EVALUATED",
             "prospective_full_game_generalization": "NOT_EVALUATED"}
    return {"schema": "pe-plo4-neural-integration-gate/v1", "decision": "NO_GO" if not target_pass else "REVIEW_REQUIRED",
            "scope": "bounded synthetic PLO4 river pilot only", "target_pot_fraction": TARGET,
            "evidence_sha256": {k: v[1] for k, v in EVIDENCE.items()},
            "verified_policy_hash_counts": {"time": checkpoint_count, "transfer": count},
            "gates": gates, "groups": summaries,
            "limitations": ["Certificates were checked for recorded agreement, not recomputed by this gate.",
                            "The two campaigns use different fixtures and cannot establish a speed comparison.",
                            "No full-game, GPU or native cross-solver performance claim is supported.",
                            "The gate never authorizes production integration automatically."]}



def publish_report(output, report):
    """Publish a complete report without replacing any existing evidence."""
    fd, temporary = tempfile.mkstemp(prefix=".gate-", dir=output.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, output)
    finally:
        Path(temporary).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    try:
        publish_report(args.output, build())
    except (OSError, ValueError) as error:
        parser.error(f"cannot publish report to a fresh path: {error}")


if __name__ == "__main__":
    main()
