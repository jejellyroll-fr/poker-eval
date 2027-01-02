"""Bounded Monte Carlo reach estimates for the six-seat #459 campaign."""
from bisect import bisect_right
from fractions import Fraction
import math
import random
import sys

METRIC_NAMES = (
    "source_raise_frequency", "source_continue_frequency",
    "transferred_raise_frequency", "transferred_continue_frequency",
    "target_native_raise_frequency", "target_native_continue_frequency",
    "transferred_target_value_bb", "target_native_value_bb",
    "target_native_minus_transferred_value_bb", "transferred_best_action_regret_bb",
)


def case_confidence(confidence, family_size):
    """Allocate a family-wise error budget by the union bound."""
    if (type(confidence) not in (int, float) or not 0 < confidence < 1
            or type(family_size) is not int or family_size < 1):
        raise ValueError("invalid family confidence or size")
    if family_size == 1:
        return confidence
    per_case = math.nextafter(1.0 - (1.0 - confidence) / family_size, 1.0)
    if per_case >= 1:
        raise ValueError("family confidence cannot be represented per case")
    return per_case


def sampled_range_reach(range_profiles, history_actions, *, draws, seed, confidence=0.95,
                        button_seat=5):
    # Import here so the campaign can import this module without a cycle.
    from preflop_transfer_active_multiway import hand_card_mask, checked_mass_product, MissingStrategyRows

    if (type(draws) is not int or not 1 <= draws <= 10_000_000 or type(seed) is not int
            or not 0 < confidence < 1 or type(button_seat) is not int or not 0 <= button_seat < 6):
        raise ValueError("invalid sampling budget, seed or confidence")
    profiles, zero_button_hands = {}, []
    for profile in range_profiles:
        seat = profile.get("player")
        if type(seat) is not int or not 0 <= seat < 6 or seat in profiles:
            raise ValueError("invalid or duplicate seat")
        if profile.get("complete") and not profile.get("combos"):
            raise ValueError("unmaterialized complete range")
        hands, seen = [], set()
        for row in profile["combos"]:
            mask = hand_card_mask(row["hand"])
            weight = row["weight"]
            if (mask in seen or isinstance(weight, bool) or not isinstance(weight, (int, float))
                    or not math.isfinite(weight) or weight < 0):
                raise ValueError("invalid or duplicate combo weight")
            seen.add(mask)
            if weight:
                hands.append((mask, row["hand"], Fraction(weight)))
            elif seat == button_seat:
                zero_button_hands.append(row["hand"])
        if not hands:
            raise ValueError("each seat requires positive materialized mass")
        # Integer sampling preserves even very small binary64 input weights.
        denominator = math.lcm(*(w.denominator for _, _, w in hands))
        cumulative, total = [], 0
        for _, _, weight in hands:
            total += weight.numerator * (denominator // weight.denominator)
            cumulative.append(total)
        profiles[seat] = (hands, cumulative, total)
    if set(profiles) != set(range(6)):
        raise ValueError("six seat profiles required")
    actions = []
    for row in history_actions:
        seat = row.get("actor")
        if type(seat) is not int or not 0 <= seat < 6 or row.get("action") not in ("fold", "call"):
            raise ValueError("invalid history action")
        probabilities = {}
        for hand, p in row["probability_by_hand"].items():
            mask = hand_card_mask(hand)
            if (mask in probabilities or isinstance(p, bool) or not isinstance(p, (int, float))
                    or not math.isfinite(p) or not 0 <= p <= 1):
                raise ValueError("invalid history probability")
            probabilities[mask] = float(p)
        if any(mask not in probabilities for mask, _, _ in profiles[seat][0]):
            raise MissingStrategyRows("history strategy missing a positive-weight combo")
        actions.append((seat, probabilities))

    rng = random.Random(seed)  # nosec B311: reproducible research sampling
    button_hands = profiles[button_seat][0]
    sums = {mask: 0. for mask, _, _ in button_hands}
    legal = 0
    for _ in range(draws):
        assignment = []
        for seat in range(6):
            hands, cumulative, total = profiles[seat]
            assignment.append(hands[bisect_right(cumulative, rng.randrange(total))][0])
        occupied = 0
        for mask in assignment:
            if occupied & mask:
                break
            occupied |= mask
        else:
            legal += 1
            reach = checked_mass_product((p[assignment[seat]] for seat, p in actions),
                                         "sampled history reach")
            sums[assignment[button_seat]] += reach

    # Simultaneous Hoeffding intervals for legal, reached and each BTN mass.
    # Include a conservative allowance for binary64 accumulation and products.
    variables = len(button_hands) + 2
    radius = min(1., math.sqrt(math.log(2 * variables / (1 - confidence)) / (2 * draws))
                 + 4 * (draws + len(actions) + 1) * sys.float_info.epsilon)

    def interval(value):
        return [max(0., value - radius), min(1., value + radius)]

    def ratio(numerator, denominator):
        if denominator[0] <= 0:
            return [0., 1.]
        return [max(0., numerator[0] / denominator[1]), min(1., numerator[1] / denominator[0])]

    reached = math.fsum(sums.values()) / draws
    legal_rate = legal / draws
    reached_interval, legal_interval = interval(reached), interval(legal_rate)
    combos = []
    for mask, hand, _ in button_hands:
        mass = sums[mask] / draws
        combos.append({"hand": hand, "joint_reached_probability": mass,
                       "joint_reached_interval": interval(mass),
                       "history_conditioned_weight": mass / reached if reached else None,
                       "history_conditioned_interval": ratio(interval(mass), reached_interval)})
    for hand in zero_button_hands:
        combos.append({"hand": hand, "joint_reached_probability": 0.,
                       "joint_reached_interval": [0., 0.],
                       "history_conditioned_weight": 0. if reached else None,
                       "history_conditioned_interval": ratio([0., 0.], reached_interval)})
    return {"status": "sampled_estimate", "draws": draws, "seed": seed,
            "confidence": confidence, "interval_method": "simultaneous_hoeffding_iid_draws",
            "legal_draws": legal, "legal_probability": legal_rate,
            "legal_probability_interval": legal_interval, "reached_probability": reached,
            "reached_probability_interval": reached_interval,
            "history_reach_probability": reached / legal_rate if legal_rate else None,
            "history_reach_interval": ratio(reached_interval, legal_interval),
            "combo_reaches": combos, "exact": False, "global_exploitability_claim": False}


def sampled_transfer_metrics(rows, estimate, expected_hands):
    """Pool local metrics with simultaneous reach intervals, never as exact results."""
    from preflop_transfer_active_multiway import hand_card_mask

    by_hand = {}
    for row in rows:
        mask = hand_card_mask(row["hand"])
        if mask in by_hand:
            raise ValueError("duplicate transfer row")
        by_hand[mask] = row
    expected_masks = [hand_card_mask(h) for h in expected_hands]
    expected = set(expected_masks)
    masses = {}
    for row in estimate["combo_reaches"]:
        mask = hand_card_mask(row["hand"])
        if mask in masses:
            raise ValueError("duplicate combo reach")
        masses[mask] = row
    if len(expected) != len(expected_masks):
        raise ValueError("duplicate expected hand")
    if set(by_hand) != expected or set(masses) != expected:
        return {"status": "unsupported_incomplete_metric_coverage", "metrics": {}}
    denominator = estimate["reached_probability"]
    dlo, dhi = estimate["reached_probability_interval"]
    def aggregate(values):
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
               for v in values.values()):
            return None
        point = (math.fsum(values[m] * masses[m]["joint_reached_probability"] for m in values)
                 / denominator if denominator else None)
        lower = math.fsum(min(values[m] * x for x in masses[m]["joint_reached_interval"]) for m in values)
        upper = math.fsum(max(values[m] * x for x in masses[m]["joint_reached_interval"]) for m in values)
        lo, hi = min(values.values()), max(values.values())
        if dlo > 0:
            bounds = [lower / dlo, lower / dhi, upper / dlo, upper / dhi]
            lo, hi = max(lo, min(bounds)), min(hi, max(bounds))
        return {"estimate": point, "interval": [lo, hi]}

    metrics = {name: aggregate({mask: row.get(name) for mask, row in by_hand.items()})
               for name in METRIC_NAMES}
    changes = {}
    for action in ("raise", "continue"):
        native, transferred = f"target_native_{action}_frequency", f"transferred_{action}_frequency"
        differences = {}
        for mask, row in by_hand.items():
            a, b = row.get(native), row.get(transferred)
            if (any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
                    or not 0 <= v <= 1 for v in (a, b))):
                break
            differences[mask] = a - b
        change = aggregate(differences) if len(differences) == len(by_hand) else None
        if change is not None:
            lo, hi = change["interval"]
            change["direction"] = ("inconclusive" if dlo <= 0 else "decrease" if hi < 0
                                   else "increase" if lo > 0 else "inconclusive")
        changes[action] = change
    return {"status": "sampled_estimate", "metrics": metrics,
            "paired_frequency_changes": changes,
            "scope": "local target decision; intervals inherit simultaneous reach coverage"}


def main():
    import argparse
    import hashlib
    import json
    from pathlib import Path
    from preflop_transfer_active_multiway import exact_range_conditioned_reach

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--draws", type=int, default=20000)
    parser.add_argument("--seed", type=int, default=459)
    parser.add_argument("--confidence", type=float, default=0.95)
    parser.add_argument("--exact-max-assignments", type=int, default=0,
                        help="optional exact control budget")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = args.fixture.read_bytes()
    fixture = json.loads(raw)
    estimate = sampled_range_reach(fixture["range_profiles"], fixture["history_actions"],
                                   draws=args.draws, seed=args.seed, confidence=args.confidence)
    report = {"schema": "pe-preflop-sampled-reach/v1", "fixture_sha256": hashlib.sha256(raw).hexdigest(),
              "estimate": estimate}
    if args.exact_max_assignments:
        exact = exact_range_conditioned_reach(fixture["range_profiles"], fixture["history_actions"],
                                              max_assignments=args.exact_max_assignments)
        report["exact_control"] = exact
    with args.output.open("x") as output:
        json.dump(report, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
