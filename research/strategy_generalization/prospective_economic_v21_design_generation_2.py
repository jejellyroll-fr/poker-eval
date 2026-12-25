"""Design generation 2: supersede the minimax input contract of generation 1.

Generation 1 names ``candidate_identity_contract`` as the minimax matrix rows.
That index contains the minimax mixture itself and the development ranking,
which only exist once the matrix has been evaluated. Generation 1 stays
byte-identical; this module records the replacement input set and inherits
every other field from it. No candidate EV or outcome is read.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import prospective_economic_v21_design as parent

SCHEMA = "pe-555-prospective-economic-factorial-design-supersession/v2.1"
PARENT_DESIGN_SHA256 = "cf37d9845bc52eaa141af157c4fce05f290c4a1d4bdce064953c8b35b8007bb2"
PARENT_DESIGN_FILE_SHA256 = "f9a64329d0b3b2f7aedee9b920359472da74258f3e7cf032ab8c4b58f2b70790"
PARENT_DESIGN_PATH = (
    "research/strategy_generalization/fixtures/prospective-economic-factorial-v21-design.json"
)
EXCLUDED_ARMS = {
    "selective": (
        "chosen from the development matrix; it resolves afterwards to one of the "
        "input candidate_ids and adds no row"
    ),
    "frozen_minimax": "the mixture solved from the matrix; it cannot be one of its own inputs",
}


def minimax_input_candidate_ids() -> list[str]:
    """Return the candidate IDs whose policies precede the development matrix."""
    return [candidate_id
            for arm, candidate_ids in parent.candidate_identity_index().items()
            if arm not in EXCLUDED_ARMS
            for candidate_id in candidate_ids]


def _parent_design() -> dict[str, Any]:
    path = Path(__file__).resolve().parents[2] / PARENT_DESIGN_PATH
    payload = path.read_bytes()
    parent._require(hashlib.sha256(payload).hexdigest() == PARENT_DESIGN_FILE_SHA256,
                    "generation 1 design bytes differ from the superseded identity")
    document = json.loads(payload)
    parent.validate_abstract_design(document)
    parent._require(document["design_sha256"] == PARENT_DESIGN_SHA256,
                    "generation 1 design self-hash differs from the superseded identity")
    return document


def effective_minimax_procedure() -> dict[str, Any]:
    """Return the generation 1 minimax procedure with its input rows replaced."""
    procedure = copy.deepcopy(_parent_design()["minimax_procedure"])
    procedure["matrix_rows"] = (
        "exactly the candidate_ids of the generation 2 minimax_input_contract"
    )
    procedure["input_candidate_ids"] = minimax_input_candidate_ids()
    return procedure


def build_generation_2() -> dict[str, Any]:
    _parent_design()
    candidate_ids = minimax_input_candidate_ids()
    module_path = Path(__file__).resolve()
    generator_path = module_path.with_name(
        "generate_prospective_economic_v21_design_generation_2.py"
    )
    document: dict[str, Any] = {
        "schema": SCHEMA,
        "protocol_id": "plo4-semantic-hybrid-factorial-v2.1",
        "design_generation": 2,
        "execution_status": "NOT EXECUTABLE: ABSTRACT DESIGN ONLY",
        "candidate_outcomes_read": False,
        "supersedes": {
            "design_generation": 1,
            "design_path": PARENT_DESIGN_PATH,
            "design_sha256": PARENT_DESIGN_SHA256,
            "file_sha256": PARENT_DESIGN_FILE_SHA256,
            "fields": ["minimax_procedure.matrix_rows"],
            "reason": (
                "the generation 1 rows include the minimax mixture and the development "
                "ranking, both of which depend on the matrix they would enter"
            ),
        },
        "inherited_unchanged": (
            "contexts, seeds, grids, candidate identities, arm specifications, coverage "
            "gates and every other generation 1 field"
        ),
        "minimax_input_contract": {
            "rule": (
                "a candidate is a matrix row only if its per-combo action distribution "
                "is fixed before the development EV matrix is computed"
            ),
            "excluded_arms": EXCLUDED_ARMS,
            "development_selected_policies": (
                "no development selection adds a row: every grid configuration is "
                "already a row, and selective is an alias of one of them; regret is "
                "computed over this same input set"
            ),
            "candidate_count": len(candidate_ids),
            "candidate_ids": candidate_ids,
            "candidate_ids_sha256": parent.canonical_sha256(candidate_ids),
        },
        "design_source_identities": {
            "module_sha256": hashlib.sha256(module_path.read_bytes()).hexdigest(),
            "generator_script_sha256": hashlib.sha256(generator_path.read_bytes()).hexdigest(),
        },
    }
    document["design_sha256"] = parent.canonical_sha256(document)
    return document


def validate_generation_2(document: dict[str, Any]) -> None:
    parent._require(document == build_generation_2(),
                    "generation 2 design differs from the frozen supersession contract")


def serialize_generation_2(document: dict[str, Any]) -> str:
    validate_generation_2(document)
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
