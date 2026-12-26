# Wave 1 verification

The shared inputs and tolerances are recorded in \`common-contract-v1.json\`.
The analytical control exercises the RAM full-vector traversal through
\`tests/test_multistreet_lock_vector.c\`. Run the registered CTest target
\`test_multistreet_lock_vector\` in a test-enabled build. The test explicitly
resets stored regrets and averages after changing a lock. Raw storage flags
do not promise automatic invalidation.

The lock validation and ancestor/sibling checks are in
\`tests/test_pe_traversal_vector.c\`. The independent PLO4 enumeration and
restricted strategic game are described in [README.md](README.md).
The separate reach controls are described in
[reach-reference.md](reach-reference.md). Run their Python tests from the
repository root with \`python3 -m unittest discover -s research/node_lock_wave1 -p
test_reach_reference.py\`. The PLO4 tests live in \`tests\` and are described
in the PLO4 README.

## Provenance

The traversal changes, tests, reference models, generated synthetic fixtures
and documentation were produced with Codex assistance for issue #789.
The source is the public issue specification and the existing repository
interfaces. The numerical references use original synthetic inputs. Existing
repository licensing and notices apply to modifications. The optional
strategic linear program calls SciPy/HiGHS as an installed dependency.
No external solver data or private histories are included.
