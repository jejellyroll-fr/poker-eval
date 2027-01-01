# 1.3.8 candidate

## Current master rehearsal at a6e54f4d

The candidate `a6e54f4de9f6ffad455002d098e261120ff42d8a` was rebuilt on
macOS ARM64 with CPython 3.13.13. The [installed evidence](release-candidate-1.3.8-a6e54f4d.json)
records 55 cases, 1,716 subtests, zero failures or errors, and one optional
oracle skip. The independent probe and pinned FPDB trial passed. The repaired
wheel SHA-256 is `9fdd2e2dd169492dbbc42714e46673b97a1c998e3965bb064fbb1131ca88acd3`.

The [native rehearsal](release-candidate-1.3.8-a6e54f4d-native.json) passed
strict portability, runtime provenance, extracted `pokenum` and the injected
copy-failure control. Its archive SHA-256 is
`bf11ae6af9c58c8bec348d9a1f9f2575138195fff285d2014d17f32a23c83001`.

The [hosted snapshot](release-candidate-1.3.8-a6e54f4d-workflows.json) collected
all pages for each of the four required workflows at this SHA. At
2027-01-01 15:55 UTC all four were queued, including the second macOS attempt.
The hosted gate remains unpassed. No tag or release was created.

These are local ARM64 results. Rehearse other platforms and require the hosted
gate on the exact candidate before any publication decision.

This is preparation evidence for #796. 1.3.8 ships the Badeucey ace-high fix
(#985) and the Badugi hand-type table fix (#1101). v1.3.7 ranks the Badeucey
Badugi half ace low. No tag or release has been published for 1.3.8.

## Installed and native rehearsal for bce149b3

The candidate is `bce149b3c5d653944b5c3c831141243b75036ab2`, the merge of the
1.3.8 version bump (#1123). Compared with the 0e9d140d evidence in
[the 1.3.7 document](release-candidate-1.3.7.md), the only library source
change is a comment in `include/poker_eval/games/badugi_eval.h`. The loaded
extension has the same SHA-256 in both runs.

The [installed evidence](release-candidate-1.3.8-bce149b3.json) binds the
repaired wheel and FPDB trial to this revision. The wheel was built with
`uv build --wheel --python python3.13` from `git archive` output and repaired
with delocate 0.13.0, which bundles `libomp.dylib`. It installs as 1.3.8.

| Item | Value |
|---|---|
| Host | macOS 27.0.1 ARM64, CPython 3.13.13, ABI `cpython-313-darwin` |
| Repaired wheel SHA-256 | `235cb22b7e8bfb5e3486cf35b3a2ca035677095ad7d695887e3eb9d250aa84b7` |
| Loaded extension SHA-256 | `743ce5f7d7e27ec57cfeeb50b74a3dd626c45d10b8ed527700b12a6f9c5c5a8a` |
| Installed modules | seven, including `test_python_split_draw` |
| JUnit | 55 cases, 1,716 subtests, no failures or errors, one optional oracle skipped |
| Probe and FPDB trial | passed, FPDB equity at `f994fa512a4af6fda0c33a08413096a0b6d0c197` |

- **Baseline:** the collector compared the cases with the
  [seven-module 1.3.6 baseline](release-candidate-1.3.6-e2ac55be-seven-modules.json).
  The 34 cases that failed or crashed on 1.3.6 passed, and the other 21 kept
  their 1.3.6 verdicts: 20 passed and one was skipped.
- **Badeucey:** on the installed wheel, `As 2h 3d 4c Ks` against
  `2s 3c 4d 5h Kd` gives `badeucey_27_v1` shares 0 and 1 in both seat orders,
  and `badugi_ace` reports `"high"`.

The [native rehearsal](release-candidate-1.3.8-bce149b3-native.json) ran
`ci/rehearse_macos_release.py` with the release CMake flags, with OpenMP, zstd
and SDL2 enabled on this host.
- **Archive:** SHA-256
  `888bb5e2c2a3c214dca267726333a617acc4682163907d1c754614965d5cef7e`,
  506 files. The bundled runtime libraries are libomp, zstd and SDL2.
- **Checks:** strict portability, runtime provenance, the extracted `pokenum`
  and the notice check passed.
- **Copy-failure control:** an injected binary-copy failure returned nonzero
  without creating an archive.

The [hosted snapshot](release-candidate-1.3.8-bce149b3-workflows.json),
observed at 2027-01-01T14:17:03Z, shows the gate unpassed:
- CI Pipeline, CMake Build and Install Test (Matrix) were queued.
- The macOS arm64 run was cancelled, because a newer run on `master` took
  priority.

At that time the repository had more than 2,500 queued workflow runs.

These local artifacts cover macOS ARM64 only. They do not authorize a tag, a
release, an FPDB dependency change or support for other platforms.
- **Hosted gate:** rerun it for `bce149b3`, then check the release notice and
  provenance requirements.
- **Tag:** if `v1.3.8` is tagged, it must point to this revision, or the
  evidence must be rerun on the tagged revision.

## Hosted gate retry for bce149b3

The cancelled [macOS arm64 run](https://github.com/jejellyroll-fr/poker-eval/actions/runs/53148771891)
was retried on the same candidate SHA. The
[14:31 UTC snapshot](release-candidate-1.3.8-bce149b3-workflows-retry.json)
records attempt 2 as queued. CI Pipeline, CMake Build and Install Test
(Matrix) were also queued. The workflow gate remains unpassed. The previous
attempt and local artifact evidence remain in the earlier snapshot.
Check the native job conclusions and artifact provenance when the run finishes.
