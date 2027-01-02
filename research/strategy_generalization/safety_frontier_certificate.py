"""Independent exact audit of the frozen safety frontier transfer report."""
import argparse
import hashlib
import json
from fractions import Fraction as F
from pathlib import Path

SOURCE_SHA256 = "1ee359a532ca09a3baf8fa79a44c6b7afc8ded4f2e3acf50522021c11eb40fa2"
ADVERSE = ("overfold_stress_seat0", "underfold_stress_seat0")
KEYS = ("nominal_ev_chips", "max_regret_chips", "max_downside_chips")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def distribution(weights, names):
    require(isinstance(weights, dict) and set(weights) <= set(names), "unknown distribution IDs")
    result = {name: F(weights.get(name, 0)) for name in names}
    require(min(result.values()) >= 0 and sum(result.values()) == 1, "invalid distribution")
    return result


def values(matrix, weights):
    return {m: sum(weights[c] * F(matrix[c][m]) for c in matrix)
            for m in next(iter(matrix.values()))}


def scores(matrix, weights, adverse, prior=None):
    v = values(matrix, weights)
    if prior is None:
        prior = {m: F(1, len(v)) for m in v}
    return dict(zip(KEYS, (
        sum(prior[m] * v[m] for m in v),
        max(max(F(row[m]) for row in matrix.values()) - v[m] for m in v),
        max([F(0)] + [F(matrix["r0"][m]) - v[m] for m in adverse]))))


def risk_values(matrix, weights, adverse):
    v = values(matrix, weights)
    return ({m: max(F(row[m]) for row in matrix.values()) - v[m] for m in v},
            {"zero": F(0), **{m: F(matrix["r0"][m]) - v[m] for m in adverse}})


def extrema(v, maximum=True):
    bound = (max if maximum else min)(v.values())
    return sorted(m for m in v if v[m] == bound)


def interval_check(segments, at, expected_active):
    require(bool(segments), "empty segments")
    end = F(0)
    cuts = {end}
    for segment in segments:
        lo, hi = F(segment["from"]), F(segment["to"])
        require(lo == end and lo < hi <= 1, "invalid segment coverage")
        mid = (lo + hi) / 2
        require(expected_active(segment) == at(mid), "incorrect interior active constraints")
        # Every reported interior winner must remain a winner at both endpoints.
        # Affine differences then prove dominance throughout the interval.
        for endpoint in (lo, hi):
            for winners, endpoint_winners in zip(at(mid), at(endpoint)):
                require(set(winners) <= set(endpoint_winners), "unreported interior switch")
        cuts.add(hi)
        end = hi
    require(end == 1, "incomplete segment coverage")
    return cuts


def audit(raw, report):
    raw = raw.replace(b"\r\n", b"\n")
    require(hashlib.sha256(raw).hexdigest() == SOURCE_SHA256, "source digest mismatch")
    require(report["schema"] == "pe-safety-frontier-transfer/v3"
            and report["source_sha256"] == SOURCE_SHA256, "report source mismatch")
    source = json.loads(raw)
    train, held = source["training_ev"], source["heldout_ev"]
    require(set(train) == set(held), "candidate sets differ")
    candidates = sorted(train)
    held_models = sorted(next(iter(held.values())))
    generators = report["training_frontier"]["generators"]
    require(len(generators) == 2, "expected two frontier generators")
    left, right = [distribution(g["weights"], candidates) for g in generators]

    def mixture(t):
        return {c: left[c] * (1 - t) + right[c] * t for c in candidates}

    def active(t):
        w = mixture(t)
        return [extrema(v) for matrix, adverse in ((train, ADVERSE), (held, held_models))
                for v in risk_values(matrix, w, adverse)]

    def check_scores(actual, matrix, w, adverse, prior=None):
        expected = scores(matrix, w, adverse, prior)
        require(all(F(actual[k]) == v for k, v in expected.items()), "incorrect scores")

    for g, w in zip(generators, (left, right)):
        check_scores(g, train, w, ADVERSE)
    require(report["active_order"] == ["training_regret", "training_downside",
                                       "heldout_regret", "heldout_downside"], "active order mismatch")
    cuts = interval_check(report["segments"], active, lambda s: s["active"])
    require(set(report["knots"]) == {str(t) for t in cuts}, "incorrect knot set")
    for t in cuts:
        knot = report["knots"][str(t)]
        w = mixture(t)
        require(distribution(knot["weights"], candidates) == w, "incorrect knot weights")
        require(knot["active"] == active(t), "incorrect knot active constraints")
        check_scores(knot["training"], train, w, ADVERSE)
        check_scores(knot["heldout"], held, w, held_models)

    for name, matrix in (("training", train), ("heldout", held)):
        envelope = report["all_prior_nominal_ev"][name]
        a, b = values(matrix, left), values(matrix, right)
        lines = {m: (a[m], b[m] - a[m]) for m in a}
        require(set(envelope["model_ev_lines"]) == set(lines), "incorrect model lines")
        for m, (intercept, slope) in lines.items():
            line = envelope["model_ev_lines"][m]
            require((F(line["intercept"]), F(line["slope"])) == (intercept, slope), "incorrect EV line")
        uniform = envelope["uniform_ev_line"]
        require((F(uniform["intercept"]), F(uniform["slope"])) ==
                tuple(sum(v[i] for v in lines.values()) / len(lines) for i in (0, 1)), "incorrect uniform line")

        def ev(t):
            return {m: a + b * t for m, (a, b) in lines.items()}

        def winners(t):
            return [extrema(ev(t)), extrema(ev(t), False)]

        ecuts = interval_check(envelope["segments"], winners,
                               lambda s: [s["maximizing_models"], s["minimizing_models"]])
        require(set(envelope["knots"]) == {str(t) for t in ecuts}, "incorrect envelope knot set")
        for t in ecuts:
            knot, v = envelope["knots"][str(t)], ev(t)
            require((F(knot["minimum"]), F(knot["maximum"])) == (min(v.values()), max(v.values()))
                    and [knot["maximizing_models"], knot["minimizing_models"]] == winners(t),
                    "incorrect envelope knot")

    models = sorted(next(iter(train.values())))
    priors = {"uniform": {m: F(1, len(models)) for m in models}}
    priors.update({f"point:{m}": {n: F(n == m) for n in models} for m in models})
    require(set(report["prior_sensitivity"]) == set(priors), "incorrect sensitivity priors")
    for name, prior in priors.items():
        entry = report["prior_sensitivity"][name]
        require(distribution(entry["prior"], models) == prior, "incorrect prior")
        gs, hs = entry["training_frontier"]["generators"], entry["heldout_at_generators"]
        require(len(gs) == len(hs) and bool(gs), "incorrect sensitivity generators")
        for g, h in zip(gs, hs):
            w = distribution(g["weights"], candidates)
            check_scores(g, train, w, ADVERSE, prior)
            require(distribution(h["weights"], candidates) == w, "heldout weights differ")
            check_scores(h["scores"], held, w, held_models)
    return {"segments": len(report["segments"]), "priors": len(priors), "status": "verified"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(audit(args.source.read_bytes(), json.loads(args.report.read_bytes())), sort_keys=True))


if __name__ == "__main__":
    main()
