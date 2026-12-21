# Strategy analysis fixtures

`plo4_profile_native_v1.jsonl` is one row emitted by the native PLO4 profile
analysis bridge in
`tests/test_plo4_certification.c::test_profile_strategy_row_export`. The test
checks its policy probabilities and conditional action values against the
independent pairwise oracle before the optional fixture writer serializes the
first row.

`kuhn_equilibrium_v1.jsonl` is a public synthetic, independently derived exact
behavioral equilibrium of the two-player zero-sum Kuhn poker game. It exercises
the versioned neutral interchange and exact OpenSpiel best-response path; see
`research/strategy_interop/README.md` for the reproducible certificate command.
It does not represent a commercial solver export or a PLO profile.

The profile and its context hashes are deterministic test inputs. This is a
native API contract fixture, not evidence from a production solve. Its context
artifact references and reach weights are not verified; its conditional action
values are in chips and remain diagnostic. A consumer must not use it for
economic grading or reach-weighted range claims. The `source_sha256` value is
the frozen policy identity from the decision context. The producer test source
digest is documented here separately from that policy identity: `af0d0ef871319f21c86a5a4f9035fe0969ae1d88fca5a85d9c9af3d56b5d5d8f`.

After building `test_plo4_certification`, regenerate the fixture from the
repository root with:

```sh
PE_PLO4_FIXTURE_OUTPUT_PATH=research/strategy_interop/fixtures/plo4_profile_native_v1.jsonl \
  ./build/ci/tests/test_plo4_certification
```
