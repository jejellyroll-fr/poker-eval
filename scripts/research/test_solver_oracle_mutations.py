#!/usr/bin/env python3
"""Prove targeted solver oracles reject representative production mutants.

Run this opt-in campaign from a committed checkout. It creates a detached
temporary worktree, applies one source mutation at a time, and requires the
focused CTest to fail for the expected oracle assertion. The caller's worktree
is never modified.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Mutant:
    name: str
    source: str
    original: str
    replacement: str
    occurrences: int
    target: str
    killed_by: str


MUTANTS = (
    Mutant(
        name="double counterfactual regret increment",
        source="src/solver/adapters/compute_cpu_ref.c",
        original="regret += update->delta;",
        replacement="regret += 2.0 * update->delta;",
        occurrences=1,
        target="test_pe_solver_api",
        killed_by="regret",
    ),
    Mutant(
        name="replace weighted chance outcomes with a uniform draw",
        source="src/solver/domain/traversal_full_vector.c",
        original="outcome_weights[outcome] / total_weight",
        replacement="1.0 / (double)outcomes",
        occurrences=2,
        target="test_pe_solver_api",
        killed_by="chance-weighted regrets",
    ),
    Mutant(
        name="negate best-response terminal utility",
        source="src/solver/domain/best_response_ii.c",
        original="terminal[ctx->br_player].v[combo] *",
        replacement="-terminal[ctx->br_player].v[combo] *",
        occurrences=2,
        target="test_best_response_ii",
        killed_by="best response",
    ),
    Mutant(
        name="reverse action-to-child mapping in best-response evaluation",
        source="src/solver/domain/best_response_ii.c",
        original="game->apply_action(state, action, game->user);",
        replacement="game->apply_action(state, (uint16_t)(action_count - 1u - action), game->user);",
        occurrences=1,
        target="test_best_response_ii",
        killed_by="best response",
    ),
)


def run(command: list[str], cwd: Path, *, capture: bool = False) -> str:
    print("$ " + " ".join(command), flush=True)
    completed = subprocess.run(
        command,
        cwd=cwd,
        check=False,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
        text=True,
    )
    output = completed.stdout or "" if capture else ""
    if capture and output:
        print(output, end="", flush=True)
    if completed.returncode != 0 and not capture:
        raise RuntimeError(f"command failed with exit code {completed.returncode}")
    return f"{completed.returncode}\n{output}" if capture else ""


def invoke(command: list[str], cwd: Path) -> tuple[int, str]:
    print("$ " + " ".join(command), flush=True)
    completed = subprocess.run(
        command,
        cwd=cwd,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    output = completed.stdout or ""
    print(output, end="", flush=True)
    return completed.returncode, output


def build(build_dir: Path, target: str, jobs: int, cwd: Path) -> None:
    run(
        ["cmake", "--build", str(build_dir), "--target", target, "-j", str(jobs)],
        cwd,
    )


def run_ctest(build_dir: Path, target: str, cwd: Path) -> tuple[int, str]:
    return invoke(
        [
            "ctest",
            "--test-dir",
            str(build_dir),
            "-R",
            f"^{target}$",
            "--output-on-failure",
        ],
        cwd,
    )


def apply_mutant(checkout: Path, build_dir: Path, mutant: Mutant,
                 jobs: int) -> None:
    source = checkout / mutant.source
    original_bytes = source.read_bytes()
    original_text = original_bytes.decode("utf-8")
    found = original_text.count(mutant.original)
    if found != mutant.occurrences:
        raise RuntimeError(
            f"{mutant.name}: expected {mutant.occurrences} mutation sites in "
            f"{mutant.source}, found {found}; review the source before updating "
            "this campaign"
        )

    source.write_text(
        original_text.replace(mutant.original, mutant.replacement),
        encoding="utf-8",
    )
    try:
        build(build_dir, mutant.target, jobs, checkout)
        status, output = run_ctest(build_dir, mutant.target, checkout)
        if status == 0:
            raise RuntimeError(f"mutant survived: {mutant.name}")
        if "FAILED" not in output or mutant.killed_by not in output:
            raise RuntimeError(
                f"{mutant.name} failed for an unexpected reason; the intended "
                f"oracle assertion {mutant.killed_by!r} was not observed"
            )
        print(f"Killed by oracle: {mutant.name}", flush=True)
    finally:
        source.write_bytes(original_bytes)
        # Ensure the restored source is newer than the object compiled from
        # the mutant. Some filesystems/build tools otherwise reuse that object
        # and make the post-restore baseline check execute mutant code again.
        restored_mtime = time.time_ns() + 2_000_000_000
        os.utime(source, ns=(restored_mtime, restored_mtime))

    build(build_dir, mutant.target, jobs, checkout)
    status, output = run_ctest(build_dir, mutant.target, checkout)
    if status != 0:
        raise RuntimeError(
            f"baseline test {mutant.target} still fails after restoring "
            f"{mutant.name}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=2,
                        help="parallel build jobs (default: 2)")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")

    root_result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=Path(__file__).resolve().parents[2],
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    )
    root = Path(root_result.stdout.strip()).resolve()

    with tempfile.TemporaryDirectory(prefix="poker-eval-oracle-mutants-") as temp:
        temp_root = Path(temp)
        checkout = temp_root / "checkout"
        build_dir = temp_root / "build"
        run(["git", "worktree", "add", "--detach", str(checkout), "HEAD"], root)
        try:
            run(
                [
                    "cmake",
                    "-S",
                    str(checkout),
                    "-B",
                    str(build_dir),
                    "-DBUILD_TESTS=ON",
                    "-DBUILD_EXAMPLES=OFF",
                    "-DBUILD_BINDINGS=OFF",
                ],
                checkout,
            )
            for target in ("test_pe_solver_api", "test_best_response_ii"):
                build(build_dir, target, args.jobs, checkout)
                status, _ = run_ctest(build_dir, target, checkout)
                if status != 0:
                    raise RuntimeError(f"baseline test {target} failed")

            for mutant in MUTANTS:
                print(f"\nMutation: {mutant.name}", flush=True)
                apply_mutant(checkout, build_dir, mutant, args.jobs)
        finally:
            run(["git", "worktree", "remove", "--force", str(checkout)], root)
            run(["git", "worktree", "prune"], root)

    print(f"All {len(MUTANTS)} solver oracle mutants were detected.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"solver oracle mutation campaign failed: {error}", file=sys.stderr)
        raise SystemExit(1)
