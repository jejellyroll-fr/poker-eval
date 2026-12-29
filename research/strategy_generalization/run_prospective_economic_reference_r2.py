"""Load R2 only after an independent development projection is attested."""
from __future__ import annotations

import base64
import hashlib
import json
import subprocess  # nosec B404  # nosemgrep
import sys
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
    "prospective_reference_r2.py": "cd6cb8981fefdf08be59de27cf532843863dd26d80ba78e2e4a80423251c4b69",
}
# Set only after independent attestation of the development projection.
PRODUCTION_PROJECTION_SHA256 = None


# The worker executes the exact captured source bytes in a fresh interpreter.
# Isolated mode and no site initialization prevent ambient module cache and
# import-path state from substituting a different native_process implementation.
_WORKER = """
import base64, json, sys, types
payload = json.load(sys.stdin)
for name in ("native_process", "prospective_reference_r2"):
    source = base64.b64decode(payload["sources"][name])
    module = types.ModuleType(name)
    module.__file__ = payload["root"] + "/" + name + ".py"
    sys.modules[name] = module
    exec(compile(source, module.__file__, "exec"), module.__dict__)
from pathlib import Path
result = sys.modules["prospective_reference_r2"]._run_reference(
    base64.b64decode(payload["projection"]), payload["manifest"],
    base64.b64decode(payload["binary"]), Path(payload["destination"]))
json.dump(result, sys.stdout)
"""


def load_reference():
    captured = {}
    for filename, expected in PINNED_SOURCES.items():
        source = (ROOT / filename).read_bytes()
        if hashlib.sha256(source).hexdigest() != expected:
            raise ValueError("R2 source identity mismatch")
        captured[filename] = source
    if PRODUCTION_PROJECTION_SHA256 is None:
        raise ValueError("independent development projection attestation unavailable")
    manifest = dict(IDENTITIES, production_projection_sha256=PRODUCTION_PROJECTION_SHA256,
                    execution_status="NOT EXECUTED", validation_or_final_contexts_permitted=False,
                    candidate_economic_ev_permitted=False)
    return captured, manifest


def run_reference_r2(projection: Path, binary: Path, destination: Path):
    sources, manifest = load_reference()
    if projection.absolute() != PROJECTION:
        raise ValueError("an independently attested development projection is required")
    if destination.absolute() != OUTPUT:
        raise ValueError("reference output must use the separate R2 destination")
    if projection.is_symlink() or binary.is_symlink():
        raise ValueError("redirected inputs are prohibited")
    encode = lambda data: base64.b64encode(data).decode("ascii")
    payload = {
        "sources": {name: encode(sources[name + ".py"])
                    for name in ("native_process", "prospective_reference_r2")},
        "root": str(ROOT), "manifest": manifest, "destination": str(destination.absolute()),
        "projection": encode(projection.read_bytes()), "binary": encode(binary.read_bytes()),
    }
    # Fixed interpreter and worker code; untrusted data is passed only on stdin.
    child = subprocess.run([sys.executable, "-I", "-S", "-c", _WORKER],  # nosec B603  # nosemgrep
                           input=json.dumps(payload), capture_output=True, text=True, check=False)
    if child.returncode:
        raise ValueError("isolated R2 reference failed: " + child.stderr[-2000:])
    return json.loads(child.stdout)
