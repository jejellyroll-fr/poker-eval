"""Explicit, bounded range import dialects. See docs/range-import-v1.md."""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations, permutations, product
import math
import re

import poker_range_exchange as exchange


class RangeImportError(ValueError):
    def __init__(self, code, line, column, message):
        self.code, self.line, self.column = code, line, column
        super().__init__(f"{line}:{column}: {code}: {message}")


@dataclass(frozen=True)
class ImportedHand:
    cards: tuple[str, ...]
    weight: float


@dataclass(frozen=True)
class Preview:
    variant: str
    dialect: str
    weight_kind: str
    blocked: tuple[str, ...]
    hands: tuple[ImportedHand, ...]
    submitted: int
    expanded: int
    unique: int
    blocked_count: int
    zero_count: int
    overlap_count: int
    weight_sum: float
    metadata: tuple[dict, ...]

    @property
    def retained(self):
        return len(self.hands) - self.zero_count


def _canonical(cards):
    return tuple(sorted(cards, key=lambda c: (exchange.RANKS.index(c[0]),
                                              exchange.SUITS.index(c[1]))))


def _number(raw, line, col, *, percent=False, integer=False, signed=False):
    pattern = r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)" if signed else r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)"
    if integer:
        pattern = r"[0-9]+"
    if not re.fullmatch(pattern, raw):
        raise RangeImportError("weight", line, col, "invalid number")
    try:
        value = float(raw)
    except (ValueError, OverflowError):
        value = math.inf
    significant = raw.lstrip("0") if integer else ""
    if (not math.isfinite(value) or
            (integer and (len(significant) > 16 or int(significant or "0") > 2**53)) or
            (percent and value > 100)):
        raise RangeImportError("weight", line, col, "number out of range")
    if ((value == 0 and any(c in "123456789" for c in raw)) or
            (percent and value > 0 and value / 100 == 0)):
        raise RangeImportError("weight", line, col, "number underflow")
    return value / 100 if percent else value


def _tokens(text):
    for line, content in enumerate(text.splitlines(), 1):
        if not content.strip():
            continue
        start = 0
        for part in content.split(","):
            token = part.strip()
            col = start + len(part) - len(part.lstrip()) + 1
            if not token:
                raise RangeImportError("entry", line, start + 1, "empty entry")
            yield line, col, token
            start += len(part) + 1


def _explicit(token, variant, width, line, col):
    compact = re.sub(r"\s+", "", token)
    if len(compact) != 2 * width:
        raise RangeImportError("cards", line, col, f"expected {width} private cards")
    cards = [compact[i:i+2] for i in range(0, len(compact), 2)]
    try:
        return exchange.cards(cards, "input", variant, width)
    except exchange.ExchangeError as exc:
        raise RangeImportError(exc.code, line, col, str(exc)) from exc


def _deck(variant):
    return [r + s for r in exchange.RANKS for s in exchange.SUITS
            if variant != "short_deck" or r in "6789TJQKA"]


def _rank_pattern(ranks, width, deck, *, pair_mode=None):
    """Return a count and lazy iterator for a rank pattern."""
    if pair_mode:
        rank = ranks[0]
        matching = [c for c in deck if c[0] == rank]
        other = [c for c in deck if c[0] != rank]
        amounts = (2,) if pair_mode == "exactly_two" else range(2, min(4, width) + 1)
        amounts = tuple(k for k in amounts if k <= width and width-k <= len(other))
        count = sum(math.comb(len(matching), k) * math.comb(len(other), width-k) for k in amounts)
        def generate():
            for k in amounts:
                for a in combinations(matching, k):
                    for b in combinations(other, width-k):
                        yield _canonical((*a, *b))
        return count, generate
    specified = [r for r in exchange.RANKS if r in ranks]
    groups = [(tuple(c for c in deck if c[0] == r), ranks.count(r)) for r in specified]
    rest = [c for c in deck if c[0] not in specified]
    remaining = width - sum(n for _, n in groups)
    count = math.prod(math.comb(len(pool), n) if n <= len(pool) else 0 for pool, n in groups)
    count *= math.comb(len(rest), remaining) if 0 <= remaining <= len(rest) else 0
    def generate():
        if not count:
            return
        for choices in product(*(combinations(pool, n) for pool, n in groups)):
            for extra in combinations(rest, remaining):
                yield _canonical((*[c for group in choices for c in group], *extra))
    return count, generate


