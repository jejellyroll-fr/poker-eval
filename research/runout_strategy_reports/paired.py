"""Join explicit baseline and lock-scenario decisions without inferring reach."""
from dataclasses import dataclass
from math import fsum, isclose, isfinite

from .report import _cards
from .numeric import checked_product, weighted_mean


@dataclass(frozen=True, order=True)
class DecisionKey:
    prefix: tuple  # ordered (seat, semantic action including size) pairs
    actor: int
    board: tuple  # ordered flop, turn, river
    actions: tuple  # semantic response actions including sizes

    def __post_init__(self):
        _cards(self.board)
        if (len(self.board) != 5 or self.actor not in (0, 1) or not self.actions or
                len(set(self.actions)) != len(self.actions) or
                any(not isinstance(a, str) or not a for a in self.actions) or
                any(p not in (0, 1) or not a for p, a in self.prefix)):
            raise ValueError("invalid river decision key")


@dataclass(frozen=True)
class Evidence:
    key: DecisionKey
    chance: float
    reach: float  # conditional on board, to the decision before the exact bet
    bet_probability: float  # conditional exposure to the exact bet
    frequencies: tuple | None
    ev: tuple | None = None
    lock: str = "none"  # none, enforced, excluded
    reason: str | None = None
    sampled: bool | None = None  # None means coverage was not declared

    def __post_init__(self):
        if any(not isfinite(x) or not 0 <= x <= 1
               for x in (self.chance, self.reach, self.bet_probability)):
            raise ValueError("invalid probability")
        if self.lock not in ("none", "enforced", "excluded") or (self.lock == "excluded" and not self.reason):
            raise ValueError("invalid lock status")
        if self.sampled is not None and type(self.sampled) is not bool:
            raise ValueError("invalid policy coverage")
        if self.frequencies is not None and (
                len(self.frequencies) != len(self.key.actions) or
                any(not isfinite(x) or x < 0 for x in self.frequencies) or
                abs(fsum(self.frequencies) - 1) > 1e-9):
            raise ValueError("invalid policy")
        if self.ev is not None and (len(self.ev) != len(self.key.actions) or
                                    any(not isfinite(x) for x in self.ev)):
            raise ValueError("invalid action EV")

    @property
    def exposure(self):
        return checked_product(self.chance, self.reach, self.bet_probability)


@dataclass(frozen=True)
class Study:
    tree: str
    generation: str
    game: str
    utility: str
    averaging: str
    rows: tuple
    root_ev: float | None = None
    root_ev_source: str | None = None

    def __post_init__(self):
        if not all((self.tree, self.generation, self.game, self.utility, self.averaging)):
            raise ValueError("incomplete study identity")
        if self.root_ev is not None and (not isfinite(self.root_ev) or not self.root_ev_source):
            raise ValueError("root EV requires independent evidence")


def _index(study):
    rows = {}
    for row in study.rows:
        if row.key in rows and rows[row.key] != row:
            raise ValueError("conflicting duplicate decision")
        rows[row.key] = row
    return rows


