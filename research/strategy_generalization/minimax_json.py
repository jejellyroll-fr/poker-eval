"""Strict JSON snapshots for minimax inputs, independent of the optimizer."""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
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
    if isinstance(document, dict):
        return document
    raise ValueError("JSON document must be an object")


def read_json_snapshot(path: Path) -> tuple[dict[str, Any], str]:
    """Return the document and SHA-256 of the same immutable source bytes."""
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    return decode_json_object(raw), digest

def publish_new_json(path: Path, document: dict[str, Any]) -> None:
    """Atomically publish a report without replacing any existing path."""
    fd, temporary = tempfile.mkstemp(prefix=".minimax-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(document, stream, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
