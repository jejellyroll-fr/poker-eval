"""Strict JSON snapshots for minimax inputs, independent of the optimizer."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any


def decode_json_object(raw: bytes) -> dict[str, Any]:
    """Decode one UTF-8 JSON object without accepting ambiguous values."""
    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON object key")
            result[key] = value
        return result

    def finite_float(value: str) -> float:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("nonfinite JSON number")
        return number

    def reject_constant(value: str) -> None:
        raise ValueError("nonfinite JSON number")

    try:
        document = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object,
                              parse_float=finite_float, parse_constant=reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("invalid UTF-8 JSON document") from error
    if not isinstance(document, dict):
        raise ValueError("JSON document must be an object")
    return document


def read_json_snapshot(path: Path) -> tuple[dict[str, Any], str]:
    """Return the document and SHA-256 of the same immutable source bytes."""
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    return decode_json_object(raw), digest