def paired_report(baseline, scenario, selection, *, reference=None):
    """Compare only declared keys. Each study uses its own reach and bet exposure."""
    if (baseline.tree, baseline.game, baseline.utility, baseline.averaging) != (
            scenario.tree, scenario.game, scenario.utility, scenario.averaging):
        raise ValueError("incompatible study semantics")
    if reference not in (None, "baseline", "scenario"):
        raise ValueError("reference must be baseline or scenario")
    selected = set(selection)
    if len(selected) != len(selection):
        raise ValueError("duplicate selection")
    if len({k.actions for k in selected}) > 1:
        raise ValueError("selection must have one response vocabulary")
    indexes = (_index(baseline), _index(scenario))
    joined, missing = [], []
    for key in sorted(selected):
        a, b = (idx.get(key) for idx in indexes)
        if a is not None and b is not None:
            # A zero-probability board cannot match a positive one, however
            # small. Compare positive probabilities with relative tolerance.
            same_chance = (a.chance == b.chance if not a.chance or not b.chance
                           else isclose(a.chance, b.chance, rel_tol=1e-9, abs_tol=0.0))
            if not same_chance:
                raise ValueError("paired chance weights differ")
        if a is None or b is None:
            missing.append(key)
        joined.append((key, a, b))

    def summarize(study, index):
        rows = [index[k] for k in sorted(selected) if k in index]
        known = [r for r in rows if r.frequencies is not None]
        mass = fsum(r.exposure for r in rows)
        observed = fsum(r.exposure for r in known)
        frequencies = None if not observed else tuple(
            weighted_mean((r.exposure, r.frequencies[i]) for r in known)
            for i in range(len(known[0].key.actions)))
        ev = None
        if observed and all(r.ev is not None for r in known if r.exposure > 0):
            ev = tuple(weighted_mean((r.exposure, r.ev[i]) for r in known if r.exposure > 0)
                       for i in range(len(known[0].key.actions)))
        locks = {status: fsum(r.exposure for r in rows if r.lock == status)
                 for status in ("none", "enforced", "excluded")}
        outside = [{"key": k, "reason": "outside_selection", "lock": index[k].lock}
                   for k in sorted(index.keys() - selected) if index[k].lock != "none"]
        coverage = {
            "exhaustive": fsum(r.exposure for r in known if r.sampled is False),
            "sampled": fsum(r.exposure for r in known if r.sampled is True),
            "unknown": fsum(r.exposure for r in known if r.sampled is None),
            "missing_policy": fsum(r.exposure for r in rows if r.frequencies is None),
        }
        warnings = []
        if any(r.frequencies is None and r.exposure > 0 for r in rows):
            warnings.append("missing_policy")
        if any(r.sampled is True and r.exposure > 0 for r in known):
            warnings.append("sampled_policy_coverage")
        if any(r.sampled is None and r.exposure > 0 for r in known):
            warnings.append("unknown_policy_coverage")
        if observed and ev is None:
            warnings.append("missing_ev")
        if not observed:
            warnings.append("zero_policy_exposure")
        if len(rows) != len(selected):
            warnings.append("missing_decisions")
        return {"tree": study.tree, "generation": study.generation,
                "root_ev": study.root_ev, "root_ev_source": study.root_ev_source,
                "exposure": mass, "policy_exposure": observed,
                "policy_coverage_exposure": coverage, "warnings": warnings,
                "frequencies": frequencies, "conditional_action_ev": ev,
                "attempted_lock_exposure": locks["enforced"] + locks["excluded"],
                "enforced_lock_exposure": locks["enforced"],
                "excluded_lock_exposure": locks["excluded"],
                "excluded_locks": [{"key": r.key, "reason": r.reason} for r in rows if r.lock == "excluded"] + outside}

    common = None
    if reference is not None:
        ref_index = 1 if reference == "scenario" else 0
        weighted = [(pair[ref_index].exposure, pair) for _, *pair in joined
                    if pair[ref_index] is not None]
        matched = [(weight, pair) for weight, pair in weighted
                   if all(row is not None and row.frequencies is not None for row in pair)]
        total = fsum(weight for weight, _ in weighted)
        covered = fsum(weight for weight, _ in matched)
        # A missing reference row has unknown weight, so coverage cannot be complete.
        complete = (all((a, b)[ref_index] is not None for _, a, b in joined)
                    and all(weight == 0 or all(r is not None and r.frequencies is not None for r in pair)
                            for weight, pair in weighted))

        def reweight(index, attribute):
            positive = [(weight, pair[index]) for weight, pair in matched if weight > 0]
            if not covered or any(getattr(row, attribute) is None for _, row in positive):
                return None
            return tuple(weighted_mean((weight, getattr(row, attribute)[i]) for weight, row in positive)
                         for i in range(len(positive[0][1].key.actions)))

        common = {"reference": reference, "reference_exposure": total,
                  "matched_exposure": covered, "complete": complete,
                  "scope": "matched policies under reference exposure",
                  **{label: {"frequencies": reweight(i, "frequencies"),
                             "conditional_action_ev": reweight(i, "ev")}
                     for i, label in enumerate(("baseline", "scenario"))}}

    return {"schema": "pe-paired-reach/v1", "certified": False,
            "weight_definition": "board chance * conditional decision reach * exact bet probability",
            "utility": baseline.utility, "averaging": baseline.averaging,
            "baseline": summarize(baseline, indexes[0]), "scenario": summarize(scenario, indexes[1]),
            "missing_pairs": missing,
            "warnings": (["missing_pairs"] if missing else []) +
                        (["missing_policy"] if any(r is not None and r.frequencies is None
                                                  for _, a, b in joined for r in (a, b)) else []),
            "common_reference": common,
            "rows": [{"key": k, "baseline": a, "scenario": b} for k, a, b in joined]}


def from_document(document, *, reference=None):
    if document.get("schema") != "pe-paired-input/v1":
        raise ValueError("unsupported paired input schema")

    def key(raw):
        return DecisionKey(tuple(tuple(p) for p in raw["prefix"]), raw["actor"],
                           tuple(raw["board"]), tuple(raw["actions"]))

    def study(raw):
        rows = []
        for item in raw["rows"]:
            rows.append(Evidence(key(item["key"]), item["chance"], item["reach"],
                                 item["bet_probability"],
                                 tuple(item["frequencies"]) if item.get("frequencies") is not None else None,
                                 tuple(item["ev"]) if item.get("ev") is not None else None,
                                 item.get("lock", "none"), item.get("reason"), item.get("sampled")))
        return Study(raw["tree"], raw["generation"], raw["game"], raw["utility"],
                     raw["averaging"], tuple(rows), raw.get("root_ev"), raw.get("root_ev_source"))

    return paired_report(study(document["baseline"]), study(document["scenario"]),
                         [key(k) for k in document["selection"]], reference=reference)


if __name__ == "__main__":
    import argparse
    from dataclasses import asdict
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="paired input JSON file")
    parser.add_argument("--reference", choices=("baseline", "scenario"),
                        help="also pool both policies using this study's exposure")
    args = parser.parse_args()
    with open(args.input, encoding="utf-8") as source:
        result = from_document(json.load(source), reference=args.reference)
    print(json.dumps(result, default=asdict, allow_nan=False, sort_keys=True, indent=2))
