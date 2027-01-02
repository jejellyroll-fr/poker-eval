"""Offline descriptive reports for ordered cards and independent flop jobs.

Card indices use the repository's 0..51 deck numbering. No suit reduction is
performed. Reach excludes the public chance or target weight supplied here.
"""

from dataclasses import asdict, dataclass
from itertools import permutations
import json
from math import fsum, isfinite

from .numeric import checked_product, finite_sum, weighted_mean


@dataclass(frozen=True)
class Identity:
    tree: str
    tree_family: str
    generation: str
    game: str
    prefix: tuple  # ordered (seat, action ID) pairs
    actor: int
    street: str
    board: tuple  # ordered public cards
    actions: tuple  # canonical IDs including sizes
    utility: str
    averaging: str


@dataclass(frozen=True)
class Decision:
    identity: Identity
    frequencies: tuple | None
    reach: float | None  # conditional on the supplied board, excludes chance
    ev: tuple | None = None  # action EVs in the identity's utility units
    textures: tuple = ()
    quality: tuple = ()
    sampled: bool | None = None  # None means coverage was not declared


def _cards(cards):
    cards = tuple(cards)
    if any(type(c) is not int or not 0 <= c < 52 for c in cards) or len(set(cards)) != len(cards):
        raise ValueError("invalid or duplicate cards")
    return cards


def ordered_runouts(board, dead=(), count=1):
    """Yield ordered additions, preserving turn/river order and blockers."""
    board, dead = _cards(board), _cards(dead)
    if len(board) not in (3, 4) or count not in (1, 2) or len(board) + count > 5:
        raise ValueError("expected a flop or turn and at most two cards")
    if set(board) & set(dead):
        raise ValueError("board overlaps dead cards")
    unavailable = set(board + dead)
    return permutations((c for c in range(52) if c not in unavailable), count)


def _semantics(identity):
    return (identity.game, identity.tree_family, identity.prefix, identity.actor, identity.street,
            identity.actions, identity.utility, identity.averaging)


def _valid(row):
    identity = row.identity
    try:
        _cards(identity.board)
    except ValueError:
        return "invalid_board"
    if len(identity.board) != {"flop": 3, "turn": 4, "river": 5}.get(identity.street):
        return "invalid_street_board"
    if (not identity.tree or not identity.tree_family or not identity.generation or not identity.game or
            not identity.utility or not identity.averaging or not identity.actions or
            identity.actor not in (0, 1) or identity.street not in ("flop", "turn", "river") or
            any(seat not in (0, 1) or not action for seat, action in identity.prefix) or
            any(not isinstance(action, str) or not action for action in identity.actions) or
            len(set(identity.actions)) != len(identity.actions)):
        return "incomplete_identity"
    if row.reach is None:
        return "missing_reach"
    if not isfinite(row.reach) or not 0 <= row.reach <= 1:
        return "invalid_reach"
    if row.frequencies is None:
        # A known zero reach has no conditional policy to estimate. Preserve
        # the null policy while accounting for the observed target mass.
        return None if row.reach == 0 and row.ev is None else "missing_policy"
    if (len(row.frequencies) != len(identity.actions) or
            any(not isfinite(x) or x < 0 for x in row.frequencies) or
            abs(fsum(row.frequencies) - 1) > 1e-9):
        return "invalid_policy"
    if row.ev is not None and (len(row.ev) != len(identity.actions) or
                               any(not isfinite(x) for x in row.ev)):
        return "invalid_ev"
    return None


def _aggregate(targets, records, semantics, tree=None, generation=None):
    """Targets map IDs to (ordered board, unnormalised target mass)."""
    expected = finite_sum(weight for _, weight in targets.values())
    completed, excluded, censored = [], {}, []
    rejected_rows, missing_rows = [], []
    local, seen = [], set()
    for key, row in records:
        if key in seen:
            raise ValueError("duplicate target after retry resolution")
        seen.add(key)
        if key not in targets:
            raise ValueError("record outside declared target distribution")
        board, mass = targets[key]
        reason = _valid(row)
        if not reason and row.identity.board != board:
            reason = "board_mismatch"
        if not reason and _semantics(row.identity) != semantics:
            reason = "decision_mismatch"
        if not reason and tree is not None and row.identity.tree != tree:
            reason = "tree_mismatch"
        if not reason and generation is not None and row.identity.generation != generation:
            reason = "generation_mismatch"
        if reason:
            excluded.setdefault(reason, []).append(mass)
            rejected_rows.append({"id": key, "board": board, "target_mass": mass, "reason": reason})
            continue
        completed.append(mass)
        local.append({"id": key, "identity": row.identity, "target_mass": mass,
                      "reach": row.reach, "exposure": checked_product(mass, row.reach),
                      "frequencies": row.frequencies, "ev": row.ev,
                      "textures": row.textures, "quality": row.quality,
                      "sampled": row.sampled})
    for key, (board, mass) in targets.items():
        if key not in seen:
            censored.append(mass)
            missing_rows.append({"id": key, "board": board, "target_mass": mass, "reason": "missing_record"})
    exposure = finite_sum(row["exposure"] for row in local)
    local.sort(key=lambda row: row["id"])
    actions = semantics[5]
    positive = [row for row in local if row["exposure"] > 0]
    frequencies = None if not exposure else tuple(
        weighted_mean((row["exposure"], row["frequencies"][i]) for row in positive)
        for i in range(len(actions)))
    ev = None
    if exposure and all(row["ev"] is not None for row in positive):
        ev = tuple(weighted_mean((row["exposure"], row["ev"][i]) for row in positive)
                   for i in range(len(actions)))
    warnings = []
    if excluded or censored:
        warnings.append("incomplete_target_coverage")
    if any(row["sampled"] is None for row in local):
        warnings.append("unknown_policy_coverage")
    if any(row["sampled"] is True for row in local):
        warnings.append("sampled_policy_coverage")
    if exposure and ev is None:
        warnings.append("missing_ev")
    if not exposure:
        warnings.append("zero_exposure")
    return {"schema": "pe-reach-report/v1", "weight_definition": "target_mass * conditional_reach",
            "expected_mass": expected, "completed_mass": finite_sum(completed),
            "excluded_mass": {k: finite_sum(v) for k, v in sorted(excluded.items())},
            "censored_mass": finite_sum(censored), "censored_mass_by_reason": {"missing_record": finite_sum(censored)},
            "exposure": exposure,
            "frequencies": frequencies, "ev": ev, "warnings": warnings,
            "certified": False, "rows": local,
            "excluded": sorted(rejected_rows, key=lambda row: row["id"]),
            "censored": sorted(missing_rows, key=lambda row: row["id"])}


