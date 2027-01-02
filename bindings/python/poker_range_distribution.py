"""Weighted single-range hand distributions, version 1.

Uses the poker-eval ranking and feature APIs. No equity or pot shares are inferred.
"""
from __future__ import annotations

from itertools import islice
import math

import poker_range_exchange as exchange

HIGH = ("high_card", "pair", "two_pair", "trips", "straight", "flush",
        "full_house", "quads", "straight_flush")
LOW = ("5", "6", "7", "8", "no_low")
NATIVE = {
    "holdem": 0, "plo4": 3, "plo4_hi_lo_8": 4,
    "plo5": 5, "plo5_hi_lo_8": 6, "plo6": 7,
}
PROFILES = {"short_deck_trips_first_v1": 1, "short_deck_straight_first_v1": 2}


class DistributionError(ValueError):
    """A stable error code identifies invalid input or missing capabilities."""
    def __init__(self, code, message):
        self.code = code
        super().__init__(f"{code}: {message}")


def _backend():
    try:
        from pokereval import PokerEval, _pokereval
        p = PokerEval()
        rules = p.ranking_capabilities(version=1)["rules"]
        if (_pokereval.range_distribution_version() != 1 or
                p.hand_features_version() != 1 or
                not {"high", "low_8", *PROFILES} <= set(rules)):
            raise AttributeError("incompatible ranking capabilities")
        return p, _pokereval
    except (ImportError, AttributeError, KeyError) as exc:
        raise DistributionError("capability", "poker-eval distribution v1 is unavailable") from exc


def capabilities():
    """Report only capabilities verified against the installed binding."""
    _backend()
    return {"version": 1, "variants": list(exchange.VARIANTS),
            "short_deck_profiles": list(PROFILES), "native_chunk_limit": 262144,
            "weighted_stream": True, "cancellation": "between_batches",
            "output": "single_range_high_and_independent_low"}


class _Sum:
    """Compensated sum for nonnegative weights across arbitrary batch sizes."""
    def __init__(self):
        self.total = self.correction = 0.0

    def add(self, value):
        new = self.total + value
        if not math.isfinite(new):
            raise DistributionError("weight_overflow", "weight sum exceeds floating-point range")
        if abs(self.total) >= abs(value):
            self.correction += (self.total - new) + value
        else:
            self.correction += (value - new) + self.total
        self.total = new

    def value(self):
        value = self.total + self.correction
        if not math.isfinite(value):
            raise DistributionError("weight_overflow", "weight sum exceeds floating-point range")
        return value


class _Result:
    def __init__(self, variant, profile):
        self.variant, self.profile = variant, profile
        self.hilo = exchange.VARIANTS[variant][1] == "hi_lo_8_v1"
        self.high_counts = dict.fromkeys(HIGH, 0)
        self.high_weights = {k: _Sum() for k in HIGH}
        self.low_counts = dict.fromkeys(LOW, 0) if self.hilo else None
        self.low_weights = {k: _Sum() for k in LOW} if self.hilo else None
        self.mass = _Sum()
        self.eligible = 0
        self.excluded = {"public_or_conditional": 0, "hero": 0, "zero": 0, "unknown": 0}

    def add(self, high, low, count, weight):
        if high not in self.high_counts or (self.hilo and low not in self.low_counts):
            raise DistributionError("backend", "unrecognized evaluator category")
        self.high_counts[high] += count
        self.high_weights[high].add(weight)
        if self.hilo:
            self.low_counts[low] += count
            self.low_weights[low].add(weight)
        self.mass.add(weight)
        self.eligible += count

    def finish(self, status, diagnostics):
        mass = self.mass.value()
        if status == "complete" and mass == 0:
            status = "empty"
        def series(counts, weights):
            if counts is None:
                return None
            values = {k: v.value() for k, v in weights.items()}
            shares = ({k: v / mass for k, v in values.items()}
                      if status == "complete" and mass > 0 else None)
            return {"counts": counts, "weights": values, "shares": shares}
        return {"version": 1, "status": status, "variant": self.variant,
                "short_deck_profile": self.profile, "denominator": mass,
                "eligible_count": self.eligible, "excluded_counts": dict(self.excluded),
                "high": series(self.high_counts, self.high_weights),
                "low": series(self.low_counts, self.low_weights),
                "diagnostics": diagnostics}


