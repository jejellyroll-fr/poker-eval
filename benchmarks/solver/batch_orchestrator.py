#!/usr/bin/env python3
"""Offline orchestrator for weighted batches of protocol v1 solver runs.

The orchestrator does not implement solver rules or benchmark evidence. It
loads existing pe-benchmark-game/v1 manifests and pe-benchmark-command/v1
specs, derives a deterministic job identity from their complete configuration,
runs each job through benchmarks/protocol/v1/run.py, and aggregates the
independently verified run reports by explicit campaign weights.

Results are immutable: every attempt gets a fresh directory and a completed job
is reused from results/<job_id>.json on later runs. A missing or failed job is
reported explicitly and prevents an aggregate quality certificate.
"""

from __future__ import annotations

import argparse
import concurrent.futures
from collections import deque
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from typing import Any

if __package__:
    from . import river_batch_job
else:
    import river_batch_job

HERE = Path(__file__).resolve().parent
PROTOCOL_DIR = HERE.parent / "protocol" / "v1"
if str(PROTOCOL_DIR) not in sys.path:
    sys.path.insert(0, str(PROTOCOL_DIR))

from validate import (  # noqa: E402
    canonical_hash,
    finite_number,
    load,
    validate_document,
    validate_manifest,
    validate_report_for_manifest,
    validate_schema,
    valid_hash,
)

CAMPAIGN_SCHEMA = "pe-solver-batch-campaign/v1"
RESULT_SCHEMA = "pe-solver-batch-result/v1"
REPORT_SCHEMA = "pe-solver-batch-report/v1"
CERTIFICATE_SCHEMA = "pe-solver-batch-quality-certificate/v1"
RUN_SCRIPT = PROTOCOL_DIR / "run.py"
ATTEMPT_DIR_RE = re.compile(r"^attempt-(\d{3,})$")
IMMUTABLE_SOLVER_COMMITS = {"", "unknown", "working-tree"}


class CampaignError(ValueError):
    """A campaign manifest or immutable result violates the batch contract."""


@dataclass(frozen=True)
class CampaignJob:
    index: int
    label: str
    weight: float
    required: bool
    job_id: str
    threads: int
    command_spec_path: Path
    spec: dict[str, Any]
    game_manifest_path: Path
    game_manifest: dict[str, Any]
    game_sha256: str
    host_reservation_bytes: int = 0
    river_preflight_sha256: str | None = None


@dataclass(frozen=True)
class Campaign:
    path: Path
    document: dict[str, Any]
    document_sha256: str
    campaign_id: str
    weighting: str
    workers: int
    max_total_threads: int
    max_attempts: int
    jobs: tuple[CampaignJob, ...]
    max_total_host_bytes: int | None = None


def _river_reservation(entry: dict[str, Any], spec: dict[str, Any], manifest: dict[str, Any],
                       manifest_path: Path, campaign_dir: Path, label: str) -> tuple[int, str]:
    """Verify the pinned report against the exact supported adapter command."""
    reference = entry.get("river_preflight")
    if not reference or not entry.get("job_id"):
        raise CampaignError(f"{label}: host admission requires river_preflight and a pinned job_id")
    path = (campaign_dir / reference["report"]).resolve()
    try:
        raw = path.read_bytes()
        report = json.loads(raw)
    except (OSError, ValueError) as error:
        raise CampaignError(f"{label}: cannot read river preflight {path}: {error}") from error
    digest = hashlib.sha256(raw).hexdigest()
    if digest != reference["sha256"]:
        raise CampaignError(f"{label}: river preflight digest mismatch")
    if not isinstance(report, dict):
        raise CampaignError(f"{label}: invalid river preflight report")
    try:
        config = spec["solver"]["parameters"]["river_job"]
        options = river_batch_job.validate(config)
        if (spec["command"] != river_batch_job.command_for(config)
                or config["report_sha256"] != digest or config["game_sha256"] != canonical_hash(manifest)
                or spec["solver"]["name"] != "pe-plo4-lane-a" or spec["solver"]["algorithm"] != "dcfr"
                or options["--precision"] != spec["conditions"]["precision"]
                or spec["conditions"]["threads"] != 1
                or int(options["--seed"]) != spec["conditions"]["seed"]
                or spec["stop_cause"] != "max_iterations"
                or manifest["rules"]["variant"] != "plo4" or manifest["state"]["street"] != "river"
                or "".join(manifest["state"]["board"]) != options["--board"]
                or manifest["state"]["next_to_act"] != int(options["--first-to-act"])
                or manifest["state"]["pot"] != float(options["--pot"])
                or any(p["stack"] != float(options["--stack"]) for p in manifest["players"])
                or len(manifest["players"]) != 2):
            raise ValueError("command or game does not match the river job")
        for seat in range(2):
            declared = {}
            for item in options[f"--range{seat}"].split(","):
                hand, _, weight = item.partition(":")
                if hand in declared:
                    raise ValueError("duplicate range hand")
                declared[hand] = float(weight or 1)
            actual = {row["hand"]: row["weight"] for row in manifest["ranges"][seat]}
            if len(actual) != len(manifest["ranges"][seat]) or actual != declared:
                raise ValueError("range does not match the river job")
        tree_ref = manifest["action_tree"]
        tree = load((manifest_path.parent / tree_ref["artifact"]).resolve())
        if (tree_ref["format"] != "pe-plo4-river-tree/v1"
                or not isinstance(tree, dict)
                or tree.get("schema") != "pe-plo4-river-tree/v1"
                or tree.get("tree_hash") != report.get("tree_hash")
                or not report.get("tree_hash")):
            raise ValueError("betting tree does not match the river preflight")
        if river_batch_job.preflight(config) != report:
            raise ValueError("native report differs from pinned report")
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as error:
        raise CampaignError(f"{label}: incompatible river preflight: {error}") from error
    return config["host_bytes"], digest


