# 1.3.8 candidate

## Local candidate at 6fab91d7

The [installed evidence](release-candidate-1.3.8-6fab91d7.json) pins
`6fab91d77d10ce24851cacc0efa8d2af98551376` on macOS ARM64, CPython
3.13.13. The wheel was built from this checkout, repaired with delocate 0.13.0
and installed in a fresh environment outside the checkout. Its SHA-256 is
`8f5e56670519dfe3998040d019ee98ce11b36bcafc861d1b5638f11cafd352e0`.
The loaded extension SHA-256 is
`743ce5f7d7e27ec57cfeeb50b74a3dd626c45d10b8ed527700b12a6f9c5c5a8a`.

The seven installed modules ran 55 cases and 1,716 subtests with zero failures
or errors and one optional oracle skip. Compared with the pinned 1.3.6
baseline, 29 failed cases and five crashes passed, 20 passed cases stayed
passed, and the skip remained. The independent probe and isolated FPDB trial
passed at FPDB revision `f994fa512a4af6fda0c33a08413096a0b6d0c197`.

The [native rehearsal](release-candidate-1.3.8-6fab91d7-native.json) used a
Release shared build with OpenMP, SDL2 and NAppGUI revision
`e6e7df24d7fb37125eadffda6d6cdf8df4aa37b9`, targeting macOS 27.2.
The archive passed strict portability, runtime provenance, extracted `pokenum`,
license notice verification and the injected copy-failure control. Its
SHA-256 is `8124bf94c4b7a910e1db5a0639068c23749bf1a8de01be9b48b4c67537ae9917`.
This does not establish support for older macOS releases.

The [hosted snapshot](release-candidate-1.3.8-6fab91d7-workflows.json) queried
all pages for this exact SHA after a single manual dispatch of each required
workflow on `codex/796-candidate-6fab91d7`. All four runs were queued at the
recorded observation time. The hosted gate remains unpassed. This evidence
does not authorize a tag, release or FPDB dependency change.