def _hero_cards(hero, variant, board, dead):
    try:
        hero = list(hero)
        result = exchange.cards(hero, "hero", variant,
                                exchange.VARIANTS[variant][0] if hero else 0)
    except (exchange.ExchangeError, TypeError) as exc:
        raise DistributionError("hero", str(exc)) from exc
    if set(result) & (set(board) | set(dead)):
        raise DistributionError("hero", "hero overlaps public cards")
    return set(result)


def _numeric(card):
    return exchange.RANKS.index(card[0]) + 13 * "hdcs".index(card[1])


def _classify(p, variant, profile, board, hands):
    if variant in ("plo4", "plo5", "plo6"):
        # The feature API already computes the best legal Omaha made hand.
        return [(f["made_name"], None) for f in p.hand_features_batch(board, hands)]
    result = []
    hilo = exchange.VARIANTS[variant][1] == "hi_lo_8_v1"
    for hand in hands:
        if variant == "short_deck":
            high = p.rank(profile, hand + board)
        elif variant == "holdem":
            high = p.rank("high", hand + board)
        else:
            high = p.rank("high", hand, board)
        if high["status"] != "evaluated":
            raise DistributionError("backend", "high rank unavailable")
        # Short Deck values use profile-specific category ordering.
        category = high["value"] >> 24
        if variant == "short_deck":
            if category == 3:
                category = 4 if profile == "short_deck_trips_first_v1" else 3
            elif category == 4:
                category = 3 if profile == "short_deck_trips_first_v1" else 4
            elif category == 5:
                category = 6
            elif category == 6:
                category = 5
        if not 0 <= category < len(HIGH):
            raise DistributionError("backend", "invalid high category")
        low = None
        if hilo:
            rank = p.rank("low_8", hand, board)
            if rank["status"] == "unqualified":
                low = "no_low"
            elif rank["status"] == "evaluated":
                top = ((rank["value"] >> 16) & 15) + 1
                if top not in (5, 6, 7, 8):
                    raise DistributionError("backend", "invalid low category")
                low = str(top)
            else:
                raise DistributionError("backend", "low rank unavailable")
        result.append((HIGH[category], low))
    return result


def distribution(lines, *, hero=(), batch_size=1024, cancelled=None,
                 expected_generation=None, verify_evidence=None):
    """Evaluate a validated weighted JSONL stream. Discard shares on cancellation.

    A partial source coverage declaration is retained in diagnostics. Unknown
    weights make the result incomplete, even if the stream ends normally.
    """
    if type(batch_size) is not int or not 1 <= batch_size <= 8192:
        raise DistributionError("batch_size", "expected 1..8192")
    if cancelled is not None and not callable(cancelled):
        raise DistributionError("cancellation", "cancelled must be callable")
    try:
        header, rows = exchange.open_exchange(lines, expected_generation=expected_generation,
                                               verify_evidence=verify_evidence)
        variant, profile = header["variant"], header["short_deck_profile"]
        w = header["weights"]
        if w["kind"] == "action_frequency" and not set(w["multiply_by"]) & {"reach", "multiplicity"}:
            raise DistributionError("weight_not_mass", "action frequency requires a mass factor")
        p, _ = _backend()
        ctx = header["context"]
        if ctx["street"] == "preflop":
            raise DistributionError("street", "a preflop range has no board to classify; "
                                              "use a flop, turn or river context")
        board = ctx["board"]
        hero_set = _hero_cards(hero, variant, board, ctx["public_dead"])
        out = _Result(variant, profile)
        processed = 0
        status = "complete"
        while True:
            if cancelled is not None and cancelled():
                status = "cancelled"
                break
            batch = list(islice(rows, batch_size))
            if not batch:
                break
            processed += len(batch)
            legal = []
            for row in batch:
                if row.status == "blocked":
                    out.excluded["public_or_conditional"] += 1
                elif set(row.cards) & hero_set:
                    out.excluded["hero"] += 1
                elif row.status == "unknown":
                    out.excluded["unknown"] += 1
                elif row.status == "zero":
                    out.excluded["zero"] += 1
                elif row.effective_weight is None:
                    raise DistributionError("weight_not_mass", "row lacks effective mass")
                else:
                    legal.append(row)
            if legal:
                categories = _classify(p, variant, profile, board, [list(r.cards) for r in legal])
                for row, (high, low) in zip(legal, categories, strict=True):
                    out.add(high, low, 1, row.effective_weight)
        if status == "complete" and out.excluded["unknown"]:
            status = "incomplete"
        return out.finish(status, {"processed_rows": processed, "source_coverage": header["coverage"],
                                   "source_generation": header["source"]["generation"],
                                   "support": "supplied_physical_rows"})
    except exchange.ExchangeError as exc:
        raise DistributionError("exchange_" + exc.code, str(exc)) from exc
    except TypeError as exc:
        raise DistributionError("input", str(exc)) from exc