def _json_text(value: Any) -> str:
    return json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_relative(path: Path, root: Path) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(root.resolve()).as_posix()
    except ValueError as error:
        raise CampaignError(f"path escapes campaign output directory: {path}") from error


def _write_exclusive(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = _json_text(value)
    handle = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=f".{path.name}.", suffix=".tmp", delete=False)
    try:
        with handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(handle.name, path)  # Atomic publication without replacing an existing result.
    except FileExistsError as error:
        raise CampaignError(f"refusing to overwrite immutable result: {path}") from error
    finally:
        Path(handle.name).unlink(missing_ok=True)


def _write_atomic(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = _json_text(value)
    handle = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.",
        suffix=".tmp", delete=False,
    )
    try:
        with handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(handle.name, path)
    except BaseException:
        try:
            os.unlink(handle.name)
        except OSError:
            pass
        raise


def job_config_for_id(spec: dict[str, Any], game_sha256: str) -> dict[str, Any]:
    """Return the semantic execution configuration hashed into a job ID."""
    return {
        "schema": "pe-solver-batch-job/v1",
        "game_sha256": game_sha256,
        "solver": spec["solver"],
        "conditions": spec["conditions"],
        "command": spec["command"],
        "solver_output": spec["solver_output"],
        "strategy_artifact": spec["strategy_artifact"],
        "verifier_command": spec["verifier_command"],
        "verifier_output": spec["verifier_output"],
        "stop_cause": spec["stop_cause"],
        "timeout_seconds": spec.get("timeout_seconds", 86400),
    }


def compute_job_id(spec: dict[str, Any], game_sha256: str) -> str:
    """Derive a deterministic job ID from the complete execution config."""
    return canonical_hash(job_config_for_id(spec, game_sha256))


