# Installed wheel evidence for 15b4ea9d

This post-release check supplements #796. The proposed 1.3.7 release has
already been published. The tested source declares version 1.3.8. No tag,
release or consumer dependency was changed.

The [installed evidence](installed-candidate-1.3.8-15b4ea9d-macos-arm64.json)
pins source `15b4ea9db48cc0a393300396cf701b0c2add363b`, the repaired wheel,
loaded wrapper and extension, and the copied test files. On macOS ARM64 with
CPython 3.13, 59 cases and 1,736 subtests ran without failures or errors.
One optional external oracle was skipped. The [independent probe](installed-candidate-1.3.8-15b4ea9d-probe.json)
also passed the weighted NLHE/PLO4 exact and sampled checks and all 12 Omaha
route controls.

Build from the pinned revision in a clean checkout. Use a fresh build
environment with scikit-build-core and delocate, and install the repaired
wheel into a separate environment. Copy the test modules and fixture outside
the checkout before running the evidence harness with that environment's
Python and `-I`. The harness checks the loaded module bytes against the wheel.

```sh
python3.13 -m venv /tmp/pe-build-env
/tmp/pe-build-env/bin/python -m pip install 'scikit-build-core>=0.11' delocate
/tmp/pe-build-env/bin/python -m pip wheel --no-build-isolation --no-deps . --wheel-dir /tmp/pe-wheels
/tmp/pe-build-env/bin/delocate-wheel -w /tmp/pe-repaired /tmp/pe-wheels/*.whl
python3.13 -m venv /tmp/pe-installed
/tmp/pe-installed/bin/python -m pip install --no-index /tmp/pe-repaired/*.whl
tests_dir=$(mktemp -d)
mkdir "$tests_dir/fixtures"
for name in test_multiway_equity test_range_equity test_python_low27_routing \
  test_explicit_ranking_oracles test_python_draw_oracles test_python_shortdeck_profiles \
  test_python_multiway_oracle test_python_range_interval multiway_share_oracle \
  multiway_extended_fixture plo4_blocked_oracle; do
  cp "tests/$name.py" "$tests_dir/"
done
cp tests/fixtures/wave1-ranking-v1.json "$tests_dir/fixtures/"
/tmp/pe-installed/bin/python -I ci/installed_candidate_evidence.py \
  --wheel /tmp/pe-repaired/*.whl --tests "$tests_dir" \
  --revision "$(git rev-parse HEAD)" --output /tmp/pe-installed-evidence.json
/tmp/pe-installed/bin/python -I ci/stabilization_candidate_probe.py > /tmp/pe-probe.json
```

The wheel is tagged `macosx_27_0_arm64`; this check does not establish support
for earlier macOS versions or other architectures. The harness records the
supplied revision and hashes, but does not independently prove the wheel's
build provenance. Hosted gates, native archive checks and a trial of this
exact wheel with FPDB remain separate requirements.
