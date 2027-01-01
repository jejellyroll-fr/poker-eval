# Dedicated runner and benchmark study

## Decision

Keep public pull requests on hosted runners. First measure the free workflow changes using the [CI baseline](performance-baseline.md) and [optimisation results](optimization-results.md). A private trusted-ref mirror and a dedicated scheduled benchmark machine are candidates for an owner-approved pilot. Larger hosted runners are an optional paid comparison. No runner, credential, billing setting or branch protection is provisioned by this study.

## Threat model

An external contributor can modify workflow files, build scripts and dependencies in a fork PR. If an owned runner is registered to this public repository, the attacker can request its labels in their own workflow. Conditions in the repository's existing workflows cannot prevent that request. A compromised runner could expose its network, credentials, caches or subsequent jobs. GitHub [recommends against self-hosted runners for public repositories](https://docs.github.com/en/actions/how-tos/manage-runners/self-hosted-runners/add-runners) and describes the [security boundary](https://docs.github.com/en/actions/reference/security/secure-use).

Never register an owned runner with the public repository. For a mirror, use a separate private repository and restrict runner access to it. Only a trusted service may copy verified protected `master` commits and approved tags. Verify the source repository, ref and SHA against the upstream API before mirroring. Restrict mirror writes and protect refs. Do not copy PR refs, accept arbitrary dispatch parameters or execute PR artifacts. Disable merge-request pipelines on the owned pool. Review access controls and source verification before enabling it. GitLab's [runner configuration](https://docs.gitlab.com/ci/runners/configure_runners/) also allows protected runners, with separate controls for merge-request pipelines.

Use single-job ephemeral VMs, pinned images, isolated networking and short-lived scoped credentials. Block access to internal services and cloud metadata. Do not share caches with public PR builds. Destroy the VM after each job and forward logs to a restricted destination. Treat dependencies and mirrored commits as executable code. An administrator must review image updates, access, retention and incident procedures.

## Options

| Option | Benefit | Cost and risk | Recommendation |
| --- | --- | --- | --- |
| Hosted as configured | No owned infrastructure and existing checks remain available | Shared queues and variable hardware | Default now |
| Private trusted-ref mirror | Separates owned capacity from public PR execution | Mirror authentication, isolation and maintenance | Pilot only after boundary review |
| Larger hosted runners | Managed capacity and hardware choices | Paid usage with queue improvement still to be measured | Compare a limited trial if queue remains material |
| Dedicated benchmark machine | Stable hardware for repeated trusted measurements | Hardware, scheduling, updates and monitoring | Scheduled informative results only |

The public hosted checks must pass independently with the pilot switched off. Publish only bounded, validated measurements and provenance to an informative status or artifact. Never make the mirror or benchmark a required check. The public repository must have no credentials capable of submitting work to the owned pool.

## Pilot acceptance

Use the same pinned commit, compiler, flags, input and power policy across repeated runs. Record hardware, OS, compiler, warm-up, sample count, median and dispersion. Separate queue time from execution. Repeat on different days before tightening a threshold, and investigate thermal and background-load effects. Compare cost and operator time against hosted measurements. Stop the pilot if trust isolation cannot be verified or hosted validation depends on it.

The local measurement in [the accompanying snapshot](benchmark-dispersion-20261231.json) illustrates repeatability on one machine only. It cannot certify a hosted or dedicated runner's performance.

## Local repeatability sample

The sample used an Apple M5 arm64, Apple Clang 21 and a Release build of `ff9dd16ae2872e100f9b07b0c99d115a1e1266a7`. Two warm-up runs preceded ten measured runs. Background load and power policy were not controlled. The quick mode excludes terminal evaluation.

| Kernel | Median ns/element | MAD ns/element | Coefficient of variation |
| --- | ---: | ---: | ---: |
| Strategy, 2 actions | 1.484 | 0.067 | 9.68% |
| Strategy, 5 actions | 1.108 | 0.077 | 11.52% |
| Apply update, 5 actions | 2.630 | 0.091 | 6.52% |

Reproduce from a clean checkout with CMake and a C compiler available.

```sh
cmake -S . -B /tmp/poker-bench -DCMAKE_BUILD_TYPE=Release -DBUILD_EXAMPLES=ON -DBUILD_TESTS=OFF -DBUILD_BINDINGS=OFF -DBUILD_GPU=OFF
cmake --build /tmp/poker-bench --target bench_pe_compute --parallel 4
python3 scripts/ci/benchmark_dispersion.py --binary /tmp/poker-bench/bin/bench_pe_compute --revision "$(git rev-parse HEAD)" --machine-label "describe hardware and compiler" --runs 10 --warmup 2 --output /tmp/dispersion.json
python3 -m unittest scripts.ci.tests.test_benchmark_dispersion
```
