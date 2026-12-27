"""Write the no-EV development-only v2.1 policy composition manifest."""

from __future__ import annotations

import hashlib

import compose_v21_development_policies as composer


def main() -> None:
    payload = composer.serialize_manifest(composer.build_manifest())
    composer.OUTPUT_PATH.write_bytes(payload)
    composer.OUTPUT_PATH.with_suffix(composer.OUTPUT_PATH.suffix + ".sha256").write_text(
        f"{hashlib.sha256(payload).hexdigest()}  {composer.OUTPUT_PATH.name}\n",
        encoding="ascii",
    )


if __name__ == "__main__":
    main()
