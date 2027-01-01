"""Extend the synthetic check/check branch with a betting round on each street."""
import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "docs/studio-validation/fixtures"


def extend(document, streets):
    template = copy.deepcopy(document["nodes"])
    nodes = document["nodes"]
    parent = "n3"
    for street, board in streets:
        ids = {n["id"]: f"n{len(nodes) + i}" for i, n in enumerate(template)}
        ids["n0"] = parent
        additions = []
        for node in template:
            node = copy.deepcopy(node)
            node["id"] = ids[node["id"]]
            node["street"] = street
            snap = node["snapshot"]
            snap["street"] = street
            snap["board"] = board
            snap["board_revealed"] = len(board)
            for action in node["actions"]:
                action["next"] = ids[action["next"]]
            additions.append(node)
        if parent == "n3":
            nodes[:] = [n for n in nodes if n["id"] != parent]
        else:
            nodes[:] = [n for n in nodes if n["id"] != parent]
        nodes.extend(additions)
        parent = ids["n3"]
    return document


if __name__ == "__main__":
    for name, streets in (
        ("plo4-turn", [("RIVER", [50, 20, 17, 1, 2])]),
        ("plo4-flop", [("TURN", [50, 20, 17, 1]), ("RIVER", [50, 20, 17, 1, 2])]),
    ):
        base = json.loads((ROOT / f"{name}.json").read_text())
        result = extend(base, streets)
        (ROOT / f"{name}-multistreet.json").write_text(json.dumps(result, indent=2) + "\n")
