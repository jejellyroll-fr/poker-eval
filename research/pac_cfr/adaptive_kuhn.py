"""Per-infoset precision experiment for unweighted vanilla Kuhn CFR.

Arithmetic and error accounting use rationals. The tier payloads model signed
16-bit fixed point, IEEE binary32 and IEEE binary64 cumulative regrets.
"""
import argparse
from fractions import Fraction as F
import json
import math
import struct

from research.cd_cfr.kuhn_campaign import KEYS, counterfactual, global_gap
from .kuhn_regret_certificate import external_regrets, game_value, sqrt_upper
from .local_regret_bound import audit_stored_local_regret, number

TIERS = ('fixed16', 'f32', 'f64')
BYTES = (2, 4, 8)


def quantize(values, tier, scale):
    if tier == 0:
        codes = [round(v / scale) for v in values]
        if any(c < -32768 or c > 32767 for c in codes):
            return None
        return [c * scale for c in codes]
    try:
        floats = [float(v) for v in values]
        if tier == 1:
            floats = [struct.unpack('!f', struct.pack('!f', v))[0] for v in floats]
        if not all(math.isfinite(v) for v in floats):
            return None
        return [F.from_float(v) for v in floats]
    except (OverflowError, struct.error):
        return None


def run(rounds=10, step_budget=F(1, 1024), scale=F(1, 256), mode='adaptive', block_budget=None):
    if isinstance(rounds, bool) or not isinstance(rounds, int) or not 1 <= rounds <= 100:
        raise ValueError('rounds must be between 1 and 100')
    step_budget, scale = number(step_budget), number(scale)
    block_budget = number(block_budget) if block_budget is not None else None
    if step_budget < 0 or scale <= 0 or (block_budget is not None and block_budget < 0) or mode not in ('adaptive', 'f64'):
        raise ValueError('invalid budget, scale or mode')
    stored = {k: [F(0), F(0)] for k in KEYS}
    tiers = {k: 0 if mode == 'adaptive' else 2 for k in KEYS}
    averages = {k: [F(0), F(0)] for k in KEYS}
    traces = {k: [] for k in KEYS}
    errors = {k: F(0) for k in KEYS}
    commits = [0, 0, 0]
    promotions = 0
    cumulative_budget_promotions = 0
    total_value = F(0)
    for _ in range(rounds):
        policy = {}
        for key in KEYS:
            positive = [max(F(0), r) for r in stored[key]]
            mass = sum(positive)
            policy[key] = positive[1] / mass if mass else F(1, 2)
        regrets, reach = counterfactual(policy)
        total_value += game_value(policy)
        for key in KEYS:
            bet = policy[key]
            averages[key][0] += reach[key] * (1 - bet)
            averages[key][1] += reach[key] * bet
            delta = regrets[key]
            raw = [r + d for r, d in zip(stored[key], delta)]
            blocked_by_cumulative = False
            for tier in range(tiers[key], len(TIERS)):
                rounded = quantize(raw, tier, scale)
                if rounded is None:
                    continue
                # L1 bounds the L2 storage error. This checks the actual
                # rounded update, including the previous tier's history.
                error = sum(abs(a - b) for a, b in zip(raw, rounded))
                if error <= step_budget and (block_budget is None or errors[key] + error <= block_budget):
                    break
                if error <= step_budget:
                    blocked_by_cumulative = True
            else:
                raise ValueError('no precision tier satisfies the storage budget')
            promotions += int(tier > tiers[key])
            cumulative_budget_promotions += int(tier > tiers[key] and blocked_by_cumulative)
            tiers[key] = tier
            commits[tier] += 1
            errors[key] += error
            traces[key].append({'true': delta, 'estimated': delta, 'epsilon': 0,
                                'stored': rounded, 'storage_l2_bound': error})
            stored[key] = rounded
    bounds = [F(0), F(0)]
    for key in KEYS:
        audit = audit_stored_local_regret(traces[key])
        if not audit['combined_bound_holds']:
            raise ArithmeticError('local regret bound violated')
        bounds[key[0]] += sqrt_upper(audit['potential_budget']) + audit['perturbation_budget']
    average = {k: a[1] / sum(a) if sum(a) else F(1, 2) for k, a in averages.items()}
    gap = global_gap(average)
    external = external_regrets(average, total_value, rounds)
    if any(max(F(0), actual) > bound for actual, bound in zip(external, bounds)):
        raise ArithmeticError('external regret bound violated')
    if gap != sum(external) / rounds or gap > sum(bounds) / rounds:
        raise ArithmeticError('global NashConv bound violated')
    result = {'schema': 'pac-cfr-adaptive-kuhn/v1', 'mode': mode, 'rounds': rounds,
            'step_budget': str(step_budget), 'fixed16_scale': str(scale),
            'tier_commits': dict(zip(TIERS, commits)), 'promotions': promotions,
            'final_blocks': {t: sum(i == j for i in tiers.values()) for j, t in enumerate(TIERS)},
            'regret_payload_bytes': sum(2 * BYTES[i] for i in tiers.values()),
            'f64_payload_bytes': len(KEYS) * 2 * BYTES[2],
            'modeled_controller_bytes': len(KEYS) * 9 if mode == 'adaptive' else 0,
            'max_block_accumulated_l1_error': str(max(errors.values())),
            'total_accumulated_l1_error': str(sum(errors.values())),
            'player_regret_bounds': list(map(str, bounds)),
            'player_external_regrets': list(map(str, external)),
            'nashconv': str(gap), 'nashconv_upper_bound': str(sum(bounds) / rounds),
            'scope': 'exact Kuhn, own-reach averaging, monotone tier promotion; payload only'}
    if block_budget is not None:
        result['cumulative_storage_budget'] = str(block_budget)
        result['cumulative_budget_promotions'] = cumulative_budget_promotions
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rounds', type=int, default=10)
    parser.add_argument('--step-budget', default='1/1024')
    parser.add_argument('--scale', default='1/256')
    parser.add_argument('--block-budget', help='maximum cumulative L1 storage error per information set')
    parser.add_argument('--mode', choices=('adaptive', 'f64'), default='adaptive')
    parser.add_argument('--measure', action='store_true', help='include process RSS and wall time')
    args = parser.parse_args()
    if args.measure:
        import resource
        import sys
        import time
        start = time.perf_counter()
    result = run(args.rounds, args.step_budget, args.scale, args.mode, args.block_budget)
    if args.measure:
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        result['harness_wall_seconds'] = time.perf_counter() - start
        result['harness_peak_rss_bytes'] = rss if sys.platform == 'darwin' else rss * 1024
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