The [job-level snapshot](release-candidate-1.3.8-6fab91d7-job-gates.json)
also includes the previously missing sanitizer workflow, dispatched on the
same SHA as [run 53245769800](https://github.com/jejellyroll-fr/poker-eval/actions/runs/53245769800).
All five workflows were still unpassed at collection. The verifier requires
the seven required checks, installation jobs and native macOS build, test and
wheel jobs to finish successfully on assigned runners, with named test steps
executed. Workflow success alone cannot certify these jobs. Artifact and
consumer evidence remain separate requirements.

Replay the snapshot without network access or collect a fresh one with
authenticated `gh`. Exit 2 means the gate has not passed.

```sh
python3 ci/release_job_evidence.py --replay docs/release-candidate-1.3.8-6fab91d7-job-gates.json
python3 ci/release_job_evidence.py --repo jejellyroll-fr/poker-eval \
  --revision 6fab91d77d10ce24851cacc0efa8d2af98551376 --output /tmp/6fab91d7-job-gates-new.json
```

## Candidate ac1f69df

The candidate `ac1f69df548c19b8ea80b645d97ca2f7e9046dee` includes the
manual workflow triggers from #1149. On macOS ARM64 with CPython 3.13,
the [installed evidence](release-candidate-1.3.8-ac1f69df.json) records
55 cases, 1,716 subtests, no failures or errors, and one optional skip.
The independent probe and pinned FPDB trial passed. The repaired wheel SHA-256
is `5bc9a34c7dfb2dfce53fa02cb6dfc02fb40042a45416dc6eb63368ddf24409ff`.

The [native rehearsal](release-candidate-1.3.8-ac1f69df-native.json) passed
strict portability, runtime provenance, extracted `pokenum` and the copy-failure
control. Its archive SHA-256 is
`226adcfc2086a2eddd0d4b38768a54bf23058676be7c367315a594d2f060ebe5`.

The [hosted snapshot](release-candidate-1.3.8-ac1f69df-workflows.json) at
2027-01-01 16:19 UTC shows all four required workflows queued. The macOS arm64
run was cancelled and retried on the same SHA, with attempt 2 queued. No
hosted gate has passed yet. No tag or release was created.

## Current master rehearsal at a9b8efc6

The candidate `a9b8efc6e9ab8e6f4a45c482ad9bc7d6b6aaca29` was rebuilt on
macOS ARM64 with CPython 3.13.13. The [installed evidence](release-candidate-1.3.8-a9b8efc6.json)
records 55 cases, 1,716 subtests, zero failures or errors, and one optional
oracle skip. The independent probe and pinned FPDB trial passed. The repaired
wheel SHA-256 is `07611b15be7e0736d3d89255e458fd4a4955b0e71436dc6be749372cb0045a84`.

The [native rehearsal](release-candidate-1.3.8-a9b8efc6-native.json) passed
strict portability, runtime provenance, extracted `pokenum` and the injected
copy-failure control. Its archive SHA-256 is
`2647c26e608fec64f8dcc1fe544b08505184f342aab613d55b3ab564fca64475`.

The [hosted snapshot](release-candidate-1.3.8-a9b8efc6-workflows.json) queried
all pages of each required workflow for this SHA. At 2027-01-01 15:57 UTC
none of the four had a run for this documentation-only merge. The hosted gate
remains unpassed. No tag or release was created.

These are local ARM64 results. Require the hosted gate on the exact candidate
before any publication decision.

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

## Installed and native rehearsal for ff47647f

The [installed evidence](release-candidate-1.3.8-ff47647f.json) pins
`ff47647fdffda482e301d91a86c670cac3022d90`. A fresh environment outside
the checkout loaded the locally built 1.3.8 wheel on macOS ARM64 with
CPython 3.11. The wheel SHA-256 is
`9f3df74960f6a302cfe5b89b48b3c11529cda7313fdd49289a838f43a56d8096`.
The extension SHA-256 is
`df0395f9d6fe6f3afe0ecc00a00fb534557ab59619e178f2aa52bf26ecfec3af`.
The seven modules produced 55 cases, 1,716 subtests and one optional
external-oracle skip. The independent probe and isolated FPDB trial passed
against FPDB revision `f994fa512a4af6fda0c33a08413096a0b6d0c197`.
The comparison uses the committed 1.3.6 seven-module baseline.

The [native rehearsal](release-candidate-1.3.8-ff47647f-native.json)
passed dependency and runtime provenance checks, ran extracted `pokenum`
and detected the injected copy failure. Its archive SHA-256 is
`cc73e57a97f2ec79058eb27242c40306eb953d50279213406ea042b7e60e458c`.
The local release-style build used shared libraries, examples and the C API,
with NAppGUI source at `e6e7df24d7fb37125eadffda6d6cdf8df4aa37b9`.
An initial build failed because `nrc` required macOS 27.2 while
`pokenum` targeted 27.0. The successful retry explicitly targeted 27.2.
This does not establish compatibility with older macOS versions.
Project notices were checked separately with the scoped notice verifier.

The [hosted snapshot](release-candidate-1.3.8-ff47647f-workflows.json)
at 2027-01-01 21:51 UTC shows all four required workflows queued.
The hosted gate remains unpassed. These local artifacts do not authorize
publication, tagging or an FPDB dependency change.

## Job-level refresh for ff47647f · 2027-01-02

The [exact-SHA job snapshot](release-candidate-1.3.8-ff47647f-job-gates-20270102.json)
was collected at 07:18 UTC. All five workflows are unpassed. CI Pipeline,
CMake Build, Install Test and macOS arm64 completed with cancellation.
The [sanitizer run](https://github.com/jejellyroll-fr/poker-eval/actions/runs/53171977737)
completed with failure. Its full-suite step reported a LeakSanitizer leak in
`test_cuda_cfr_bench_smoke` and timeouts in
`test_plo4_weighted_raised_compare` and `test_plo4_river_raise_native`.
The [benchmark fix](https://github.com/jejellyroll-fr/poker-eval/commit/42df5d2bd5b92ae15637c5c1b860e543f694a203)
releases the update batch on every exit and is present in PR #1202. It is absent
from the pinned candidate. The two PLO4 timeouts still need investigation.
Select a new integrated candidate and rerun the gates and installed/native
checks before making any release decision. Replaying the snapshot with
`python3 ci/release_job_evidence.py --replay docs/release-candidate-1.3.8-ff47647f-job-gates-20270102.json`
returns exit code 2 while the gate is unpassed.

## CUDA benchmark cleanup included in the preparation branch

The cleanup from [PR #1202](https://github.com/jejellyroll-fr/poker-eval/pull/1202)
is now included in this branch. A local Debug build with AddressSanitizer and
UndefinedBehaviorSanitizer ran `pe-cuda-cfr-bench --quick` successfully on
macOS ARM64. CUDA was unavailable, so this checks the CPU fallback only.
The pinned 6fab91d7 evidence does not cover this change. The two PLO4 sanitizer
timeouts and the hosted gates still require verification on an integrated
candidate before any release decision.

## Installed wheel for integrated revision 468f0e61

The [collected evidence](release-candidate-1.3.8-468f0e61.json) pins
`468f0e61cbc799c3dcd3804d10432962f026a30b`. A locally built wheel was
installed in a fresh environment outside the checkout on macOS ARM64,
CPython 3.13.13 (`cpython-313-darwin`). The wheel SHA-256 is
`e39d4c8e70fddef9a04289a22971a165b0e62db501a5980d5fa09a66caba990a`.
The loaded extension SHA-256 is
`e1481f5b13806a663ac88d10ec5a756d3936b499f7a4c5208195b81b28b40be6`.

The seven installed modules ran 55 cases and 1,716 subtests with no failures
or errors and one optional external-oracle skip. The independent probe and
isolated FPDB equity trial passed on the same wheel. The trial used the pinned
FPDB revision in the report and a logging shim. The
[SPDX inventory](governance/installed-wheel-1.3.8-468f0e61.spdx.json) and
[verification](governance/installed-wheel-1.3.8-468f0e61-verification.json)
confirm wheel RECORD and project notices. License rights remain unreviewed.

Build the wheel from the pinned revision with `uv build --wheel --python
python3.13`, install it into a fresh environment, and run
`ci/run_installed_candidate_tests.py`, `ci/stabilization_candidate_probe.py`
and `ci/fpdb_candidate_trial.py` against that installation. The collected
report records the loaded paths and artifact hashes for this local run.
The [hosted CI run](https://github.com/jejellyroll-fr/poker-eval/actions/runs/53287209236)
was cancelled. The installed-wheel evidence does not establish hosted gate
success, a native archive for this revision, or authorization to publish.