def load_campaign(path: Path) -> Campaign:
    path = path.resolve()
    try:
        document = load(path)
    except (OSError, json.JSONDecodeError, ValueError) as error:
        raise CampaignError(f"cannot read campaign manifest {path}: {error}") from error
    schema = json.loads((HERE / "batch-campaign.schema.json").read_text(encoding="utf-8"))
    errors = validate_schema(document, schema)
    if errors:
        raise CampaignError("invalid campaign manifest: " + "; ".join(errors))
    if not isinstance(document, dict) or document.get("schema") != CAMPAIGN_SCHEMA:
        raise CampaignError(f"schema must be {CAMPAIGN_SCHEMA}")

    weighting = document.get("weighting", "explicit")
    if weighting != "explicit":
        raise CampaignError(
            "only explicit board weights are supported; suit-isomorphism "
            "enumeration is disabled until range and dead-card symmetry is validated"
        )
    workers = int(document.get("workers", 1))
    max_attempts = int(document.get("max_attempts", 1))
    max_host = document.get("max_total_host_bytes")

    jobs: list[CampaignJob] = []
    seen_ids: dict[str, str] = {}
    seen_labels: set[str] = set()
    for index, entry in enumerate(document["jobs"]):
        label = entry["label"]
        if label in seen_labels:
            raise CampaignError(f"duplicate job label: {label!r}")
        seen_labels.add(label)
        spec_path = (path.parent / entry["command_spec"]).resolve()
        try:
            spec = load(spec_path)
        except (OSError, json.JSONDecodeError, ValueError) as error:
            raise CampaignError(f"cannot read command spec {spec_path}: {error}") from error
        spec_errors = validate_document(spec, "command-run-spec.schema.json")
        if spec_errors:
            raise CampaignError(
                f"invalid command spec {spec_path}: " + "; ".join(spec_errors)
            )
        manifest_path = (spec_path.parent / spec["game_manifest"]).resolve()
        try:
            manifest = load(manifest_path)
        except (OSError, json.JSONDecodeError, ValueError) as error:
            raise CampaignError(f"cannot read game manifest {manifest_path}: {error}") from error
        manifest_errors = validate_manifest(manifest, manifest_path)
        if manifest_errors:
            raise CampaignError(
                f"invalid game manifest {manifest_path}: " + "; ".join(manifest_errors)
            )
        if spec["conditions"]["precision"] != manifest["precision"]:
            raise CampaignError(f"{label}: command precision does not match the game manifest")
        if spec["solver"].get("commit") in IMMUTABLE_SOLVER_COMMITS:
            raise CampaignError(
                f"{label}: solver.commit must identify an immutable source revision"
            )
        game_sha256 = canonical_hash(manifest)
        job_id = compute_job_id(spec, game_sha256)
        expected_id = entry.get("job_id")
        if expected_id is not None and expected_id != job_id:
            raise CampaignError(
                f"{label}: expected job_id {expected_id} does not match derived {job_id}"
            )
        if job_id in seen_ids:
            raise CampaignError(
                f"duplicate job configuration: {label!r} and {seen_ids[job_id]!r} "
                f"share job_id {job_id}"
            )
        seen_ids[job_id] = label
        reservation, preflight_sha = 0, None
        if max_host is not None:
            reservation, preflight_sha = _river_reservation(
                entry, spec, manifest, manifest_path, path.parent, label)
            if reservation > max_host:
                raise CampaignError(f"{label}: host reservation exceeds max_total_host_bytes")
        elif "river_preflight" in entry:
            raise CampaignError(f"{label}: river_preflight requires max_total_host_bytes")
        weight = float(entry["weight"])
        if not finite_number(weight) or weight <= 0:
            raise CampaignError(f"{label}: weight must be positive and finite")
        jobs.append(CampaignJob(
            index=index,
            label=label,
            weight=weight,
            required=bool(entry.get("required", True)),
            job_id=job_id,
            threads=int(spec["conditions"]["threads"]),
            command_spec_path=spec_path,
            spec=spec,
            game_manifest_path=manifest_path,
            game_manifest=manifest,
            game_sha256=game_sha256,
            host_reservation_bytes=reservation,
            river_preflight_sha256=preflight_sha,
        ))

    max_job_threads = max(job.threads for job in jobs)
    max_total_threads = document.get("max_total_threads")
    if max_total_threads is None:
        max_total_threads = workers * max_job_threads
    max_total_threads = int(max_total_threads)
    if max_total_threads < max_job_threads:
        raise CampaignError(
            f"max_total_threads {max_total_threads} is below a job's thread budget "
            f"({max_job_threads})"
        )
    return Campaign(
        path=path,
        document=document,
        document_sha256=canonical_hash(document),
        campaign_id=document["campaign_id"],
        weighting=weighting,
        workers=workers,
        max_total_threads=max_total_threads,
        max_attempts=max_attempts,
        jobs=tuple(jobs),
        max_total_host_bytes=max_host,
    )


def _next_attempt_number(output_dir: Path, job_id: str) -> int:
    root = output_dir / "attempts" / job_id
    if not root.exists():
        return 1
    numbers = []
    for child in root.iterdir():
        if child.is_dir():
            match = ATTEMPT_DIR_RE.fullmatch(child.name)
            if match:
                numbers.append(int(match.group(1)))
    return max(numbers, default=0) + 1


