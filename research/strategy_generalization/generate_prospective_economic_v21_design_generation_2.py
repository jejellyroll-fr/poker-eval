"""Write the outcome-blind generation 2 supersession of the v2.1 design."""

from __future__ import annotations

from pathlib import Path

import prospective_economic_v21_design_generation_2 as generation_2

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / (
    "research/strategy_generalization/fixtures/"
    "prospective-economic-factorial-v21-design-generation-2.json"
)


def main() -> None:
    document = generation_2.build_generation_2()
    OUTPUT.write_text(generation_2.serialize_generation_2(document), encoding="utf-8")


if __name__ == "__main__":
    main()
