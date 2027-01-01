# Sanitizer quarantine local validation

At source revision `a6e54f4de9f6ffad455002d098e261120ff42d8a`, the
`sanitizer-skip` selection contained 20 tests. All 20 passed with ASan and
UBSan on arm64 macOS 27.0.1 using Apple clang 21.0.0. The complete serial run
finished in 3210.73 seconds. Its JUnit report contained 20 tests, zero failures
and zero skips. The selection verifier reported 20 executed tests. The PLO5
preflop solve took 2138.28 seconds.

Leak detection was disabled because this Apple ASan runtime reports that
`detect_leaks=1` is unsupported. Linux weekly CI must still verify leak
detection and the complete selection in its hosted environment. These local
results do not certify the hosted run.

## Reproduce

From a clean checkout with Clang and Ninja installed

```sh
CC=clang CXX=clang++ cmake -S . -B /tmp/poker-san -G Ninja \
  -DCMAKE_BUILD_TYPE=Debug -DENABLE_SANITIZERS=ON \
  -DPE_WEEKLY_SANITIZER_TIMEOUT=3600 -DBUILD_TESTS=ON \
  -DBUILD_BINDINGS=OFF -DBUILD_GPU=OFF -DBUILD_EXAMPLES=OFF \
  -DENABLE_OPENMP=OFF -DENABLE_NATIVE_ARCH=OFF
cmake --build /tmp/poker-san
ctest --test-dir /tmp/poker-san --show-only=json-v1 -L sanitizer-skip > /tmp/selected.json
UBSAN_OPTIONS=halt_on_error=1:print_stacktrace=1 \
ASAN_OPTIONS=halt_on_error=1:detect_leaks=0 \
  ctest --test-dir /tmp/poker-san --output-on-failure --no-tests=error \
  --timeout 3600 -L sanitizer-skip --output-junit /tmp/sanitizer-quarantine.xml
python3 ci/check_sanitizer_quarantine.py /tmp/selected.json /tmp/sanitizer-quarantine.xml
```

The verifier requires `defusedxml`. On Linux, use the workflow's
`ASAN_OPTIONS=halt_on_error=1:detect_leaks=1` to exercise leak detection.
The PLO5 solve has a per-test timeout of twice the weekly setting.
