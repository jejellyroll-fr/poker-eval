"""Select a measured abstraction policy under explicit quality and memory limits."""
import argparse
import json
import math
from pathlib import Path

from .abstraction_multiboard import BOARDS, strength_signature, validate_board


def quality_memory_frontier(candidates):
    """Return all policies not dominated in peak bytes and worst observed loss.

    Equal measurements retain both policy identities. Projection requirements
    remain separate because card losslessness and policy preservation differ.
    """
    def dominates(left, right):
        return (left["peak_bytes"] <= right["peak_bytes"] and
                left["worst_loss_pp"] <= right["worst_loss_pp"] and
                (left["peak_bytes"] < right["peak_bytes"] or
                 left["worst_loss_pp"] < right["worst_loss_pp"]))

    return sorted((c for c in candidates if not any(dominates(other, c) for other in candidates)),
                  key=lambda c: (c["peak_bytes"], c["worst_loss_pp"], c["policy"], c["requested_buckets"]))


def select(report, max_loss_pp, max_bytes=None, *, require_lossless_projection=False,
           max_projection_error=None):
    """Compare each board and seed to that board's identity reference."""
    if (type(max_loss_pp) not in (int, float) or not math.isfinite(max_loss_pp)
            or max_loss_pp < 0 or type(require_lossless_projection) is not bool or (max_bytes is not None and
            (type(max_bytes) is not int or max_bytes <= 0))):
        raise ValueError("limits must be finite and nonnegative, with positive bytes")
    if max_projection_error is not None and (type(max_projection_error) not in (int, float)
            or not math.isfinite(max_projection_error) or not 0 <= max_projection_error <= 1):
        raise ValueError("maximum projection error must be between zero and one")
    if report.get("schema") != "pe-abstraction-multiboard/v1":
        raise ValueError("unsupported report")
    boards = report["boards"]
    if [b["header"]["board_id"] for b in boards] != list(BOARDS):
        raise ValueError("missing, repeated or reordered boards")
    if len({b["header"]["board_mask"] for b in boards}) != len(BOARDS):
        raise ValueError("board masks must differ")
    if len({validate_board(b["header"], b["rows"]) for b in boards}) != 1:
        raise ValueError("private range mass differs across boards")
    if len({strength_signature(b["rows"]) for b in boards}) != 1:
        raise ValueError("strength training settings differ across boards")
    for field in ("game", "fixture", "quality", "projection", "texture_scope"):
        if len({b["header"][field] for b in boards}) != 1:
            raise ValueError(f"inconsistent {field}")
    for field in ("deck", "rules", "street_mask", "range_combos_per_player", "projection_weighting"):
        if len({row[field] for board in boards for row in board["rows"]}) != 1:
            raise ValueError(f"inconsistent {field}")
    groups = {}
    for board in boards:
        board_id = board["header"]["board_id"]
        reference = board["rows"][0]
        if reference["projection_lossless"] is not True:
            raise ValueError("identity reference must preserve the projection")
        if any(row["strength_options"]["buckets"] != 0 or row["seed"] != 0
               for row in board["rows"][:2]):
            raise ValueError("invalid reference policy parameters")
        baseline = reference["original_exploitability_pct_pot"]
        for row in board["rows"]:
            key = (row["policy"], row["strength_options"]["buckets"])
            groups.setdefault(key, []).append({
                "board": board_id, "seed": row["seed"],
                "loss_pp": row["original_exploitability_pct_pot"] - baseline,
                "bytes": row["total_abstraction_bytes"],
                "projection_lossless": row["projection_lossless"],
                "projection_max_error": row["projection_max_error"],
                "fingerprint": row["fingerprint_fnv1a64"]})
    candidates = []
    for (policy, buckets), observations in groups.items():
        peak = max(row["bytes"] for row in observations)
        loss = max(row["loss_pp"] for row in observations)
        reasons = []
        if loss > max_loss_pp:
            reasons.append("quality_limit")
        if max_bytes is not None and peak > max_bytes:
            reasons.append("memory_limit")
        if require_lossless_projection and not all(row["projection_lossless"] for row in observations):
            reasons.append("projection_loss")
        if max_projection_error is not None and any(
                row["projection_max_error"] > max_projection_error for row in observations):
            reasons.append("projection_error_limit")
        candidates.append({"policy": policy, "requested_buckets": buckets,
                           "peak_bytes": peak, "worst_loss_pp": loss,
                           "worst_loss_observations": [
                               {"board": row["board"], "seed": row["seed"]}
                               for row in observations if row["loss_pp"] == loss],
                           "projection_lossless": all(row["projection_lossless"] for row in observations),
                           "max_projection_error": max(row["projection_max_error"] for row in observations),
                           "rejections": reasons, "observations": observations})
    eligible = sorted((c for c in candidates if not c["rejections"]),
                      key=lambda c: (c["peak_bytes"], c["worst_loss_pp"],
                                     c["policy"], c["requested_buckets"]))
    # A lossless-projection requirement can remove a dominating policy, so
    # compute the frontier within that scope before applying numeric limits.
    comparable = [c for c in candidates
                  if (not require_lossless_projection or c["projection_lossless"])
                  and (max_projection_error is None or c["max_projection_error"] <= max_projection_error)]
    return {"selected": eligible[0] if eligible else None, "candidates": candidates,
            "quality_memory_frontier": quality_memory_frontier(comparable),
            "max_loss_pp": max_loss_pp, "max_bytes": max_bytes,
            "require_lossless_projection": require_lossless_projection,
            "max_projection_error": max_projection_error,
            "scope": "Fixed synthetic projections on separate boards; no solver convergence claim."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--max-loss-pp", type=float, required=True,
                        help="maximum increase in original-game exploitability, in pot percentage points")
    parser.add_argument("--max-bytes", type=int)
    parser.add_argument("--require-lossless-projection", action="store_true",
                        help="require preservation of the reference policy on every board and seed")
    parser.add_argument("--max-projection-error", type=float,
                        help="maximum measured action probability error on every board and seed (0 to 1)")
    args = parser.parse_args()
    result = select(json.loads(args.report.read_text()), args.max_loss_pp, args.max_bytes,
                    require_lossless_projection=args.require_lossless_projection,
                    max_projection_error=args.max_projection_error)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
