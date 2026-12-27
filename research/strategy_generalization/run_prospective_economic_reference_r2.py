"""Load R2 only after an independent development projection is attested."""
from __future__ import annotations

import hashlib
import importlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECTION = ROOT / "results/prospective-development-projection-r2.json"
OUTPUT = ROOT / "results/prospective-economic-v2-reference-r2"

# Historical identities are attestations. No historical data is opened here.
IDENTITIES = {
    "r1_runner_sha256": "9fb397456eaa3dae905750be5300149613203f82124a5df4c15223f406643026",
    "r1_protocol_sha256": "8f856ac7cb9650c0be8c0a7d212cb6bac856db74fb48d681f3ca9ea63f849db7",
    "parent_protocol_sha256": "ccfb7f392ed533233a932cceacd266c08999a61ffce2ef280300889ee704dce5",
    "fixture_sha256": "aca81cfeedf993c84d5579a0e22b055d74c63264cc82d2a3c7cb45d14313097f",
    "native_lane_sha256": "d02c3cb44fe94d6906456d9559bbd2b020403df1ac46428837bbed77f5da6ba8",
    "launcher_sha256": "437ef0a6efc0c7d7f940036e22bf3f9687b40f2e592e29d969d1d7f1230af80d",
}
PINNED_SOURCES = {
    "run_prospective_economic_v2_reference_generation.py": IDENTITIES["r1_runner_sha256"],
    "native_process.py": IDENTITIES["launcher_sha256"],
    "prospective_reference_r2.py": "e53764c72e325a8de66e0ea08d4f578989f3b997e941e8323b29c7de729cac55",
}
# Set only after independent attestation of the development projection.
PRODUCTION_PROJECTION_SHA256 = None


def load_reference():
    for filename, expected in PINNED_SOURCES.items():
        if hashlib.sha256((ROOT / filename).read_bytes()).hexdigest() != expected:
            raise ValueError("R2 source identity mismatch")
    if PRODUCTION_PROJECTION_SHA256 is None:
        raise ValueError("independent development projection attestation unavailable")
    implementation = importlib.import_module("prospective_reference_r2")
    if not implementation.__file__ or Path(implementation.__file__).resolve() != ROOT / "prospective_reference_r2.py":
        raise ValueError("R2 implementation path mismatch")
    manifest = dict(IDENTITIES, production_projection_sha256=PRODUCTION_PROJECTION_SHA256,
                    execution_status="NOT EXECUTED", validation_or_final_contexts_permitted=False,
                    candidate_economic_ev_permitted=False)
    return implementation, manifest


def run_reference_r2(projection: Path, binary: Path, destination: Path):
    implementation, manifest = load_reference()
    if projection.absolute() != PROJECTION:
        raise ValueError("an independently attested development projection is required")
    if destination.absolute() != OUTPUT:
        raise ValueError("reference output must use the separate R2 destination")
    if projection.is_symlink() or binary.is_symlink():
        raise ValueError("redirected inputs are prohibited")
    return implementation._run_reference(projection.read_bytes(), manifest, binary.read_bytes(), destination)
