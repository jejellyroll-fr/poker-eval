"""Offline adapter for a synthetic, prefix-only closing PLO4 decision."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess  # nosec B404  # nosemgrep
from fractions import Fraction
from pathlib import Path

from .oracle import cards_mask, parse_cards

PREFIX = "closing-plo4-prefix/v1"
MODEL = "closing-plo4-model/v1"
TRACE = "closing-plo4-trace/v1"


class Refusal(ValueError):
    """The prefix or model cannot support the restricted evaluator."""


def require(condition, reason):
    if not condition:
        raise Refusal(reason)


def digest(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def amount(value):
    require(isinstance(value, str), "amount_must_be_string")
    try:
        result = Fraction(value)
    except (ValueError, ZeroDivisionError):
        raise Refusal("invalid_amount") from None
    require(result >= 0, "negative_amount")
    return result


def cli_number(value):
    return format(float(value), ".17g")


def holding(text, count):
    require(isinstance(text, str), "invalid_cards")
    try:
        cards = parse_cards(text)
        require(len(cards) == count, "card_count")
        return cards_mask(cards)
    except (ValueError, TypeError, IndexError):
        raise Refusal("invalid_cards") from None


def project_prefix(hand, decision_index):
    """Example producer projection. Only the selected public prefix is read."""
    require(type(decision_index) is int and 0 <= decision_index < len(hand["actions"]),
            "invalid_decision_index")
    events = [{k: e[k] for k in ("index", "seat", "kind", "added", "to")}
              for e in hand["actions"][:decision_index]]
    seats = []
    for source in hand["starting_seats"]:
        seat = source["seat"]
        street = sum((amount(e["added"]) for e in events if e["seat"] == seat), Fraction(0))
        total = amount(source["prior"]) + street
        seats.append({k: source[k] for k in ("seat", "prior", "starting_stack")} | {
            "street": str(street), "total": str(total),
            "remaining": str(amount(source["starting_stack"]) - total),
            "status": "folded" if any(e["seat"] == seat and e["kind"] == "fold"
                                     for e in events) else "live"})
    return {
        "schema": PREFIX, "decision_key": hand["decision_key"],
        "game": hand["game"], "units": hand["units"], "street": "flop",
        "boards": [hand["flop"]], "actor": hand["actions"][decision_index]["seat"],
        "hero_cards": hand["hero_cards"], "seats": seats, "actions": events,
        "preflop_actions": [{k: e[k] for k in ("index", "seat", "kind", "added", "to")}
                            for e in hand["preflop_actions"]],
        "pot": str(sum((amount(s["total"]) for s in seats), Fraction(0))),
        "pending": hand["pending_at_decision"],
        "eligible_pots": hand["eligible_pots"],
    }


def validate_prefix(p):
    require(set(p) == {"schema", "decision_key", "game", "units", "street", "boards",
                       "actor", "hero_cards", "seats", "actions", "pending",
                       "eligible_pots", "pot", "preflop_actions"}, "unexpected_prefix_fields")
    require(p.get("schema") == PREFIX, "unsupported_prefix_schema")
    require(p.get("game") == "plo4_high_cash", "unsupported_game")
    require(p.get("units") == "BB", "incompatible_units")
    require(p.get("street") == "flop", "unsupported_street")
    require(isinstance(p.get("decision_key"), str) and p["decision_key"].startswith("local-")
            and len(p["decision_key"]) > 6, "invalid_decision_key")
    require(isinstance(p.get("boards"), list) and len(p["boards"]) == 1, "multiple_boards")
    board = holding(p["boards"][0], 3)
    hero = holding(p["hero_cards"], 4)
    require(not board & hero, "known_card_conflict")
    require(p.get("pending") == [p.get("actor")], "pending_response")
    require(p.get("eligible_pots") == 1, "unequal_eligible_pots")
    seats = p["seats"]
    require(len(seats) == 3 and len(set(s["seat"] for s in seats)) == 3, "unsupported_seats")
    ids = [s["seat"] for s in seats]
    require(all(set(s) == {"seat", "prior", "starting_stack", "street", "total",
                           "remaining", "status"} for s in seats), "unexpected_seat_fields")
    actor = p["actor"]
    require(actor in ids, "unknown_actor")
    prior = {s["seat"]: amount(s["prior"]) for s in seats}
    stacks = {s["seat"]: amount(s["starting_stack"]) for s in seats}
    preflop = dict.fromkeys(ids, Fraction(0))
    for index, event in enumerate(p["preflop_actions"]):
        require(set(event) == {"index", "seat", "kind", "added", "to"}, "unexpected_action_fields")
        require(event["index"] == index and event["seat"] in ids, "invalid_preflop_action")
        seat, kind = event["seat"], event["kind"]
        added, to = amount(event["added"]), amount(event["to"])
        require(preflop[seat] + added == to and added > 0, "preflop_amount_mismatch")
        highest = max(preflop.values())
        require((kind == "post" and index < 2) or (kind == "raise" and to > highest)
                or (kind == "call" and to == highest), "invalid_preflop_action")
        preflop[seat] = to
    require(preflop == prior and len(set(prior.values())) == 1, "prior_contribution_mismatch")
    street = dict.fromkeys(ids, Fraction(0))
    folded = set()
    pending = list(ids)  # Seats are supplied in postflop action order.
    for seat in ids:
        require(prior[seat] <= stacks[seat], "stack_exceeded")
    for index, event in enumerate(p["actions"]):
        require(set(event) == {"index", "seat", "kind", "added", "to"}, "unexpected_action_fields")
        require(event["index"] == index, "action_index")
        seat, kind = event["seat"], event["kind"]
        require(seat in ids and seat not in folded, "invalid_action_seat")
        require(bool(pending) and pending[0] == seat, "action_out_of_turn")
        pending.pop(0)
        require(kind in ("bet", "raise", "call", "fold", "check"), "unsupported_action")
        added, to = amount(event["added"]), amount(event["to"])
        require(street[seat] + added == to, "amount_to_mismatch")
        highest = max(street.values())
        if kind in ("fold", "check"):
            require(added == 0, "nonzero_pass")
            if kind == "check":
                require(street[seat] == highest, "invalid_check")
        elif kind == "call":
            require(to == highest and added > 0, "invalid_call")
        else:
            require(to > highest and added > 0, "invalid_raise")
            require((kind == "bet") == (highest == 0), "invalid_raise")
        street[seat] = to
        require(prior[seat] + to <= stacks[seat], "stack_exceeded")
        if kind == "fold":
            folded.add(seat)
        if kind in ("bet", "raise"):
            start = ids.index(seat)
            pending = [s for s in ids[start + 1:] + ids[:start]
                       if s not in folded and prior[s] + street[s] < stacks[s]]
    require(pending == [actor], "pending_response")
    for s in seats:
        seat = s["seat"]
        require(amount(s["street"]) == street[seat], "street_contribution_mismatch")
        require(amount(s["total"]) == prior[seat] + street[seat], "total_contribution_mismatch")
        require(amount(s["remaining"]) == stacks[seat] - prior[seat] - street[seat],
                "remaining_stack_mismatch")
        require(s["status"] == ("folded" if seat in folded else "live"), "eligibility_mismatch")
    live = [actor] + [seat for seat in ids if seat != actor and seat not in folded]
    dead = [seat for seat in ids if seat in folded]
    require(actor not in folded and len(live) in (2, 3) and len(dead) <= 1, "unsupported_eligibility")
    require(all(stacks[s] == prior[s] + street[s] for s in live[1:]), "live_raise")
    price = max(street[s] for s in live) - street[actor]
    require(price > 0 and stacks[actor] - prior[actor] - street[actor] >= price, "invalid_call_price")
    matched = prior[actor] + street[actor] + price
    require(all(prior[s] + street[s] == matched for s in live[1:])
            and all(prior[s] + street[s] <= matched for s in dead), "unequal_eligible_pots")
    require(sum(prior.values()) + sum(street.values()) == amount(p["pot"]), "pot_mismatch")
    return live, dead, street, price


def command(p, model, evaluator):
    live, folded, street, price = validate_prefix(p)
    require(set(model) == {"schema", "prefix_sha256", "revision", "units", "conditioning",
                           "payoff", "rake", "joint_deals"}, "unexpected_model_fields")
    require(model.get("schema") == MODEL, "unsupported_model_schema")
    require(model.get("prefix_sha256") == digest(p), "prefix_digest_mismatch")
    require(isinstance(model.get("revision"), str) and bool(model["revision"]), "missing_model_revision")
    require(model.get("units") == p["units"], "incompatible_units")
    require(model.get("conditioning") == "at_node_posterior", "missing_conditioning")
    require(model.get("payoff") == "high_only", "unknown_payoff")
    rake = model["rake"]
    require(set(rake) == {"fraction", "cap"}, "unexpected_rake_fields")
    fraction, cap = amount(rake["fraction"]), amount(rake["cap"])
    require(fraction <= 1, "invalid_rake")
    args = [str(evaluator), "--board", p["boards"][0], "--live", str(len(live)),
            "--actor", "0", "--folded", str(len(folded)), "--pot", cli_number(amount(p["pot"])),
            "--contributions", ",".join(cli_number(amount(next(seat["total"] for seat in p["seats"]
                if seat["seat"] == s))) for s in live + folded),
            "--legal-actions", "call,fold", "--conditioning", model["conditioning"],
            "--payoff", model["payoff"], "--further-action", "0", "--big-blind", "1",
            "--rake-fraction", cli_number(fraction), "--rake-cap", cli_number(cap)]
    deals = model.get("joint_deals")
    require(isinstance(deals, list) and 0 < len(deals) <= 48, "invalid_joint_deals")
    board = holding(p["boards"][0], 3)
    hero = holding(p["hero_cards"], 4)
    for deal in deals:
        require(set(deal) == {"live", "folded", "weight"}, "unexpected_deal_fields")
        require(len(deal["live"]) == len(live) and len(deal["folded"]) == len(folded),
                "joint_seat_count")
        masks = [holding(h, 4) for h in deal["live"] + deal["folded"]]
        require(masks[0] == hero, "hero_model_mismatch")
        used = board
        for mask in masks:
            require(not used & mask, "illegal_card_collision")
            used |= mask
        weight = amount(deal["weight"])
        require(weight > 0, "invalid_weight")
        cards = "|".join(deal["live"] + deal["folded"])
        args.extend(["--joint-deal", cards + ":" + cli_number(weight)])
    return args, {"eligible_seats": live, "folded_seats": folded, "call_price": str(price),
                  "gross_pot": p["pot"], "units": p["units"]}


def replay(prefix, model, evaluator):
    trace = {"schema": TRACE, "decision_key": prefix.get("decision_key"),
             "prefix_sha256": digest(prefix), "model_sha256": digest(model),
             "model_revision": model.get("revision"), "status": "abstained",
             "reason": None, "binding": None}
    try:
        args, binding = command(prefix, model, evaluator)
        trace["binding"] = binding
        # The explicitly supplied evaluator receives validated arguments without a shell.
        proc = subprocess.run(args, capture_output=True, text=True, timeout=120, check=False)  # nosec B603  # nosemgrep
        result = json.loads(proc.stdout)
        require(result.get("schema") == "pe-plo4-flop-call-ev/v1", "unexpected_evaluator_schema")
        if proc.returncode != 0 or result.get("status") != "ok":
            trace["reason"] = result.get("abstention_reason") or "evaluator_refused"
            return trace, result
        trace["status"] = "ok"
        trace["coverage"] = {key: result["local_result"][key]
                             for key in ("compatible_mass", "legal_joint_deals", "coverage")}
        return trace, result
    except Refusal as exc:
        trace["reason"] = str(exc)
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
        trace["reason"] = "malformed_input_or_evaluator_failure"
    return trace, None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--evaluator", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    prefix, model = (json.loads(path.read_text()) for path in (args.prefix, args.model))
    trace, result = replay(prefix, model, args.evaluator.resolve())
    args.output_dir.mkdir(parents=True, exist_ok=True)
    if any((args.output_dir / name).exists() for name in ("trace.json", "result.json")):
        parser.error("output directory already contains trace.json or result.json")
    (args.output_dir / "trace.json").write_text(json.dumps(trace, indent=2) + "\n")
    result_path = args.output_dir / "result.json"
    if result is not None:
        result_path.write_text(json.dumps(result, indent=2) + "\n")
    raise SystemExit(0 if trace["status"] == "ok" else 2)


if __name__ == "__main__":
    main()
