"""Write the outcome-blind v2.1 structural native action preflight."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import native_action_preflight_v21 as native

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "research/strategy_generalization/fixtures/prospective-economic-factorial-v21-physical-generation-6.json"
OUTPUT = ROOT / "research/strategy_generalization/fixtures/prospective-economic-factorial-v21-native-action-preflight-1.json"
ATTESTATION = ROOT / "research/strategy_generalization/fixtures/prospective-economic-factorial-v21-native-action-preflight-1-parser-attestation.json"


def main() -> None:
    fixture = json.loads(FIXTURE.read_bytes())
    attestation = json.loads(ATTESTATION.read_bytes())
    document = native.build_preflight(fixture, attestation)
    payload = native.canonical_bytes(document)
    OUTPUT.write_bytes(payload)
    OUTPUT.with_suffix(OUTPUT.suffix + ".sha256").write_text(
        f"{hashlib.sha256(payload).hexdigest()}  {OUTPUT.name}\n", encoding="ascii"
    )


if __name__ == "__main__":
    main()
