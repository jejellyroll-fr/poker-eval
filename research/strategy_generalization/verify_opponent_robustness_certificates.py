"""Verify native certificate JSON files against the persisted robustness ledger."""

import sys
from pathlib import Path

from opponent_robustness import verify_native_certificate_documents

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "research/strategy_generalization/results/opponent-robustness-v1"


if __name__ == "__main__":
    result = verify_native_certificate_documents(
        RESULTS.parent / "opponent-robustness-v1.json",
        Path(sys.argv[1]) if len(sys.argv) > 1 else RESULTS / "native-certificates",
    )
    print(f"Verified {result['profile_count']} certificates; max root delta "
          f"{result['max_abs_python_vs_native_root_delta_chips']:.17g} chips")