def _load_existing_result(
    campaign: Campaign,
    job: CampaignJob,
    output_dir: Path,
) -> dict[str, Any] | None:
    result_path = output_dir / "results" / f"{job.job_id}.json"
    if not result_path.exists():
        return None
    try:
        record = load(result_path)
    except (OSError, json.JSONDecodeError, ValueError) as error:
        raise CampaignError(f"cannot read immutable result {result_path}: {error}") from error
    if not isinstance(record, dict) or record.get("schema") != RESULT_SCHEMA:
        raise CampaignError(f"invalid immutable result schema in {result_path}")
    if record.get("job_id") != job.job_id or record.get("campaign_id") != campaign.campaign_id:
        raise CampaignError(f"immutable result identity mismatch in {result_path}")
    if record.get("game_sha256") != job.game_sha256 or record.get("job_config_sha256") != job.job_id:
        raise CampaignError(f"immutable result provenance mismatch in {result_path}")
    report_path = output_dir / str(record.get("report_path", ""))
    if not report_path.is_file():
        raise CampaignError(f"immutable result report is missing: {report_path}")
    if _sha256_file(report_path) != record.get("report_sha256"):
        raise CampaignError(f"immutable result report hash mismatch: {report_path}")
    try:
        report = load(report_path)
    except (OSError, json.JSONDecodeError, ValueError) as error:
        raise CampaignError(f"cannot read result report {report_path}: {error}") from error
    errors = validate_report_for_manifest(report, job.game_manifest, job.game_manifest_path)
    if errors:
        raise CampaignError(f"invalid stored report {report_path}: " + "; ".join(errors))
    if report.get("verification", {}).get("status") != "verified":
        raise CampaignError(f"stored report is not independently verified: {report_path}")
    if report.get("game_sha256") != job.game_sha256:
        raise CampaignError(f"stored report binds a different game: {report_path}")
    if report.get("solver") != job.spec["solver"]:
        raise CampaignError(f"stored report solver differs from command spec: {report_path}")
    if report.get("conditions") != job.spec["conditions"]:
        raise CampaignError(f"stored report conditions differ from command spec: {report_path}")
    if report.get("stop_cause") != job.spec["stop_cause"]:
        raise CampaignError(f"stored report stop_cause differs from command spec: {report_path}")
    return {"record": record, "report": report, "result_path": result_path}


def _run_attempt(
    campaign: Campaign,
    job: CampaignJob,
    output_dir: Path,
    attempt: int,
    run_script: Path,
) -> dict[str, Any]:
    attempt_dir = output_dir / "attempts" / job.job_id / f"attempt-{attempt:03d}"
    attempt_dir.mkdir(parents=True, exist_ok=False)
    run_dir = attempt_dir / "run"
    report_path = attempt_dir / "benchmark.json"
    # Execute the validated in-memory spec, never a queued mutable file.
    snapshot = dict(job.spec)
    snapshot["game_manifest"] = str(job.game_manifest_path)
    spec_path = attempt_dir / "command-spec.json"
    _write_exclusive(spec_path, snapshot)
    command = [
        sys.executable,
        str(run_script),
        str(spec_path),
        "--working-directory",
        str(job.command_spec_path.parent),
        "--run-dir",
        str(run_dir),
        "--output",
        str(report_path),
    ]
    timeout = float(job.spec.get("timeout_seconds", 86400)) * 2.0 + 30.0
    started = time.monotonic()
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            shell=False,
            timeout=timeout,
        )
        elapsed = time.monotonic() - started
        returncode = completed.returncode
        stdout = completed.stdout
        stderr = completed.stderr
    except subprocess.TimeoutExpired as error:
        elapsed = time.monotonic() - started
        returncode = -1
        stdout = error.stdout.decode("utf-8", "replace") if isinstance(error.stdout, bytes) else (error.stdout or "")
        stderr = "orchestrator timeout: " + (
            error.stderr.decode("utf-8", "replace") if isinstance(error.stderr, bytes) else (error.stderr or "")
        )
    except OSError as error:
        elapsed = time.monotonic() - started
        returncode = -1
        stdout = ""
        stderr = f"cannot launch protocol runner: {error}"

    log_path = attempt_dir / "orchestrator.log"
    log_path.write_text(
        "command: " + json.dumps(command) + "\n"
        f"exit_code: {returncode}\n"
        f"elapsed_seconds: {elapsed:.6f}\n"
        "--- stdout ---\n" + stdout + "\n--- stderr ---\n" + stderr + "\n",
        encoding="utf-8",
    )
    result: dict[str, Any] = {
        "attempt": attempt,
        "status": "failed",
        "attempt_dir": _safe_relative(attempt_dir, output_dir),
    }
    if returncode != 0:
        detail = (stderr or stdout).strip().replace("\n", " ")
        result["error"] = f"protocol runner exited with code {returncode}: {detail[:1000]}"
        return result
    if not report_path.is_file():
        result["error"] = "protocol runner did not write the benchmark report"
        return result
    try:
        report = load(report_path)
    except (OSError, json.JSONDecodeError, ValueError) as error:
        result["error"] = f"cannot read protocol runner report: {error}"
        return result
    errors = validate_report_for_manifest(report, job.game_manifest, job.game_manifest_path)
    if errors:
        result["error"] = "invalid benchmark report: " + "; ".join(errors)
        return result
    if report.get("verification", {}).get("status") != "verified":
        result["error"] = "independent verifier did not return status=verified"
        return result
    if report.get("game_sha256") != job.game_sha256:
        result["error"] = "report game_sha256 does not match the campaign game manifest"
        return result
    if (report.get("solver") != job.spec["solver"] or
            report.get("conditions") != job.spec["conditions"] or
            report.get("stop_cause") != job.spec["stop_cause"]):
        result["error"] = "report execution metadata does not match the pinned job"
        return result
    result.update({
        "status": "completed",
        "report": report,
        "report_path": _safe_relative(report_path, output_dir),
        "report_sha256": _sha256_file(report_path),
    })
    return result


