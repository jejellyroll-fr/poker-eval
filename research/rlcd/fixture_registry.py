"""Pinned fixture and game-manifest identities for the bounded CARS adapters."""
import hashlib
from pathlib import Path

DIRECTORY = Path(__file__).parent / "fixtures"
PLO_FIXTURES = ("plo4", "plo4_a7_dry", "plo4_qj_wet", "plo4_77_paired", "plo4_t9_coordinated")
FIXTURES = ("leduc",) + PLO_FIXTURES
# Each pair binds the generated private ranges and the protocol game manifest.
IDENTITIES = {
    "leduc": ("156f7684291bac8edb7b7f53fbe9eedae15008d618798f660f12516897c3dda1",
              "12386bea14227932b79a626897b4e0339873c5c77b31ac90e7f3669c19240e71"),
    "plo4": ("f150e9ed20ae99d8d3c4c7dbc93fa2ce3491467b7baa7ae1eef20264bc6f27de",
             "4b7dfcaa26531ee0b8e5ce41ba0232a9857cfe44d85d3384c8ee6820d766eade"),
    "plo4_a7_dry": ("f305eb17a2b1777faba5fafa87722abeb434854dd9319fda9338933081d73cee",
                    "e29cfaee80d87f5cb9963f8473dbef54ad81059187741dd9731f0809d269a1a1"),
    "plo4_qj_wet": ("c082037ffec08eeddc911f145aaca5c00d369fd5bb5d254a534c80a7acc8865e",
                    "0db46f170818ed083d8d84614319dbf96ecc83c64dcd926f1bdbe937a7aa93df"),
    "plo4_77_paired": ("f9bf5d56e07fc94ee3ef81548457a04a1f56dea99913a3a75bf311d1d5d9e400",
                       "5b36f924daaa8e03a28fa7598e6b1adae07b7fad041156a186b813b5c7f1d867"),
    "plo4_t9_coordinated": ("c66f03df6b35fa17b384f29306bd6341c274d07e6decb33cef4fada4e53c03df",
                            "8b7f07d9ba277e2643123c698d7c4724243e023220f8615719c9acb179644622"),
}


def validate_manifest(path, fixture):
    if fixture not in IDENTITIES:
        raise ValueError("unsupported fixture")
    expected = IDENTITIES[fixture][1]
    if hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected:
        raise ValueError("fixture manifest identity mismatch")
    if hashlib.sha256((DIRECTORY / (fixture + ".json")).read_bytes()).hexdigest() != IDENTITIES[fixture][0]:
        raise ValueError("fixture identity mismatch")
