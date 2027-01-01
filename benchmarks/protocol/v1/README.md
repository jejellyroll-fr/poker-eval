# Solver neutral benchmark protocol v1

This protocol defines portable inputs and result records for comparing poker
solvers. It does not move solver rules into the benchmark layer: game rules,
chance, terminal values, and strategy evaluation remain owned by each solver
adapter or independent verifier. The protocol records hashes and units so a
result can be checked without trusting prose from a submission.

## Files

- `game-manifest.schema.json`: machine readable shape of a versioned game
  description.
- `run-report.schema.json`: machine readable shape of a solver run and its
  independent verification record.
- `history-comparison.schema.json`: machine readable shape of derived
  cross-commit history comparisons.
- `command-run-spec.schema.json`: command contract for the reference execution
  wrapper.
- `validate.py`: standard-library validator for manifests and result records,
  plus a conservative Track A comparator.
- `run.py`: solver-neutral subprocess runner that emits the versioned run
  record after an independent verifier accepts the strategy.
- `examples/kuhn-track-a.json`: exact, small, open reference fixture based on
  the repository's pinned Kuhn game definition.

Validate the example and obtain its canonical SHA-256:

```sh
python3 benchmarks/protocol/v1/validate.py manifest \
  benchmarks/protocol/v1/examples/kuhn-track-a.json
```

The canonical hash is SHA-256 over UTF-8 JSON with sorted keys, no insignificant
whitespace, and non-finite numbers rejected. Every weighted range records
positive weights; whether those weights are normalized is stated explicitly.
The action-tree hash identifies the topology and action sizing independently
of a solver's internal representation.

Validate a run report against its game manifest as well as its schema:

```sh
python3 benchmarks/protocol/v1/validate.py report run.json \
  --manifest benchmarks/protocol/v1/examples/kuhn-track-a.json
```

The runner accepts a `pe-benchmark-command/v1` file and invokes its `command`
and `verifier_command` arrays with `shell=false`. Commands may interpolate
`{game_manifest}`, `{solver_output}`, `{strategy_artifact}`, `{verifier_output}`
and `{run_dir}`. The solver writes a JSON file with a `quality` object and a
strategy artifact; the independent verifier writes a JSON file with
`status: "verified"`. Example invocation:

```sh
python3 benchmarks/protocol/v1/run.py run-spec.json \
  --run-dir build/benchmark/run-1 \
  --output build/benchmark/run-1/benchmark.json
```

Before each execution, the wrapper removes any prior report and declared raw
outputs from the run directory. The report, raw outputs, and command logs must
resolve to distinct paths, so reusing a run directory cannot reuse stale
evidence or overwrite a hashed strategy artifact. Outputs also cannot alias
the command spec, game manifest, or action-tree artifact. The run precision
must match the manifest, and timeout handling terminates the command's process
group so worker descendants cannot write late outputs.

The wrapper records end-to-end wall time (solver plus verification), the
solver-process and verifier durations separately, and the operating system's
child-process peak-RSS counter, then hashes the output strategy and verifier
report. This counter is a process high-water mark, not whole-machine memory;
record the hardware and OS in `conditions`. The command contract is an adapter port: each
solver supplies its own command and exact verifier and keeps algorithm code
outside `benchmarks/`.

The checked-in Kuhn adapter compares the sequence-form LP oracle and EGT using
the same finite game, precision, thread count, quality measure, verifier, and
`0.05` exploitability target:

```sh
PE_BENCH_CPU_MODEL="<exact host CPU model>" \
  benchmarks/protocol/v1/examples/kuhn-pair/run.sh
```

It builds the pinned OpenSpiel/SciPy image once, retains raw run artifacts under
`/tmp/poker-eval-kuhn-benchmark` by default, and emits a comparison only when
both independent policy replays pass and both algorithms reach the target.
Set `PE_BENCH_OUTPUT_DIR` to retain results elsewhere. The pair is a small-game
reference comparison; the LP implementation is also used by the EGT report to
provide a reference value, so total end-to-end time must be interpreted as
reported and not as pure iteration throughput. On macOS with Docker Desktop,
the report identifies the linux/amd64 container and host CPU model; it does not
claim that emulated container time is bare-metal solver throughput.

## Tracks

- **A — equal game:** same finite game, legal action set, ranges, payoff units,
  precision, and no lossy abstraction. An exact oracle is required for the
  fixture. A report declares whether its quality metric is lower-is-better or
  higher-is-better. The comparator only reports resource comparisons when
  game hashes, run conditions, quality metric, direction, target, and
  measurement method match, and both runs reached that target.
- **B — equal original-game quality:** a solver may choose an abstraction, but
  its strategy must include a hashed lift artifact and be evaluated on the same
  original game. The v1 comparator validates records but will not rank this
  track until a validated cross-solver lift and measurement policy is
  implemented.
- **C — qualified estimate:** larger games may report estimates and their
  method/uncertainty. These records are explicitly not ranked against A or B.