def _execute_job(
    campaign: Campaign,
    job: CampaignJob,
    output_dir: Path,
    run_script: Path,
) -> dict[str, Any]:
    existing = _load_existing_result(campaign, job, output_dir)
    if existing is not None:
        attempts = existing["record"].get("attempts", [])
        return {
            "job": job,
            "status": "completed",
            "reused": True,
            "attempts": attempts,
            "record": existing["record"],
            "report": existing["report"],
            "result_path": existing["result_path"],
        }

    attempt_history: list[dict[str, Any]] = []
    start = _next_attempt_number(output_dir, job.job_id)
    for offset in range(campaign.max_attempts):
        attempt = start + offset
        outcome = _run_attempt(campaign, job, output_dir, attempt, run_script)
        history_entry = {
            "attempt": attempt,
            "status": outcome["status"],
            "attempt_dir": outcome["attempt_dir"],
        }
        if "error" in outcome:
            history_entry["error"] = outcome["error"]
        attempt_history.append(history_entry)
        if outcome["status"] != "completed":
            continue
        record = {
            "schema": RESULT_SCHEMA,
            "campaign_id": campaign.campaign_id,
            "job_id": job.job_id,
            "job_config_sha256": job.job_id,
            "game_sha256": job.game_sha256,
            "attempt": attempt,
            "attempts": attempt_history,
            "attempt_dir": outcome["attempt_dir"],
            "report_path": outcome["report_path"],
            "report_sha256": outcome["report_sha256"],
            "verified": True,
        }
        result_path = output_dir / "results" / f"{job.job_id}.json"
        _write_exclusive(result_path, record)
        return {
            "job": job,
            "status": "completed",
            "reused": False,
            "attempts": attempt_history,
            "record": record,
            "report": outcome["report"],
            "result_path": result_path,
        }
    return {
        "job": job,
        "status": "failed",
        "reused": False,
        "attempts": attempt_history,
        "error": attempt_history[-1].get("error", "job failed"),
    }


