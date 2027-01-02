"""Re-evaluate frozen policies directly from the published campaign archive."""
import argparse
import hashlib
import json
import math
import tarfile

from tools.plo4_frozen_oracle import evaluate


def audit(path):
    count = 0
    with tarfile.open(path, "r:gz") as archive:
        def read(name):
            member = archive.extractfile(name)
            if member is None:
                raise ValueError(f"missing file {name}")
            return member.read()

        for spot in ("k9_certified", "qj_wet", "77_paired"):
            report = json.loads(read(f"{spot}/summary.json"))
            for run in report["runs"]:
                for row in run["observations"]:
                    stem = f"{spot}/{row['artifact_stem']}"
                    raw = read(stem + ".profile.json")
                    if hashlib.sha256(raw).hexdigest() != row["profile_sha256"]:
                        raise ValueError(f"profile hash differs: {stem}")
                    tree = json.loads(read(stem + ".tree.json"))
                    native = json.loads(read(stem + ".run.json"))
                    result = evaluate(report["spot"]["board"], report["ranges"], tree,
                                      json.loads(raw), report["spot"])
                    for actual, expected in zip(result["br_gap_chips"], native["metrics"]["br_gap"]):
                        if not math.isclose(actual, expected, rel_tol=1e-8, abs_tol=1e-7):
                            raise ValueError(f"native BR differs: {stem}")
                    if result != row["independent"]:
                        raise ValueError(f"recorded oracle differs: {stem}")
                    count += 1
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive")
    print(f"Verified {audit(parser.parse_args().archive)} frozen policies")
