# Weighted PLO4 full-public-chance reference

The reference in `plo4_weighted_full_cfr.py` combines the weighted private
ranges and blockers from `plo4.py` with the full ordered public deck. There
are 12 compatible private pairs and 1,640 ordered turn/river completions per
pair, giving 19,680 deals. Each pair is weighted by the product of its range
weights and each legal ordered completion is uniform conditional on the pair.
The independent showdown OOP share is 38881/72160.

The game starts with a 10 BB pot, 5 BB sunk per seat and 100 BB behind,
with zero rake. OOP acts first on each street. The action menu is check,
pot bet capped by the effective stack, fold and call. It excludes raises
and other bet sizes.
The lock fixes OOP fold probabilities to 0.8, 0.2, 0.6 and 0.4 by hand
after five checks and an IP river pot bet. The default locks only turn 2d.
The recorded report locks that history on every turn.

The recorded A/B legal gaps are 0.019922 and 0.019608 BB. A/B/C OOP root
values are 1.754608, 1.581024 and 2.576828 BB. B reaches the target with
probability 0.048178, and its unrestricted OOP deviation gain is 0.995804 BB.
The admissible OOP gain is 0.010241 BB. These values apply to the stated
bounded betting menu.

A and B use CFR+ with legal best-response gaps. B fixes the specified OOP
rows and leaves other decisions free. C is OOP's unrestricted best response
to the B opponent policy at every decision. C is not an equilibrium claim.
The report includes flow and lock residuals, root policies, target reach,
conditional target hand distributions, their total variation, and
decision-visit weighted street values and action frequencies. A gap above
the requested tolerance leaves `converged` false and the CLI exits with 2.
Action EVs are weighted over reached decisions where that action is available.
Their availability masses are included because different actions can
correspond to different sets of decisions.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -m research.node_lock_wave1.plo4_weighted_full_cfr \
  --lock-turn any --iterations 8000 --tolerance .02
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -m unittest discover \
  -s tests -p test_plo4_weighted_full_cfr.py -v
```

NumPy and SciPy are required for solving. `--restricted` runs a smaller
public-card control. The test compares that control with an independent
sequence-form LP. Full-deck showdown coverage and this reference's strategic
results do not certify the production traversal on the full weighted game.