def _manual_pattern(token, variant, width, deck, pair_mode, line, col):
    if token == "*":
        return math.comb(len(deck), width), lambda: (_canonical(h) for h in combinations(deck, width))
    match = re.fullmatch(r"([2-9TJQKA])([2-9TJQKA])([so]?)", token)
    if match:
        a, b, suffix = match.groups()
        if a == b and suffix:
            raise RangeImportError("suffix", line, col, "pairs cannot have a suit suffix")
        if width == 2:
            if variant == "short_deck" and (a in "2345" or b in "2345"):
                raise RangeImportError("cards", line, col, "rank outside Short Deck")
            count = 6 if a == b else 4 if suffix == "s" else 12 if suffix == "o" else 16
            def generate():
                for ca in (c for c in deck if c[0] == a):
                    for cb in (c for c in deck if c[0] == b):
                        if ca == cb or (a == b and ca > cb):
                            continue
                        if suffix == "s" and ca[1] != cb[1] or suffix == "o" and ca[1] == cb[1]:
                            continue
                        yield _canonical((ca, cb))
            return count, generate
        if a != b:
            raise RangeImportError("pattern", line, col, "Omaha shorthand supports pairs only")
        if pair_mode not in ("exactly_two", "at_least_two"):
            raise RangeImportError("pair_mode", line, col, "select Omaha pair semantics")
        return _rank_pattern(a, width, deck, pair_mode=pair_mode)
    hand = _explicit(token, variant, width, line, col)
    return 1, lambda: iter((hand,))


def _monker_pattern(key, variant, width, line, col):
    if not re.fullmatch(r"[2-9TJQKA]*(?:\([2-9TJQKA]{2,}\))*", key) or not key:
        raise RangeImportError("monker_key", line, col, "invalid suit-grouped key")
    first = re.match(r"[2-9TJQKA]*", key).group()
    groups = list(first) + re.findall(r"\(([2-9TJQKA]+)\)", key)
    if sum(map(len, groups)) != width or len(groups) > 4 or any(len(set(g)) != len(g) for g in groups):
        raise RangeImportError("monker_key", line, col, "invalid width or repeated suited rank")
    if variant == "short_deck" and any(r in "2345" for g in groups for r in g):
        raise RangeImportError("monker_key", line, col, "rank outside Short Deck")
    signatures = [tuple(sorted(g)) for g in groups]
    repetitions = math.prod(math.factorial(signatures.count(g)) for g in set(signatures))
    count = math.perm(4, len(groups)) // repetitions
    def generate():
        orbit = {_canonical(tuple(r + suit for group, suit in zip(groups, suits) for r in group))
                 for suits in permutations(exchange.SUITS, len(groups))}
        yield from sorted(orbit)
    return count, generate