def _run_scheduled_jobs(
    campaign: Campaign,
    jobs: list[CampaignJob],
    output_dir: Path,
    run_script: Path,
) -> tuple[dict[str, dict[str, Any]], int, int]:
    pending = deque(jobs)
    results: dict[str, dict[str, Any]] = {}
    active: dict[concurrent.futures.Future[dict[str, Any]], CampaignJob] = {}
    active_threads = 0
    peak_threads = 0
    active_host = peak_host = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=campaign.workers) as pool:
        while pending or active:
            while pending and len(active) < campaign.workers:
                next_job = pending[0]
                if active_threads + next_job.threads > campaign.max_total_threads:
                    break
                if (campaign.max_total_host_bytes is not None and
                        active_host + next_job.host_reservation_bytes > campaign.max_total_host_bytes):
                    break
                pending.popleft()
                future = pool.submit(_execute_job, campaign, next_job, output_dir, run_script)
                active[future] = next_job
                active_threads += next_job.threads
                active_host += next_job.host_reservation_bytes
                peak_host = max(peak_host, active_host)
                peak_threads = max(peak_threads, active_threads)
            if not active:
                raise CampaignError("no pending job fits the declared resource budgets")
            done, _ = concurrent.futures.wait(
                active.keys(), return_when=concurrent.futures.FIRST_COMPLETED
            )
            for future in done:
                job = active.pop(future)
                active_threads -= job.threads
                active_host -= job.host_reservation_bytes
                results[job.job_id] = future.result()
    return results, peak_threads, peak_host


def _target_reached(quality: dict[str, Any]) -> bool:
    estimate = quality.get("estimate")
    target = quality.get("target")
    if not finite_number(estimate) or not finite_number(target):
        return False
    if quality.get("direction") == "lower_is_better":
        return estimate <= target
    return estimate >= target


def _summarize(campaign: Campaign, entries: list[dict[str, Any]]) -> dict[str, Any]:
    total_weight = sum(entry["weight"] for entry in entries)
    completed = [entry for entry in entries if entry["status"] == "completed"]
    failed = [entry for entry in entries if entry["status"] != "completed"]
    completed_weight = sum(entry["weight"] for entry in completed)
    coverage = completed_weight / total_weight if total_weight > 0 else 0.0
    unsupported: list[str] = []
    aggregate: dict[str, Any] | None = None
    certificate: dict[str, Any] | None = None

    quality_keys = ("metric", "direction", "method", "target")
    definitions = {
        tuple(entry["report"]["quality"].get(key) for key in quality_keys)
        for entry in completed
    }
    if completed and len(definitions) > 1:
        unsupported.append("quality definitions differ across completed jobs")
    elif completed:
        quality = completed[0]["report"]["quality"]
        direction = quality["direction"]
        estimates = [entry["report"]["quality"]["estimate"] for entry in completed]
        weighted_mean = sum(
            entry["weight"] * entry["report"]["quality"]["estimate"]
            for entry in completed
        ) / completed_weight
        aggregate = {
            "metric": quality["metric"],
            "direction": direction,
            "method": quality["method"],
            "target": quality["target"],
            "weighted_quality_mean": weighted_mean,
            "worst_quality": max(estimates) if direction == "lower_is_better" else min(estimates),
            "best_quality": min(estimates) if direction == "lower_is_better" else max(estimates),
            "completed_weight": completed_weight,
            "total_weight": total_weight,
            "coverage": coverage,
            "status": "complete" if not failed else "partial",
        }
    elif not completed:
        unsupported.append("no completed jobs")

    all_targets_reached = bool(completed) and all(
        _target_reached(entry["report"]["quality"]) for entry in completed
    )
    if (
        completed
        and not failed
        and not unsupported
        and all_targets_reached
        and len(completed) == len(entries)
    ):
        assert aggregate is not None
        certificate = {
            "schema": CERTIFICATE_SCHEMA,
            "campaign_id": campaign.campaign_id,
            "campaign_manifest_sha256": campaign.document_sha256,
            "job_count": len(completed),
            "total_weight": total_weight,
            "coverage": 1.0,
            "quality": {
                key: aggregate[key]
                for key in (*quality_keys, "weighted_quality_mean", "worst_quality",
                            "best_quality")
            },
            "all_targets_reached": True,
            "scope": "weighted aggregate of independently verified protocol v1 run reports",
            "limitations": [
                "The certificate covers only the declared jobs, explicit weights and quality definition.",
                "It does not establish semantic action equivalence beyond each validated game manifest.",
                "It does not certify unsupported games, abstraction mappings or population validity.",
            ],
        }

    return {
        "total_jobs": len(entries),
        "completed_jobs": len(completed),
        "failed_jobs": len(failed),
        "required_jobs": sum(1 for entry in entries if entry["required"]),
        "required_completed_jobs": sum(
            1 for entry in completed if entry["required"]
        ),
        "completed_weight": completed_weight,
        "total_weight": total_weight,
        "coverage": coverage,
        "failed_job_ids": [entry["job_id"] for entry in failed],
        "missing_job_ids": [],
        "aggregate": aggregate,
        "all_targets_reached": all_targets_reached,
        "unsupported": unsupported,
        "quality_certificate": certificate,
    }


