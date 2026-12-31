"""Identity of the only game supported by the Kuhn pilot."""
import hashlib
from pathlib import Path

MANIFEST_SHA256 = "b1c5f893d4619ec8654e26a7dc594d16cadb0b6d6317ca729009cbf800589fb3"


def validate_manifest(path):
    if hashlib.sha256(Path(path).read_bytes()).hexdigest() != MANIFEST_SHA256:
        raise ValueError("unsupported Kuhn game manifest")
