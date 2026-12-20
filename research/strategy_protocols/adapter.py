"""Offline JSON/file adapters for the strategy protocol domain."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .domain import (
    ProtocolError,
    VerifiedProtocol,
    decode_oracle_policy,
    verify_protocol,
)


def read_json(path: str | Path, label: str = "JSON document") -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ProtocolError(f"cannot read {label}: {error}") from error


def write_json(document: Mapping[str, Any] | list[Any], path: str | Path) -> None:
    target = Path(path)
    if target.parent and not target.parent.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(document, indent=2, sort_keys=True,
                         ensure_ascii=False, allow_nan=False) + "\n"
    target.write_bytes(payload.encode("utf-8"))


def load_protocol(path: str | Path) -> VerifiedProtocol:
    return verify_protocol(read_json(path, "protocol artifact"))


def load_source_policy(path: str | Path) -> dict[Any, dict[str, float]]:
    return decode_oracle_policy(read_json(path, "source policy"))