Run reports use `pe-benchmark-run/v1`. A report must carry a solver name,
version and commit; conditions (hardware, threads, precision, seed, cold/warm
state); the measured quality value, method and target; wall time, peak memory
and disk footprint; stop cause; verification state; and the hash of the
strategy artifact. Quality reports must state whether larger or smaller values
are better. Missing required metrics are validation failures rather than zeroes.
Keep raw strategy, verifier output, and original report artifacts alongside
the JSON record; their hashes belong in the submission record.

For abstraction runs, solver output may include an `abstraction_model` object.
The runner carries its policy ID, schema version, deterministic 64-bit model
fingerprint, seed, training-hand and bucket counts, bucket histogram, resident
and serialized bytes, preprocessing nanoseconds, and assignment-cache metrics
into the report. A manifest can pin `abstraction.policy_id` and
`abstraction.model_fingerprint_fnv1a64`; report validation then rejects a
different model. The FNV fingerprint is an identity/checksum field, not a
cryptographic artifact hash. Preprocess, solve, load, and BR durations are
omitted unless supplied by the solver (preprocessing can also be derived from
available model timing metadata). The runner accepts the C model-info field
names, formats its uint64 fingerprint as 16 lowercase hex digits, and can join
the separate `abstraction_bucket_distribution` array into the report object.

Each run directory is immutable: `run.py` refuses to overwrite an existing
report, strategy, verifier output, or command log. Use a fresh directory and a
unique `run_id` for every repetition so raw artifacts remain available for
later audit. Solver metadata may include `algorithm` and a JSON `parameters`
object. Historical comparison requires both fields, the full commit SHA,
`conditions.hardware.os`, and `conditions.environment_sha256`; the latter must
cover build flags and runtime details that are not already explicit in the
conditions. Legacy reports without this identity remain readable but are not
silently treated as comparable.

## Legacy data and limits

`benchmarks/solver/cases.json`, its runner output, and `benchmarks/baseline/`
remain the issue #231/#284 product-specific legacy corpus. Their existing
reports retain provenance and are not silently converted into v1 submissions:
they do not uniformly contain weighted concrete ranges, a canonical action
tree, hardware identity, or strategy-artifact hashes. The v1 protocol does not
claim to migrate that missing evidence. Add a manifest and independently
verified report before admitting a legacy measurement to a ranked comparison.

The comparator is intentionally a narrow gate, not a leaderboard or global
Nash certificate. It compares two Track A resource records after declared
quality targets match. Supply each report's game manifest so the validator can
bind the report's game hash, track, and precision before comparison:

```sh
python3 benchmarks/protocol/v1/validate.py compare left.json right.json \
  --left-manifest game-left.json --right-manifest game-right.json
```

It does not merge repeated-run distributions. Run repeats and retain every
record to derive medians, spread, or confidence intervals without discarding
raw evidence. The derived history artifact validates against
`history-comparison.schema.json`.

The derived history report groups only identical game manifests, solver
algorithm/parameters, abstraction identity, hardware/OS/build environment,
threads, precision, cache temperature, and quality definition/target. It pairs
stochastic runs by matching seeds. Deterministic runs can instead set a stable
`conditions.replicate_id` in each command spec; this identifies the repeated
measurement without pretending the solver consumed a random seed. The same
replicate IDs must be used for each compared commit, and duplicates are marked
ambiguous. A different target, abstraction, configuration, or environment
creates a separate group and cannot contribute to a speedup claim. At least
two matched pairs are required to estimate a bootstrap interval. Quality,
time, and peak-memory deltas are reported separately; wall-time comparisons
are censored whenever either run misses the declared quality target or its
report does not record `stop_cause` as `target_reached` or `quality_target`.
The v2 comparison retains the pairing field plus source report and manifest
hashes for every matched pair.

```sh
python3 benchmarks/protocol/v1/history.py \
  --baseline-commit <full-commit-sha> \
  --entry runs/base-repeat-1/benchmark.json runs/base-repeat-1/game.json \
  --entry runs/base-repeat-2/benchmark.json runs/base-repeat-2/game.json \
  --entry runs/candidate-repeat-1/benchmark.json runs/candidate-repeat-1/game.json \
  --entry runs/candidate-repeat-2/benchmark.json runs/candidate-repeat-2/game.json \
  --output build/history-comparison.json
```

For deterministic methods, include the same `conditions.replicate_id` (for
example `repeat-1`) in the baseline and candidate command specs. For stochastic
methods, omit `replicate_id`; the run seed remains the pairing key.
When a replicate ID is present, the compared runs must also retain the same
seed. A mismatched seed is listed in `seed_mismatch_pairs` and excluded from
paired statistics, even if the replicate IDs match.

This command derives a comparison from immutable #348 records; it does not
create or mutate a second results database. Ineligible or incompatible records
are listed with their reasons, while the referenced reports, manifests,
strategies, and verifier artifacts stay untouched.
