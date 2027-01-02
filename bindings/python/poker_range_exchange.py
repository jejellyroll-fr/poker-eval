"""Versioned physical-hand exchange for offline range studies.

Only explicit cards are accepted. See docs/range-exchange-v1.md.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import json
import math
import re

SCHEMA = "poker-range-exchange/v1"
ENCODING = "rank-suit-cdhs/v1"
VARIANTS = {
    "holdem": (2, "high_only_v1"),
    "short_deck": (2, "high_only_v1"),
    "plo4": (4, "high_only_v1"),
    "plo4_hi_lo_8": (4, "hi_lo_8_v1"),
    "plo5": (5, "high_only_v1"),
    "plo5_hi_lo_8": (5, "hi_lo_8_v1"),
    "plo6": (6, "high_only_v1"),
}
PROFILES = ("short_deck_trips_first_v1", "short_deck_straight_first_v1")
RANKS = "23456789TJQKA"
SUITS = "cdhs"
FACTORS = ("multiplicity", "reach", "action_frequency")
KINDS = {
    "relative_mass": ("relative", None),
    "physical_multiplicity": ("combos", "multiplicity"),
    "verified_reach": ("probability", "reach"),
    "action_frequency": ("fraction", "action_frequency"),
}
STREETS = {"preflop": 0, "flop": 3, "turn": 4, "river": 5}
DECISION_FIELDS = "positions actor action_line effective_stack rake"
STACK_UNITS = ("big_blinds",)
DIGEST = re.compile(r"sha256:[0-9a-f]{64}\Z")
IDENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z")


class ExchangeError(ValueError):
    """Validation failure with a stable machine-readable code and location."""
    def __init__(self, code, location, message):
        self.code, self.location = code, location
        super().__init__(f"{location}: {code}: {message}")


def fail(code, path, message):
    raise ExchangeError(code, path, message)


def fields(obj, required, path):
    if not isinstance(obj, dict) or set(obj) != set(required.split()):
        fail("fields", path, f"expected fields {required}")


def identifier(value, path, nullable=False):
    if nullable and value is None:
        return
    if not isinstance(value, str) or not IDENT.fullmatch(value) or ".." in value:
        fail("identifier", path, "expected an opaque identifier without paths")


def digest(value, path, nullable=False):
    if nullable and value is None:
        return
    if not isinstance(value, str) or not DIGEST.fullmatch(value):
        fail("digest", path, "expected lowercase sha256 digest")


def number(value, path, factor=None):
    if type(value) not in (int, float):
        fail("weight", path, "expected a finite nonnegative number")
    try:
        n = float(value)
    except OverflowError:
        fail("weight", path, "number out of range")
    if not math.isfinite(n) or n < 0:
        fail("weight", path, "expected a finite nonnegative number")
    if factor == "multiplicity" and (type(value) is not int or value < 0):
        fail("weight", path, "multiplicity must be a nonnegative integer")
    if factor in ("reach", "action_frequency") and n > 1:
        fail("weight", path, "probability must be between zero and one")
    return n


def cards(value, path, variant, width=None):
    if not isinstance(value, list) or (width is not None and len(value) != width):
        fail("cards", path, "incorrect card list width")
    result = []
    for c in value:
        if not isinstance(c, str) or len(c) != 2 or c[0] not in RANKS or c[1] not in SUITS:
            fail("cards", path, "cards use uppercase ranks and lowercase suits")
        if variant == "short_deck" and c[0] not in "6789TJQKA":
            fail("cards", path, "card outside the 36-card deck")
        if c in result:
            fail("duplicate_card", path, "card repeated")
        result.append(c)
    return tuple(sorted(result, key=lambda c: (RANKS.index(c[0]), SUITS.index(c[1]))))


def names(value, allowed, path):
    if not isinstance(value, list) or any(not isinstance(x, str) or x not in allowed for x in value):
        fail("fields", path, "invalid list member")
    if len(set(value)) != len(value):
        fail("duplicate", path, "repeated list member")
    return set(value)


def parse_line(line, path):
    if not isinstance(line, str) or len(line) > 65536:
        fail("line", path, "expected a JSON line of at most 65536 characters")
    def pairs(items):
        obj = {}
        for k, v in items:
            if k in obj:
                fail("duplicate", path, "duplicate JSON key")
            obj[k] = v
        return obj
    try:
        return json.loads(line, object_pairs_hook=pairs,
                          parse_constant=lambda _: fail("weight", path, "non-finite JSON number"))
    except ExchangeError:
        raise
    except (ValueError, RecursionError) as exc:
        fail("json", path, str(exc))


def finite(value, path):
    """Return a finite float for an int or float, or fail with code decision."""
    if type(value) not in (int, float):
        fail("decision", path, "expected a finite number")
    try:
        n = float(value)
    except OverflowError:
        fail("decision", path, "number out of range")
    if not math.isfinite(n):
        fail("decision", path, "expected a finite number")
    return n


def amount(value, path, positive):
    if not isinstance(value, dict) or set(value) != {"amount", "unit"}:
        fail("fields", path, "expected fields amount unit")
    if value["unit"] not in STACK_UNITS:
        fail("decision", path + ".unit", "unsupported unit")
    n = finite(value["amount"], path + ".amount")
    if n < 0 or (positive and n == 0):
        fail("decision", path + ".amount", "expected a finite nonnegative amount")


def validate_decision(d):
    """Optional decision context. Each member may be null, meaning unknown."""
    fields(d, DECISION_FIELDS, "decision")
    positions = d["positions"]
    if positions is not None:
        if not isinstance(positions, list) or len(positions) < 2:
            fail("decision", "decision.positions", "expected at least two positions")
        for p in positions:
            identifier(p, "decision.positions")
        if len(set(positions)) != len(positions):
            fail("duplicate", "decision.positions", "repeated position")
    actor = d["actor"]
    identifier(actor, "decision.actor", nullable=True)
    if actor is not None and positions is not None and actor not in positions:
        fail("decision", "decision.actor", "actor is not one of the positions")
    line = d["action_line"]
    if line is not None:
        if not isinstance(line, list) or len(line) > 256:
            fail("decision", "decision.action_line", "expected a list of at most 256 actions")
        for a in line:
            identifier(a, "decision.action_line")
    if d["effective_stack"] is not None:
        amount(d["effective_stack"], "decision.effective_stack", positive=True)
    rake = d["rake"]
    if rake is not None:
        if not isinstance(rake, dict) or set(rake) != {"fraction", "cap"}:
            fail("fields", "decision.rake", "expected fields fraction cap")
        f = finite(rake["fraction"], "decision.rake.fraction")
        if not 0 <= f < 1:
            fail("decision", "decision.rake.fraction", "expected a fraction in [0, 1)")
        if rake["cap"] is not None:
            amount(rake["cap"], "decision.rake.cap", positive=False)


def validate_header(h, expected_generation, verify_evidence, allow_max):
    required = "schema card_encoding overlap_policy split_rule variant short_deck_profile private_width context source coverage weights"
    fields(h, required + (" decision" if isinstance(h, dict) and "decision" in h else ""), "header")
    if h.get("decision") is not None:
        validate_decision(h["decision"])
    if h["schema"] != SCHEMA or h["card_encoding"] != ENCODING:
        fail("version", "header", "unsupported schema or card encoding")
    v = h["variant"]
    if not isinstance(v, str) or v not in VARIANTS:
        fail("variant", "header.variant", "unsupported variant")
    width, split = VARIANTS[v]
    if type(h["private_width"]) is not int or h["private_width"] != width:
        fail("width", "header.private_width", "width disagrees with variant")
    if h["split_rule"] != split:
        fail("split_rule", "header.split_rule", "unsupported split rule for variant")
    profile = h["short_deck_profile"]
    if (v == "short_deck" and profile not in PROFILES) or (v != "short_deck" and profile is not None):
        fail("profile", "header.short_deck_profile", "explicit profile required only for Short Deck")
    src, ctx, cov, w = (h[k] for k in ("source", "context", "coverage", "weights"))
    fields(src, "kind id generation sha256", "source")
    if src["kind"] not in ("manual", "strategy"):
        fail("source", "source.kind", "unsupported source kind")
    strategy = src["kind"] == "strategy"
    identifier(src["id"], "source.id")
    identifier(src["generation"], "source.generation", nullable=not strategy)
    digest(src["sha256"], "source.sha256", nullable=not strategy)
    if expected_generation is not None and src["generation"] != expected_generation:
        fail("generation", "source.generation", "stale or unexpected generation")
    policy = h["overlap_policy"]
    if policy not in ("reject_v1", "manual_max_v1") or (strategy and policy != "reject_v1"):
        fail("overlap_policy", "header.overlap_policy", "unsupported overlap policy")
    if policy == "manual_max_v1" and not allow_max:
        fail("requires_materialization", "header.overlap_policy", "use read_exchange for manual max")
    fields(ctx, "id node action street board public_dead conditional_exclusions active_conditions", "context")
    for key in ("id", "node", "action"):
        identifier(ctx[key], "context." + key, nullable=not strategy)
    if strategy:
        digest(ctx["id"], "context.id")
    if not isinstance(ctx["street"], str) or ctx["street"] not in STREETS:
        fail("street", "context.street", "expected preflop, flop, turn or river")
    board = cards(ctx["board"], "context.board", v, STREETS[ctx["street"]])
    dead = cards(ctx["public_dead"], "context.public_dead", v)
    if set(board) & set(dead):
        fail("duplicate_card", "context", "board and dead cards overlap")
    conditions = ctx["active_conditions"]
    if not isinstance(conditions, list):
        fail("fields", "context.active_conditions", "expected a list")
    for c in conditions:
        identifier(c, "context.active_conditions")
    if len(set(conditions)) != len(conditions):
        fail("duplicate", "context.active_conditions", "repeated condition")
    exclusions = ctx["conditional_exclusions"]
    if not isinstance(exclusions, list):
        fail("fields", "context.conditional_exclusions", "expected a list")
    blocked = set(board) | set(dead)
    for e in exclusions:
        fields(e, "when cards", "context.conditional_exclusions")
        identifier(e["when"], "conditional_exclusions.when")
        excluded = cards(e["cards"], "conditional_exclusions.cards", v)
        if not excluded:
            fail("cards", "conditional_exclusions.cards", "empty exclusion")
        if e["when"] in conditions:
            blocked.update(excluded)
    fields(cov, "kind expected_rows", "coverage")
    if cov["kind"] not in ("complete", "partial", "unknown"):
        fail("coverage", "coverage.kind", "unsupported coverage")
    count = cov["expected_rows"]
    if (count is not None and (type(count) is not int or count < 0)) or (cov["kind"] == "complete" and count is None):
        fail("coverage", "coverage.expected_rows", "complete coverage requires a row count")
    fields(w, "kind unit applied_factors multiply_by evidence", "weights")
    kind = w["kind"]
    if not isinstance(kind, str) or kind not in KINDS or w["unit"] != KINDS[kind][0]:
        fail("weight_kind", "weights", "unsupported weight kind or unit")
    applied = names(w["applied_factors"], FACTORS, "weights.applied_factors")
    multiply = names(w["multiply_by"], FACTORS, "weights.multiply_by")
    base = KINDS[kind][1]
    if applied & multiply or (base is not None and applied != {base}):
        fail("double_weight", "weights", "factors must be applied exactly once")
    if strategy and not ((applied | multiply) & {"reach", "action_frequency"}):
        fail("evidence", "weights", "strategy rows require verified reach or action frequency")
    if policy == "manual_max_v1" and (kind != "relative_mass" or applied or multiply):
        fail("overlap_policy", "weights", "manual max requires plain relative mass")
    evidence = w["evidence"]
    if not isinstance(evidence, dict) or not set(evidence) <= {"reach", "action_frequency"}:
        fail("evidence", "weights.evidence", "unsupported evidence type")
    for name in (applied | multiply) & {"reach", "action_frequency"}:
        if name not in evidence:
            fail("evidence", "weights.evidence", f"missing {name} evidence")
        if name == "action_frequency" and ctx["action"] is None:
            fail("evidence", "context.action", "action frequency requires an action")
    for name, value in evidence.items():
        digest(value, "weights.evidence." + name)
    for name in (applied | multiply) & {"reach", "action_frequency"}:
        if verify_evidence is None or verify_evidence(name, evidence[name], deepcopy(src), deepcopy(ctx)) is not True:
            fail("evidence", "weights.evidence", f"unverified {name} evidence")
    return blocked, multiply


@dataclass(frozen=True)
class HandRow:
    cards: tuple[str, ...]
    status: str
    weight: float | None
    effective_weight: float | None


def validate_row(r, h, blocked, multiply, index):
    path = f"row[{index}]"
    fields(r, "cards state weight factors generation", path)
    hand = cards(r["cards"], path + ".cards", h["variant"], h["private_width"])
    if r["generation"] != h["source"]["generation"]:
        fail("generation", path, "mixed or stale generation")
    if r["state"] not in ("known", "unknown"):
        fail("state", path, "expected known or unknown")
    f = r["factors"]
    if not isinstance(f, dict) or (r["state"] == "known" and set(f) != multiply) or (r["state"] == "unknown" and f):
        fail("weight", path, "factor values disagree with header")
    if r["state"] == "unknown":
        if r["weight"] is not None:
            fail("weight", path, "unknown weight must be null")
        return HandRow(hand, "blocked" if set(hand) & blocked else "unknown", None, None)
    kind = h["weights"]["kind"]
    weight = number(r["weight"], path + ".weight", KINDS[kind][1])
    effective = weight
    for name in sorted(multiply):
        factor = number(f[name], path + ".factors." + name, name)
        product = effective * factor
        if effective > 0 and factor > 0 and product == 0:
            fail("weight", path, "effective weight underflow")
        effective = product
    if not math.isfinite(effective):
        fail("weight", path, "effective weight overflow")
    has_mass = kind != "action_frequency" or bool(multiply & {"multiplicity", "reach"})
    status = "blocked" if set(hand) & blocked else "zero" if effective == 0 else "known"
    return HandRow(hand, status, weight, effective if has_mass and status != "blocked" else None)


def _open(lines, expected_generation, verify_evidence, allow_max):
    it = iter(lines)
    try:
        header = parse_line(next(it), "header")
    except StopIteration:
        fail("empty", "header", "missing header")
    blocked, multiply = validate_header(header, expected_generation, verify_evidence, allow_max)
    def rows():
        # A combinatorial index bounds duplicate detection to one bit per
        # physical hand, even for a long strategy stream.
        seen = bytearray((math.comb(52, header["private_width"]) + 7) // 8)
        unique_count = 0
        for index, line in enumerate(it, 1):
            row = validate_row(parse_line(line, f"row[{index}]"), header, blocked, multiply, index)
            indices = [RANKS.index(c[0]) * 4 + SUITS.index(c[1]) for c in row.cards]
            slot = sum(math.comb(card, i) for i, card in enumerate(indices, 1))
            byte, bit = divmod(slot, 8)
            mask = 1 << bit
            if seen[byte] & mask:
                if header["overlap_policy"] == "reject_v1":
                    fail("duplicate_hand", f"row[{index}]", "duplicate physical hand")
            else:
                seen[byte] |= mask
                unique_count += 1
            yield row
        expected = header["coverage"]["expected_rows"]
        if expected is not None and unique_count != expected:
            fail("coverage", "coverage.expected_rows", "unique row count differs")
    return header, rows()


def open_exchange(lines, *, expected_generation=None, verify_evidence=None):
    """Validate the header immediately and stream rows. Exhaust to check coverage."""
    h, rows = _open(lines, expected_generation, verify_evidence, False)
    return deepcopy(h), rows


def read_exchange(lines, *, expected_generation=None, verify_evidence=None):
    """Read atomically; manual max overlap is resolved by physical hand."""
    h, rows = _open(lines, expected_generation, verify_evidence, True)
    unique = {}
    for row in rows:
        previous = unique.get(row.cards)
        if previous is not None:
            if previous.weight is None or row.weight is None:
                fail("duplicate_hand", "rows", "unknown weights cannot be merged")
            if previous.weight >= row.weight:
                continue
        unique[row.cards] = row
    return h, tuple(unique[k] for k in sorted(unique))


def encode_exchange(header, rows, *, expected_generation=None, verify_evidence=None):
    """Stream canonical JSONL from row dictionaries under the reject policy.

    Like the reader, this iterator must be exhausted to validate coverage.
    Discard partial output on error.
    """
    current = None
    def serialized():
        nonlocal current
        yield json.dumps(header, allow_nan=False)
        for current in rows:
            yield json.dumps(current, allow_nan=False)
    h, validated = open_exchange(serialized(), expected_generation=expected_generation,
                                 verify_evidence=verify_evidence)
    yield json.dumps(h, separators=(",", ":"), allow_nan=False)
    for hand in validated:
        record = dict(current, cards=list(hand.cards))
        yield json.dumps(record, separators=(",", ":"), allow_nan=False)


def adapt_strategy_rows(header, rows, *, native_binding):
    """Convert verified concrete pe-strategy-analysis-row/v1 records to JSONL.

    The caller supplies a trusted native binding manifest and independently
    verifies the header evidence. Abstract keys and unverified/fallback reach
    cannot be converted.
    """
    yield json.dumps(header, allow_nan=False)
    ctx = header["context"]
    src = header["source"]
    fields(native_binding, "variant short_deck_profile generation source_sha256 decision_context", "native_binding")
    native_context = native_binding["decision_context"]
    if (not isinstance(native_context, dict) or
            not isinstance(native_context.get("hashes"), dict) or
            native_binding["variant"] != header["variant"] or
            native_binding["short_deck_profile"] != header["short_deck_profile"] or
            native_binding["generation"] != src["generation"] or
            native_binding["source_sha256"] != src["sha256"] or
            native_context.get("decision_context_hash") != ctx["id"]):
        fail("adapter", "native_binding", "manifest disagrees with exchange context")
    fields(native_context, "schema decision_context_hash game_id variant_id deck_card_count street_id acting_seat seat_count board_card_count board_mask legal_action_count hashes", "native_binding.decision_context")
    if native_context["schema"] != "pe-strategy-context/v1":
        fail("adapter", "native_binding", "unsupported native context")
    for key in ("game_id", "variant_id", "deck_card_count", "street_id", "acting_seat",
                "seat_count", "board_card_count", "legal_action_count"):
        if type(native_context[key]) is not int or native_context[key] < 0:
            fail("adapter", "native_binding", "invalid native context scalar")
    if (native_context["acting_seat"] >= native_context["seat_count"] or
            native_context["legal_action_count"] < 1 or
            native_context["board_card_count"] != len(ctx["board"])):
        fail("adapter", "native_binding", "inconsistent native context")
    hashes = native_context["hashes"]
    fields(hashes, "canonical_game game_tree frozen_policy ordered_history seat_state pot_commitments_stacks rules payoff rake antes legal_actions range_provenance chance_provenance", "native_binding.hashes")
    for name, value in hashes.items():
        digest(value, "native_binding.hashes." + name)
    board_mask = native_context.get("board_mask")
    if not isinstance(board_mask, str) or not re.fullmatch(r"0x[0-9a-fA-F]{1,16}", board_mask):
        fail("adapter", "native_binding", "invalid native board mask")
    bits = int(board_mask, 16)
    if bits >> 52:
        fail("adapter", "native_binding", "board mask exceeds the standard deck")
    native_board = {RANKS[i % 13] + "hdcs"[i // 13] for i in range(52) if bits & (1 << i)}
    if native_board != set(ctx["board"]) or native_context.get("deck_card_count") != (36 if header["variant"] == "short_deck" else 52):
        fail("adapter", "native_binding", "native board or deck disagrees")
    if (src["kind"] != "strategy" or header["weights"]["kind"] != "verified_reach"
            or header["weights"]["applied_factors"] != ["reach"]
            or header["weights"]["multiply_by"] != ["action_frequency"]):
        fail("adapter", "header", "adapter requires reach times selected action frequency")
    for index, r in enumerate(rows, 1):
        path = f"strategy[{index}]"
        if (r.get("schema") != "pe-strategy-analysis-row/v1"
                or r.get("hand_mapping") != "concrete_mask"
                or r.get("hand_card_count") != header["private_width"]
                or r.get("weight_kind") != "realization_reach"
                or r.get("weight_semantics_status") != "exact_traversal_for_supplied_game_and_context_artifacts_verified"
                or r.get("context_identity_status") != "component_artifacts_verified"
                or r.get("source_sha256") != src["sha256"]
                or r.get("decision_context") != native_context
                or r.get("weight_provenance_sha256") != header["weights"]["evidence"].get("reach")
                or native_context.get("hashes", {}).get("frozen_policy") != header["weights"]["evidence"].get("action_frequency")):
            fail("adapter", path, "unverified or incompatible strategy row")
        mask_text = r.get("hand_id")
        if not isinstance(mask_text, str) or not re.fullmatch(r"0x[0-9a-fA-F]{1,16}", mask_text):
            fail("adapter", path, "invalid standard-deck mask")
        mask = int(mask_text, 16)
        if mask >> 52:
            fail("adapter", path, "hand mask exceeds the standard deck")
        # Native StdDeck uses hearts, diamonds, clubs, spades in that order.
        hand = [RANKS[i % 13] + "hdcs"[i // 13] for i in range(52) if mask & (1 << i)]
        actions = r.get("action_probabilities")
        if not isinstance(actions, list) or len(actions) != native_context["legal_action_count"]:
            fail("adapter", path, "missing action probabilities")
        probabilities = {}
        for a in actions:
            if not isinstance(a, dict) or not isinstance(a.get("action"), str) or a["action"] in probabilities:
                fail("adapter", path, "invalid action vocabulary")
            probabilities[a["action"]] = number(a.get("probability"), path, "action_frequency")
        if not math.isclose(sum(probabilities.values()), 1.0, abs_tol=1e-8, rel_tol=0) or ctx["action"] not in probabilities:
            fail("adapter", path, "invalid action distribution")
        yield json.dumps({"cards": hand, "state": "known", "weight": r.get("reach_weight"),
                          "factors": {"action_frequency": probabilities[ctx["action"]]},
                          "generation": src["generation"]}, allow_nan=False)
