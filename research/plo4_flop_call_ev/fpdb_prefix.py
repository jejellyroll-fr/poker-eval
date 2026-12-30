"""Project the pinned FPDB closing-flop export into the offline EV contract."""
import argparse
import json
import re
from fractions import Fraction
from pathlib import Path

from .prefix_adapter import Refusal, require, validate_prefix

SEATS = {"SB": "s0", "BB": "s1", "BU": "s2"}
KINDS = {"raises": "raise", "calls": "call", "bets": "bet",
         "folds": "fold", "checks": "check"}
FIELDS = {"schema", "version", "decision_id", "street", "legal_options", "unit",
          "big_blind_cents", "small_blind_cents", "currency", "posts", "actions",
          "flop_action_index", "seats", "actor", "board", "hero_cards",
          "gross_pot_cents", "to_call_cents", "pot_after_call_cents"}


def project_fpdb_decision(public):
    """Convert factual public fields only and replay all contributions."""
    try:
        require(set(public) == FIELDS, "unexpected_fpdb_fields")
        require(public["schema"] == "fpdb-3/plo4-closing-flop"
                and type(public["version"]) is int and public["version"] == 1,
                "unsupported_fpdb_schema")
        require(public["street"] == "FLOP" and public["legal_options"] == ["fold", "call"],
                "unsupported_fpdb_decision")
        require(isinstance(public["decision_id"], str)
                and re.fullmatch(r"[0-9a-f]{64}", public["decision_id"]), "invalid_fpdb_id")
        bb = public["big_blind_cents"]
        require(public["unit"] == "currency_cents" and type(bb) is int and bb > 0,
                "invalid_units")
        require(isinstance(public["currency"], str)
                and re.fullmatch(r"[A-Z]{3}", public["currency"]), "invalid_currency")

        def cents(value):
            require(type(value) is int and value >= 0, "invalid_amount")
            return value

        def amount(value):
            return str(Fraction(cents(value), bb))

        def seat(name):
            require(name in SEATS, "unsupported_seat")
            return SEATS[name]

        prior = dict.fromkeys(SEATS, 0)
        street = dict.fromkeys(SEATS, 0)
        preflop, flop = [], []
        require(len(public["posts"]) == 2, "unsupported_posts")
        require([(p["seat"], p["kind"]) for p in public["posts"]]
                == [("SB", "small blind"), ("BB", "big blind")], "unsupported_posts")
        small = cents(public["small_blind_cents"])
        require(0 < small <= bb and public["posts"][0]["added_cents"] == small
                and public["posts"][1]["added_cents"] == bb, "blind_amount_mismatch")
        for post in public["posts"]:
            require(set(post) == {"seat", "kind", "added_cents"}, "unexpected_post_fields")
            name = post["seat"]
            require(post["kind"] in {"small blind", "big blind"}, "unsupported_post")
            added = cents(post["added_cents"])
            prior[name] += added
            preflop.append({"index": len(preflop), "seat": seat(name), "kind": "post",
                            "added": amount(added), "to": amount(prior[name])})
        for index, event in enumerate(public["actions"]):
            require(set(event) == {"index", "seat", "kind", "street", "added_cents",
                                   "to_cents"} and type(event["index"]) is int
                    and event["index"] == index, "invalid_fpdb_action")
            name, kind = event["seat"], KINDS[event["kind"]]
            added = cents(event["added_cents"])
            if event["street"] == "PREFLOP":
                require(not flop, "future_action")
                prior[name] += added
                require(kind in {"raise", "call"} and cents(event["to_cents"]) == prior[name],
                        "preflop_amount_mismatch")
                preflop.append({"index": len(preflop), "seat": seat(name), "kind": kind,
                                "added": amount(added), "to": amount(prior[name])})
            else:
                require(event["street"] == "FLOP", "future_action")
                street[name] += added
                if kind in {"fold", "check"}:
                    require(event["to_cents"] is None and added == 0, "flop_amount_mismatch")
                else:
                    require(type(event["to_cents"]) is int and event["to_cents"] == street[name],
                            "flop_amount_mismatch")
                flop.append({"index": len(flop), "seat": seat(name), "kind": kind,
                             "added": amount(added), "to": amount(street[name])})
        require(type(public["flop_action_index"]) is int
                and public["flop_action_index"] == len(flop), "flop_index_mismatch")
        by_name = {}
        for row in public["seats"]:
            require(set(row) == {"seat", "behind_cents", "eligible", "street_cents", "total_cents"}
                    and type(row["eligible"]) is bool and row["seat"] not in by_name,
                    "invalid_fpdb_seat")
            by_name[row["seat"]] = row
        require(set(by_name) == set(SEATS), "unsupported_seats")
        seats = []
        for name in SEATS:
            row = by_name[name]
            total, behind = cents(row["total_cents"]), cents(row["behind_cents"])
            require(cents(row["street_cents"]) == street[name] and total == prior[name] + street[name],
                    "contribution_mismatch")
            seats.append({"seat": seat(name), "prior": amount(prior[name]),
                          "street": amount(street[name]), "total": amount(total),
                          "remaining": amount(behind), "starting_stack": amount(total + behind),
                          "status": "live" if row["eligible"] else "folded"})
        actor = seat(public["actor"])
        prefix = {"schema": "closing-plo4-prefix/v1", "decision_key": "local-" + public["decision_id"],
                  "game": "plo4_high_cash", "units": "BB", "street": "flop",
                  "boards": ["".join(public["board"])], "hero_cards": "".join(public["hero_cards"]),
                  "actor": actor, "seats": seats, "actions": flop, "preflop_actions": preflop,
                  "pending": [actor], "eligible_pots": 1, "pot": amount(public["gross_pot_cents"])}
        _, _, _, price = validate_prefix(prefix)
        require(price == Fraction(cents(public["to_call_cents"]), bb), "call_price_mismatch")
        require(Fraction(cents(public["pot_after_call_cents"]), bb) == Fraction(prefix["pot"]) + price,
                "pot_after_call_mismatch")
        return prefix
    except (KeyError, TypeError, ArithmeticError) as exc:
        raise Refusal("malformed_fpdb_prefix") from exc


def select_fpdb_decision(document, decision_id):
    require(set(document) == {"schema", "version", "coverage", "decisions"}
            and document["schema"] == "fpdb-3/plo4-closing-flop"
            and type(document["version"]) is int and document["version"] == 1,
            "unsupported_fpdb_export")
    rows = document["decisions"]
    coverage = document["coverage"]
    require(isinstance(coverage, dict)
            and set(coverage) == {"eligible", "exported", "hands_in_scope", "skipped"}
            and all(type(coverage[k]) is int and coverage[k] >= 0
                    for k in ("eligible", "exported", "hands_in_scope"))
            and isinstance(coverage["skipped"], dict)
            and isinstance(rows, list) and coverage["exported"] == len(rows)
            and coverage["eligible"] >= len(rows),
            "invalid_export_coverage")
    require(all(isinstance(row, dict) for row in rows), "invalid_export_row")
    matches = [row for row in rows if row.get("decision_id") == decision_id]
    require(len(matches) == 1, "decision_not_unique")
    return project_fpdb_decision(matches[0])


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate_fpdb_field")
        result[key] = value
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, required=True)
    parser.add_argument("--decision-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    prefix = select_fpdb_decision(
        json.loads(args.export.read_text(), object_pairs_hook=unique_fields), args.decision_id)
    with args.output.open("x") as output:
        json.dump(prefix, output, indent=2, sort_keys=True)
        output.write("\n")


if __name__ == "__main__":
    main()
