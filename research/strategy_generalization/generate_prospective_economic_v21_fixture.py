"""Write the deterministic, outcome-blind physical v2.1 fixture artifact."""

from __future__ import annotations

import hashlib
from pathlib import Path

from materialize_prospective_economic_v21 import build_fixture, fixture_bytes

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "research/strategy_generalization/fixtures/prospective-economic-factorial-v21-physical-generation-4.json"
PROGRESS = ROOT / "research/strategy_generalization/fixtures/prospective-economic-factorial-v21-physical-generation-4-progress.json"


def main() -> None:
    payload = fixture_bytes(build_fixture(PROGRESS))
    OUTPUT.write_bytes(payload)
    OUTPUT.with_suffix(OUTPUT.suffix + ".sha256").write_text(
        f"{hashlib.sha256(payload).hexdigest()}  {OUTPUT.name}\n", encoding="ascii"
    )
    progress_payload = PROGRESS.read_bytes()
    PROGRESS.with_suffix(PROGRESS.suffix + ".sha256").write_text(
        f"{hashlib.sha256(progress_payload).hexdigest()}  {PROGRESS.name}\n", encoding="ascii"
    )


if __name__ == "__main__":
    main()