def preview(text, variant, *, dialect="manual_at_v1", omaha_pairs=None, overlap="reject",
            blocked=(), budget=1_000_000, expand_monker_suits=False):
    """Validate and expand a declared dialect before producing a bounded preview.

    Monker keys describe suit orbits, not physical suits. Their expansion
    requires explicit opt-in and their weights remain action frequencies.
    """
    if not isinstance(variant, str) or variant not in exchange.VARIANTS:
        raise RangeImportError("variant", 1, 1, "unsupported variant")
    if dialect not in ("manual_at_v1", "legacy_colon_v1", "ppt_match_counts_v1", "monker_rng_v1"):
        raise RangeImportError("dialect", 1, 1, "unsupported dialect")
    if overlap not in ("reject", "max") or (dialect == "monker_rng_v1" and overlap != "reject"):
        raise RangeImportError("overlap", 1, 1, "invalid overlap policy")
    if type(budget) is not int or budget < 1:
        raise RangeImportError("budget", 1, 1, "expected a positive expansion budget")
    if not isinstance(text, str):
        raise RangeImportError("input", 1, 1, "expected text")
    width = exchange.VARIANTS[variant][0]
    deck = _deck(variant)
    try:
        blocked = exchange.cards(list(blocked), "blocked", variant)
    except (exchange.ExchangeError, TypeError) as exc:
        raise RangeImportError("blocked", 1, 1, str(exc)) from exc
    recipes, metadata = [], []
    if dialect == "monker_rng_v1":
        if expand_monker_suits is not True:
            raise RangeImportError("suit_orbit", 1, 1, "explicit suit-orbit expansion required")
        records = [(i, s.strip()) for i, s in enumerate(text.splitlines(), 1) if s.strip()]
        if len(records) % 2:
            raise RangeImportError("monker_record", records[-1][0], 1, "missing frequency and EV")
        for (line, key), (value_line, values) in zip(records[::2], records[1::2]):
            parts = values.split(";")
            if len(parts) != 2:
                raise RangeImportError("monker_record", value_line, 1, "expected frequency;EV")
            weight = _number(parts[0], value_line, 1)
            if weight > 1:
                raise RangeImportError("weight", value_line, 1, "frequency must be in [0,1]")
            ev = _number(parts[1], value_line, len(parts[0])+2, signed=True)
            count, generate = _monker_pattern(key, variant, width, line, 1)
            recipes.append((line, 1, count, generate, weight))
            metadata.append({"line": line, "key": key, "frequency": weight, "ev": ev})
    else:
        separator = "@" if dialect == "manual_at_v1" else ":"
        for line, col, token in _tokens(text):
            if token.count(separator) != 1:
                raise RangeImportError("entry", line, col, f"expected hand{separator}weight")
            key, raw = (part.strip() for part in token.split(separator))
            percent = dialect == "manual_at_v1" and raw.endswith("%")
            weight = _number(raw[:-1] if percent else raw, line, col + token.index(separator) + 1,
                             percent=percent, integer=dialect == "ppt_match_counts_v1")
            if dialect in ("ppt_match_counts_v1", "legacy_colon_v1") and "x" in key:
                pattern = re.fullmatch(r"([2-9TJQKA]+)x+", key)
                if pattern:
                    if len(key) != width or key[0] == "x" or (variant == "short_deck" and any(r in key for r in "2345")):
                        raise RangeImportError("pattern", line, col, "invalid PPT rank pattern")
                    if any(key.count(r) > 4 for r in exchange.RANKS):
                        raise RangeImportError("pattern", line, col, "too many cards of one rank")
                    count, generate = _rank_pattern(key.replace("x", ""), width, deck)
                else:
                    raise RangeImportError("pattern", line, col, "invalid rank pattern")
            elif dialect == "ppt_match_counts_v1":
                hand = _explicit(key, variant, width, line, col)
                count, generate = 1, lambda hand=hand: iter((hand,))
            else:
                count, generate = _manual_pattern(key, variant, width, deck, omaha_pairs, line, col)
            recipes.append((line, col, count, generate, weight))
    if not recipes:
        raise RangeImportError("entry", 1, 1, "empty range")
    expanded = 0
    for line, col, count, _, _ in recipes:
        expanded += count
        if expanded > budget:
            raise RangeImportError("budget", line, col, f"expansion exceeds {budget} hands")
    unique = {}
    overlaps = 0
    for line, col, _, generate, weight in recipes:
        for hand in generate():
            if hand in unique:
                overlaps += 1
                if overlap == "reject":
                    raise RangeImportError("duplicate_hand", line, col, "overlapping physical hand")
                unique[hand] = max(weight, unique[hand])
            else:
                unique[hand] = weight
    blocked_set = set(blocked)
    legal = tuple(ImportedHand(h, w) for h, w in sorted(unique.items()) if not blocked_set.intersection(h))
    zero = sum(h.weight == 0 for h in legal)
    try:
        total = math.fsum(h.weight for h in legal)
    except OverflowError as exc:
        raise RangeImportError("weight", 1, 1, "total weight overflow") from exc
    kind = {"monker_rng_v1": "action_frequency", "ppt_match_counts_v1": "match_count"}.get(dialect, "relative_mass")
    return Preview(variant, dialect, kind, tuple(blocked), legal, len(recipes), expanded, len(unique),
                   len(unique)-len(legal), zero, overlaps, total, tuple(metadata))


def to_exchange(result, header, *, interpret_match_counts_as_mass=False):
    """Export relative mass after validating the exact blocked-card context.

    Native frequencies require the verified strategy adapter and reach evidence.
    """
    if result.weight_kind == "action_frequency":
        raise RangeImportError("weight_kind", 1, 1, "use the verified strategy adapter with reach evidence")
    if result.weight_kind == "match_count" and interpret_match_counts_as_mass is not True:
        raise RangeImportError("weight_kind", 1, 1, "explicit match-count interpretation required")
    try:
        blocked, _ = exchange.validate_header(header, None, None, False)
    except exchange.ExchangeError as exc:
        raise RangeImportError("header", 1, 1, str(exc)) from exc
    if (header["variant"] != result.variant or header["source"]["kind"] != "manual"
            or header["weights"]["kind"] != "relative_mass" or header["overlap_policy"] != "reject_v1"):
        raise RangeImportError("header", 1, 1, "expected matching manual relative-mass header")
    if blocked != set(result.blocked):
        raise RangeImportError("blocked", 1, 1, "header blockers differ from preview")
    from copy import deepcopy
    header = deepcopy(header)
    header["coverage"] = {"kind": "partial", "expected_rows": len(result.hands)}
    rows = ({"cards": list(h.cards), "state": "known", "weight": h.weight,
             "generation": header["source"]["generation"], "factors": {}} for h in result.hands)
    return exchange.encode_exchange(header, rows)
