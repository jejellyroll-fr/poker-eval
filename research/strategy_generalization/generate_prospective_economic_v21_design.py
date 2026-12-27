"""Write the outcome-blind, non-executable v2.1 factorial design manifest."""

from __future__ import annotations

from pathlib import Path

import prospective_economic_v21_design as design

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "research/strategy_generalization/fixtures/prospective-economic-factorial-v21-design.json"


def main() -> None:
    document = design.build_abstract_design()
    OUTPUT.write_text(design.serialize_design(document), encoding="utf-8")


if __name__ == "__main__":
    main()
