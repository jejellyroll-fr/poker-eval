"""Independent checks for the bounded PLO4 portfolio experiment."""
import unittest

from research.portfolio_cfr.plo4 import Campaign, load_game
from research.cd_cfr.plo_river_campaign import traversal


def value(game, p):
    n = game["hands"]
    half, bet = float(game["half"]), float(game["bet"])
    result = 0.
    for i, j, w, sign in game["pairs"]:
        x, y, z, v = p[i], p[n+j], p[2*n+i], p[3*n+j]
        show = sign*half
        called = sign*(half+bet)
        root_bet = (1-v)*half + v*called
        check = (1-y)*show + y*((1-z)*-half + z*called)
        result += w/game["mass"]*((1-x)*check + x*root_bet)
    return result


class PloPortfolioTests(unittest.TestCase):
    def test_feedback_matches_independent_payoff_differences(self):
        game = load_game("k9_certified")
        n = game["hands"]
        p = [.15 + .7*(i+1)/(4*n+1) for i in range(4*n)]
        delta = traversal(game, p)
        for k, d in enumerate(delta):
            low, high = p[:], p[:]
            low[k], high[k] = 0., 1.
            own = 1-p[k-2*n] if 2*n <= k < 3*n else 1.
            sign = 1 if k < n or 2*n <= k < 3*n else -1
            self.assertAlmostEqual(sign*(value(game, high)-value(game, low)), own*d, places=10)

    def test_resume_and_identity(self):
        game = load_game("a7_dry")
        for mode in ("rm", "rmplus", "portfolio"):
            a = Campaign(game, mode, 20)
            for _ in range(7):
                a.step()
            b = Campaign.restore(game, a.checkpoint())
            for _ in range(13):
                a.step()
                b.step()
            self.assertEqual(a.checkpoint(), b.checkpoint())
            self.assertGreaterEqual(a.gap(), 0)
            with self.assertRaises(ValueError):
                a.step()
            broken = a.checkpoint()
            broken["body"]["rounds"] = 2
            with self.assertRaises(ValueError):
                Campaign.restore(game, broken)
            with self.assertRaises(ValueError):
                Campaign.restore(load_game("qj_wet"), a.checkpoint())


if __name__ == "__main__":
    unittest.main()