def next_card_report(board, dead, template, rows, chance_weights=None):
    """Rows are (next card, Decision); template declares child decision identity.

    The template's board is the parent board. Its tree, generation and decision
    semantics must match every child. Chance is uniform conditional on board
    and dead unless an explicit conditional chance distribution is supplied.
    """
    board, dead = _cards(board), _cards(dead)
    if template.board != board:
        raise ValueError("template must identify the parent board")
    cards = [p[0] for p in ordered_runouts(board, dead)]
    if not cards:
        raise ValueError("no legal next cards")
    if chance_weights is None:
        weights = {c: 1 / len(cards) for c in cards}
    else:
        weights = dict(chance_weights)
        if (set(weights) != set(cards) or any(not isfinite(w) or w < 0 for w in weights.values())
                or abs(fsum(weights.values()) - 1) > 1e-9):
            raise ValueError("chance weights must cover legal cards and sum to one")
    targets = {c: (board + (c,), weights[c]) for c in cards}
    report = _aggregate(targets, rows, _semantics(template), template.tree, template.generation)
    report["mode"] = "next_card"
    report["chance_model"] = "uniform_given_dead" if chance_weights is None else "declared_conditional"
    return report


def ordered_runout_report(board, dead, template, rows, turn_weights=None, river_weights=None):
    """Report river decisions from a flop, preserving turn/river order.

    Optional river weights are conditional on each turn. Decision reach is
    conditional on the complete ordered board and excludes both chance factors.
    """
    board, dead = _cards(board), _cards(dead)
    if len(board) != 3 or template.board != board or template.street != "river":
        raise ValueError("expected a flop and a river decision template")
    turns = [p[0] for p in ordered_runouts(board, dead)]
    if not turns or len(turns) < 2:
        raise ValueError("at least two legal cards are required")

    def distribution(cards, supplied):
        if supplied is None:
            return {card: 1 / len(cards) for card in cards}
        weights = dict(supplied)
        if (set(weights) != set(cards) or any(not isfinite(w) or w < 0 for w in weights.values())
                or abs(fsum(weights.values()) - 1) > 1e-9):
            raise ValueError("chance weights must cover legal cards and sum to one")
        return weights

    tw = distribution(turns, turn_weights)
    if river_weights is not None and set(river_weights) != set(turns):
        raise ValueError("river weights must cover every legal turn")
    targets = {}
    for turn in turns:
        rivers = [card for card in turns if card != turn]
        rw = distribution(rivers, None if river_weights is None else river_weights[turn])
        for river in rivers:
            targets[(turn, river)] = (board + (turn, river), checked_product(tw[turn], rw[river]))
    report = _aggregate(targets, rows, _semantics(template), template.tree, template.generation)
    report["mode"] = "ordered_runout"
    report["chance_model"] = ("uniform_given_dead" if turn_weights is None and river_weights is None
                              else "declared_conditional")
    return report


def flop_jobs_report(targets, template, records):
    """Targets map job IDs to (ordered flop, declared weight).

    Identical retries are idempotent. Conflicting retries are refused. Each
    independently solved board retains its own tree and generation identity.
    """
    normalized = {}
    for key, (board, weight) in targets.items():
        board = _cards(board)
        if len(board) != 3 or not isfinite(weight) or weight < 0:
            raise ValueError("invalid flop target")
        normalized[key] = (board, weight)
    if len({tuple(sorted(board)) for board, _ in normalized.values()}) != len(normalized):
        raise ValueError("duplicate target board")
    unique = {}
    for key, row in records:
        if key in unique and unique[key] != row:
            raise ValueError("conflicting retry")
        unique[key] = row
    report = _aggregate(normalized, sorted(unique.items()), _semantics(template))
    report["mode"] = "flop_jobs"
    report["chance_model"] = "declared_target_weights"
    return report


def report_json(report):
    """Stable JSON with full per-board identity and no non-finite numbers."""
    return json.dumps(report, default=asdict, sort_keys=True, allow_nan=False, separators=(",", ":"))
