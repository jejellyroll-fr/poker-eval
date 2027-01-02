# FPDB Cython exact-equity adapter

This optional module exposes the native evaluator to Cython-based FPDB
integrations. It accepts explicit pockets and a complete five-card board.
It returns pot shares in seat order. Supported game names are `holdem`,
`holdem8`, `omaha`, `omaha5`, `omaha6`, `omaha8`, `omaha5_8` and
`omaha6_8`. Cards use strings such as `As` and `Td`. Duplicate cards,
incorrect pocket sizes and unsupported games are rejected.

Build with a Python environment containing Cython 3 and Python development
headers.

```sh
cmake -S . -B build-cython -DBUILD_FPDB_CYTHON=ON -DPython3_EXECUTABLE="$(command -v python)"
cmake --build build-cython --target fpdb3_cython
ctest --test-dir build-cython -R '^test_fpdb3_cython$' --output-on-failure
```

The module is built in `build-cython/bindings/cython/fpdb3`. Add that
directory to `PYTHONPATH` for local use, and make the built native
libraries available to the platform loader. A CMake install installs the
module to the Python site-packages directory under the selected prefix.

```python
from fpdb3_cython import exact_equity

shares = exact_equity("holdem", [["As", "Ad"], ["Ks", "Kh"]],
                      ["2c", "4d", "7h", "9s", "Jc"])
```

The existing Python binding remains the supported route for sampled,
weighted-range and partial-board FPDB requests. This adapter does not replace
FPDB's equity result objects or provide win/tie/loss counters. It is disabled
in ordinary builds.
