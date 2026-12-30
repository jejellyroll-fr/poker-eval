"""Audit the pinned FPDB synthetic check-through export without inventing context."""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures/fpdb_1694/plo4-checkthrough-observations-v1.json"
SHA256 = "33bfbc4a4e00dbb8000465e7874b2732354693a1ab3289a9091745cde7b7c83f"
SCHEMA = "fpdb-3.plo4-checkthrough-synthetic-example/v1"
OBSERVATIONS = "fpdb-3.plo4-checkthrough-observations/v1"
MANIFEST = "fpdb-3.plo4-checkthrough-manifest/v1"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def content_hash(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                     allow_nan=False).encode("ascii")
    return "sha256:" + sha256(raw).hexdigest()


def unique_fields(pairs):
    value = {}
    for key, item in pairs:
        require(key not in value, "duplicate_field")
        value[key] = item
    return value


def audit(raw, expected_sha256=SHA256):
    require(sha256(raw).hexdigest() == expected_sha256, "artifact_digest_mismatch")
    document = json.loads(raw, object_pairs_hook=unique_fields)
    require(document["schema"] == SCHEMA, "unsupported_export_schema")
    populations = document["populations"]
    require(isinstance(populations, dict) and populations, "missing_populations")
    output = []
    for population, source in sorted(populations.items()):
        manifest, obs = source["manifest"], source["observations"]
        require(manifest["schema"] == MANIFEST
                and manifest["kind"] == "aggregate_population_observations"
                and manifest["content_hash"] == content_hash(obs), "manifest_digest_mismatch")
        require(obs["schema"] == OBSERVATIONS and obs["kind"] == "observed_frequency",
                "unsupported_observations")
        require(obs["suppression"]["withheld"] is False, "suppressed_population")
        scope = obs["scope"]
        require(scope["variant"] == "plo4-high" and scope["format"] == "cash"
                and scope["board_count"] == 1 and scope["postflop_players"] == 2
                and scope["flop_actions"] == ["BB check", "BTN check"]
                and scope["turn_actions"] == ["BB check", "BTN check"], "unsupported_scope")
        totals = {}
        for group in obs["groups"]:
            line = group["line"]
            require(line in ("R1", "R2") and line in scope["line_roles"], "unsupported_line")
            roles = scope["line_roles"][line]
            expected_roles = ({"bettor": "BTN", "responder": "BB", "river_prefix": "BB check"}
                              if line == "R1" else
                              {"bettor": "BB", "responder": "BTN", "river_prefix": "BB lead"})
            require(roles == expected_roles, "line_role_mismatch")
            keys = ("decisions", "folds", "calls", "raises", "censored")
            require(all(type(group[k]) is int and group[k] >= 0 for k in keys), "invalid_counts")
            counts = {action: group[action + "s"] for action in ("fold", "call", "raise")}
            require(sum(counts.values()) + group["censored"] == group["decisions"],
                    "denominator_mismatch")
            for action, count in counts.items():
                response = group["responses"][action]
                require(response["count"] == count and
                        response["opportunities"] == group["decisions"] - group["censored"],
                        "response_mismatch")
                require(response["opportunities"] > 0 and
                        abs(response["rate"] - count / response["opportunities"]) <= 1e-6,
                        "response_rate_mismatch")
                interval = response["interval"]
                require(0 <= interval["low"] <= interval["high"] <= 1
                        and 0 < interval["level"] < 1 and bool(interval["method"]),
                        "invalid_source_interval")
            current = totals.setdefault(line, dict.fromkeys(keys, 0))
            for key in keys:
                current[key] += group[key]
            reasons = ["missing_ordered_board", "missing_rake", "depth_band_not_exact",
                       "missing_exact_pot", "raise_rights_not_identified"]
            if group["seats"] != 2:
                reasons.append("table_size_mismatch")
            if line == "R2":
                reasons.append("river_lead")
            output.append({"population": population, "line": line, "roles": deepcopy(roles),
                           "group": deepcopy(group), "eligible": False, "reasons": reasons,
                           "calibration_v1": None, "policy": None})
        for line, counts in totals.items():
            require(all(obs["line_totals"][line][key] == value for key, value in counts.items()),
                    "line_total_mismatch")
    return {"schema": "pe-fpdb-plo4-observation-audit/v1", "artifact_sha256": expected_sha256,
            "source": document["provenance"], "automatic_policy_export": False,
            "populations": {key: {"manifest": deepcopy(value["manifest"]),
                                  "scope": deepcopy(value["observations"]["scope"]),
                                  "window": deepcopy(value["observations"]["window"]),
                                  "uncertainty": deepcopy(value["observations"]["uncertainty"])}
                            for key, value in populations.items()},
            "rows": output}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, default=FIXTURE)
    args = parser.parse_args()
    print(json.dumps(audit(args.export.read_bytes()), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