def full_distribution(variant, board, *, profile=None, dead=(), hero=(),
                      conditional_exclusions=(), active_conditions=(),
                      batch_size=65536, cancelled=None):
    """Enumerate all physical hands after public and optional hero removal."""
    if not isinstance(variant, str) or variant not in exchange.VARIANTS:
        raise DistributionError("variant", "unsupported variant")
    if type(batch_size) is not int or not 1 <= batch_size <= 262144:
        raise DistributionError("batch_size", "expected 1..262144")
    if cancelled is not None and not callable(cancelled):
        raise DistributionError("cancellation", "cancelled must be callable")
    width, split = exchange.VARIANTS[variant]
    try:
        board, dead = list(board), list(dead)
        conditional_exclusions = list(conditional_exclusions)
        active_conditions = list(active_conditions)
    except TypeError as exc:
        raise DistributionError("input", "board and exclusions must be iterable") from exc
    street = {3: "flop", 4: "turn", 5: "river"}.get(len(board))
    if street is None:
        raise DistributionError("street", "full enumeration needs a 3-, 4- or 5-card board")
    header = {"schema": exchange.SCHEMA, "card_encoding": exchange.ENCODING,
              "overlap_policy": "reject_v1", "split_rule": split, "variant": variant,
              "short_deck_profile": profile, "private_width": width,
              "source": {"kind": "manual", "id": "full", "generation": None, "sha256": None},
              "context": {"id": None, "node": None, "action": None, "street": street,
                          "board": board, "public_dead": dead,
                          "conditional_exclusions": list(conditional_exclusions),
                          "active_conditions": list(active_conditions)},
              "coverage": {"kind": "complete", "expected_rows": 0},
              "weights": {"kind": "relative_mass", "unit": "relative", "applied_factors": [],
                          "multiply_by": [], "evidence": {}}}
    try:
        blocked, _ = exchange.validate_header(header, None, None, False)
    except exchange.ExchangeError as exc:
        raise DistributionError("exchange_" + exc.code, str(exc)) from exc
    hero_set = _hero_cards(hero, variant, board, dead)
    _, native = _backend()
    deck_size = 36 if variant == "short_deck" else 52
    public = set(board) | set(dead)
    excluded = blocked | hero_set
    native_dead = sorted(_numeric(c) for c in excluded - set(board))
    numeric_board = [_numeric(c) for c in board]
    native_variant = PROFILES[profile] if variant == "short_deck" else NATIVE[variant]
    total = math.comb(deck_size - len(excluded), width) if deck_size - len(excluded) >= width else 0
    out = _Result(variant, profile)
    # Count the excluded physical identities without visiting them.
    without_hero = math.comb(deck_size - len(blocked), width) if deck_size - len(blocked) >= width else 0
    without_public = math.comb(deck_size - len(public), width) if deck_size - len(public) >= width else 0
    out.excluded["public_or_conditional"] = math.comb(deck_size, width) - without_hero
    out.excluded["hero"] = without_hero - total
    offset = 0
    status = "complete"
    while offset < total:
        if cancelled is not None and cancelled():
            status = "cancelled"
            break
        chunk = native.range_distribution_chunk(native_variant, numeric_board, native_dead, offset, batch_size)
        if chunk["total"] != total or chunk["next_offset"] != offset + chunk["processed"] or not chunk["processed"]:
            raise DistributionError("backend", "invalid native chunk progress")
        for i, count in enumerate(chunk["high_counts"]):
            if count:
                out.high_counts[HIGH[i]] += count
                out.high_weights[HIGH[i]].add(count)
        if out.hilo:
            for i, count in enumerate(chunk["low_counts"]):
                if count:
                    out.low_counts[LOW[i]] += count
                    out.low_weights[LOW[i]].add(count)
        out.mass.add(chunk["processed"])
        out.eligible += chunk["processed"]
        offset = chunk["next_offset"]
    return out.finish(status, {"processed_rows": offset, "available_rows": total,
                               "remaining_rows": total - offset, "deck_cards": deck_size,
                               "support": "all_physical_hands",
                               "public_blocked_rows": math.comb(deck_size, width) - without_public})
