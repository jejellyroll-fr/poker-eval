# Learned discount schedules

This is an offline research harness. The core solver has no ML dependencies.
The frozen DDCFR policy is the published ES checkpoint from
[the authors' MIT-licensed repository](https://github.com/rpSebastian/DDCFR),
commit `0e4de9b3015640b3abceb431a9ff45cb18bbcd75`.
The checkpoint SHA-256 is recorded in `provider.py`. The loader accepts only
that archive and a restricted set of tensor operations. It does not import
PyTorch or execute arbitrary pickle globals. Solver code, model and reference
data are read from an isolated archive of the pinned Git commit. Untracked
and ignored files in the supplied checkout are excluded.

The [ICLR paper](https://proceedings.iclr.cc/paper_files/paper/2024/hash/a89331e2ecbbd9d9618bc94717a91155-Abstract-Conference.html)
uses a learned policy for discount parameters. The ES model observes elapsed
iterations and normalized log exploitability, then chooses alpha, beta, gamma
and a duration from 1, 2, 5, 10 or 20 iterations. The first observation uses
zero elapsed iterations. The upstream solver uses alternating updates and
evaluates exploitability at each iteration. The harness imports the pinned
upstream solver code with type-only logging and game configuration substitutes.
The network is evaluated in NumPy F64.

The replay contract supports DCFR triples and PCFR+ averaging gamma, using
one-based solver iterations and a content hash bound to the policy and upstream
commit. A missing or incompatible replay raises an error. Checkpoint cursors
reconstruct the solver by replaying the recorded prefix. Verification checks
the schedule identity and each recorded curve point. This is a research
interface. Native PCFR+ does not
consume the learned DDCFR checkpoint. A [separate DPCFR+ pilot](DPCFR.md)
trains and evaluates an averaging policy in Python. Native dynamic gamma
integration remains unvalidated. DPCFR+ learns the
averaging schedule of predictive CFR+, while PDCFR+ is a separate algorithm.

## Reproduce

Use an isolated Python environment with NumPy and OpenSpiel. The local run used
Python 3.11.15, NumPy 2.4.6 and OpenSpiel 2.0.2. The upstream repository pins
older dependencies for its full training stack. The harness only requires the
solver dependencies.

```bash
git clone https://github.com/rpSebastian/DDCFR.git /tmp/DDCFR
git -C /tmp/DDCFR checkout 0e4de9b3015640b3abceb431a9ff45cb18bbcd75
python3 -m pip install numpy==2.4.6 open-spiel==2.0.2 scipy==1.17.1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python3 -m research.learned_schedules.run --upstream /tmp/DDCFR \
  --game kuhn_poker --iterations 1000 --verify-replay --output /tmp/kuhn-ddcfr.json
python3 -m research.learned_schedules.run --upstream /tmp/DDCFR \
  --game leduc_poker --iterations 1000 --steps 10 --output /tmp/leduc-ddcfr.json
python3 -m unittest tests.test_learned_schedules
``

The native fixed PCFR+ and HS-PCFR+ baselines can also be measured after
building the `test_lcfr_kuhn_reference` target from #350.

```bash
python3 -m research.learned_schedules.native_baselines \
  --binary <build-directory>/tests/test_lcfr_kuhn_reference \
  --output /tmp/native-schedules.json
```

The native policies are independently evaluated by OpenSpiel. Native results
use NashConv, which is twice the exploitability reported by the upstream
harness. The default native target is NashConv 0.002, equivalent to upstream
exploitability 0.001. Native target runs measure exact BR every iteration and
report peak RSS where supported. Wall time includes process startup. The
native schedules have no learned model or inference cost.

## Results and decision

The published Kuhn checkpoint reaches exploitability 0.000040209428 at
1,000 iterations. The reproduced value agrees with the pinned upstream CSV
within 1e-10. Kuhn is a training game. At the same horizon the held-out
Leduc prefix agrees with the upstream CSV at iteration 10, with
exploitability 1.01921415. This prefix gives no evidence of a held-out
advantage. Full 1,000-iteration Leduc reproduction remains outstanding.
The report retains the complete measured curves and schedules,
target censoring, inference, solve and BR times.

On Kuhn the first iteration below exploitability 0.001 was 35 for learned
DDCFR, 136 for fixed DCFR, 175 for HS15, 283 for HS30 and 68 for the
upstream CFR+ implementation. These are single runs. Upstream CFR+ uses
linear averaging. The native PCFR+ baselines are separate implementations
with their own averaging schedules.

The upstream training script defaults to seed 0, 1,000 epochs, 100 mirrored
perturbations per epoch and four 1,000-iteration training games. The exact
training run and wall time of the published checkpoint are not established
by the checkpoint. Training cost and amortized time-to-target therefore
remain unknown. The model archive size and parameter count are reported.
Evaluation includes exact BR at every iteration, which dominates this small
experiment. The initialization and checkpoint load times are reported
separately.

**No go for core integration or PLO4 deployment.** The reproduced training
result and short held-out prefix do not establish a repeatable advantage on
the project's PLO4 river fixtures. The [DPCFR+ pilot](DPCFR.md) measures a
separate learned policy. Matched PLO4 BR experiments and native integration
remain open.
No held-out game was used for training in this experiment.

## Frozen PLO4 schedule resume

`plo4_replay_checkpoint` saves the bounded reference solver's regrets,
predictions, previous policies, averages and next iteration. The checkpoint
binds the game, mode and full schedule identity. The replay rejects a changed
schedule or incompatible solver. The checksum detects corruption and does not
authenticate an untrusted checkpoint.

```sh
OPENBLAS_NUM_THREADS=1 python3 -m unittest tests.test_plo4_schedule_resume -v
```

Tests compare resumed and uninterrupted states at the start, inside a block
and at the end for learned and fixed schedules. The checkpoint replays
recorded actions. Use the matched experiment's `verify` to check the original
policy decisions and quality curve before trusting a schedule. Live learned
inference after resume and native checkpoint compatibility remain unverified.