def run_campaign(
    path: Path,
    output_dir: Path,
    *,
    run_script: Path = RUN_SCRIPT,
) -> dict[str, Any]:
    campaign = load_campaign(path)
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    results, peak_threads, peak_host = _run_scheduled_jobs(
        campaign, list(campaign.jobs), output_dir, run_script.resolve()
    )
    entries: list[dict[str, Any]] = []
    for job in campaign.jobs:
        outcome = results[job.job_id]
        entry: dict[str, Any] = {
            "job_id": job.job_id,
            "label": job.label,
            "weight": job.weight,
            "required": job.required,
            "threads": job.threads,
            "game_sha256": job.game_sha256,
            "status": outcome["status"],
            "reused": outcome["reused"],
            "attempts": outcome["attempts"],
        }
        if job.river_preflight_sha256 is not None:
            entry["host_reservation_bytes"] = job.host_reservation_bytes
            entry["river_preflight_sha256"] = job.river_preflight_sha256
        if outcome["status"] == "completed":
            report = outcome["report"]
            entry["target_reached"] = _target_reached(report["quality"])
            entry["report"] = {
                "path": outcome["record"]["report_path"],
                "sha256": outcome["record"]["report_sha256"],
                "strategy_artifact_sha256": report["strategy_artifact_sha256"],
                "solver": report["solver"],
                "conditions": report["conditions"],
                "quality": report["quality"],
                "verification": report["verification"],
                "stop_cause": report["stop_cause"],
                "resources": report["resources"],
            }
        else:
            entry["target_reached"] = False
            entry["error"] = outcome.get("error", "job failed")
        entries.append(entry)
    summary = _summarize(campaign, entries)
    result = {
        "schema": REPORT_SCHEMA,
        "campaign_id": campaign.campaign_id,
        "campaign_manifest_sha256": campaign.document_sha256,
        "weighting": campaign.weighting,
        "workers": campaign.workers,
        "max_total_threads": campaign.max_total_threads,
        "max_attempts": campaign.max_attempts,
        "peak_external_threads": peak_threads,
        "jobs": entries,
        "summary": summary,
    }
    if campaign.max_total_host_bytes is not None:
        result["max_total_host_bytes"] = campaign.max_total_host_bytes
        result["peak_reserved_host_bytes"] = peak_host
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    validate_parser = sub.add_parser("validate", help="validate a campaign manifest")
    validate_parser.add_argument("manifest", type=Path)
    run_parser = sub.add_parser("run", help="run a campaign and write its report")
    run_parser.add_argument("manifest", type=Path)
    run_parser.add_argument("--output-dir", type=Path, required=True)
    run_parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            campaign = load_campaign(args.manifest)
            print(json.dumps({
                "schema": "pe-solver-batch-validation/v1",
                "valid": True,
                "campaign_id": campaign.campaign_id,
                "weighting": campaign.weighting,
                "workers": campaign.workers,
                "max_total_threads": campaign.max_total_threads,
                "max_attempts": campaign.max_attempts,
                "jobs": [
                    {
                        "label": job.label,
                        "job_id": job.job_id,
                        "weight": job.weight,
                        "required": job.required,
                        "threads": job.threads,
                        "game_sha256": job.game_sha256,
                    }
                    for job in campaign.jobs
                ],
            }, sort_keys=True))
            return 0
        report = run_campaign(args.manifest, args.output_dir)
        output_path = (args.output or (args.output_dir / "batch-report.json")).resolve()
        _write_atomic(output_path, report)
        summary = report["summary"]
        print(json.dumps({
            "schema": "pe-solver-batch-run/v1",
            "campaign_id": report["campaign_id"],
            "output": str(output_path),
            "completed_jobs": summary["completed_jobs"],
            "failed_jobs": summary["failed_jobs"],
            "coverage": summary["coverage"],
            "quality_certificate": summary["quality_certificate"] is not None,
        }, sort_keys=True))
        return 0 if summary["failed_jobs"] == 0 else 1
    except (CampaignError, OSError, ValueError, json.JSONDecodeError) as error:
        print(f"batch campaign failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
