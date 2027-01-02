"""Optional #149 native board texture IDs for reported decisions."""
import ctypes
from math import fsum

from .report import _cards


class NativeTextureIds:
    identity = "pe_board_texture_id/large/v1"

    def __init__(self, library):
        # Reuse the repository's Windows DLL loading support.
        from research.runout_locks.selector import load_native_library
        self.library, self.dll_directories = load_native_library(library)
        self.function = self.library.pe_board_texture_id
        self.function.argtypes = (ctypes.c_uint64, ctypes.c_int)
        self.function.restype = ctypes.c_uint64

    def __call__(self, board):
        cards = _cards(board)
        if len(cards) not in (3, 4, 5):
            raise ValueError("texture requires a flop, turn or river board")
        # PE_TEXTURE_FILTER_LARGE is 3. Card indices use the native mask order.
        return int(self.function(sum(1 << c for c in cards), 3))


def with_textures(report, provider):
    """Attach texture evidence and summarize observed reach within each texture."""
    if not getattr(provider, "identity", None):
        raise ValueError("texture provider requires an identity")
    cache, groups = {}, {}

    def texture_for(board):
        board = tuple(board)
        if board not in cache:
            texture = provider(board)
            if type(texture) is not int or texture < 0:
                raise ValueError("invalid texture ID")
            cache[board] = texture
        return cache[board]

    def group_for(texture):
        return groups.setdefault(texture, {"rows": [], "excluded": [], "censored": []})

    rows = []
    for row in report["rows"]:
        texture = texture_for(row["identity"].board)
        rows.append({**row, "texture_id": texture})
        group_for(texture)["rows"].append(row)
    for kind in ("excluded", "censored"):
        for row in report[kind]:
            group_for(texture_for(row["board"]))[kind].append(row)

    summaries = []
    for texture, group in sorted(groups.items()):
        local = group["rows"]
        positive = [row for row in local if row["exposure"] > 0]
        exposure = fsum(row["exposure"] for row in positive)
        completed = fsum(row["target_mass"] for row in local)
        excluded = {}
        for row in group["excluded"]:
            excluded.setdefault(row["reason"], []).append(row["target_mass"])
        excluded = {reason: fsum(masses) for reason, masses in sorted(excluded.items())}
        censored = fsum(row["target_mass"] for row in group["censored"])
        frequencies = ev = None
        if exposure:
            action_count = len(positive[0]["frequencies"])
            frequencies = tuple(fsum(row["exposure"] * row["frequencies"][i] for row in positive)
                                / exposure for i in range(action_count))
            if all(row["ev"] is not None for row in positive):
                ev = tuple(fsum(row["exposure"] * row["ev"][i] for row in positive)
                           / exposure for i in range(action_count))
        warnings = []
        if group["excluded"] or group["censored"]:
            warnings.append("incomplete_target_coverage")
        if any(row["sampled"] is None for row in positive):
            warnings.append("unknown_policy_coverage")
        if any(row["sampled"] is True for row in positive):
            warnings.append("sampled_policy_coverage")
        if exposure and ev is None:
            warnings.append("missing_ev")
        if not exposure:
            warnings.append("zero_exposure")
        summaries.append({"texture_id": texture, "expected_mass": fsum([completed, censored, *excluded.values()]),
                          "completed_mass": completed, "excluded_mass": excluded, "censored_mass": censored,
                          "row_ids": [row["id"] for row in local],
                          "excluded_ids": [row["id"] for row in group["excluded"]],
                          "censored_ids": [row["id"] for row in group["censored"]],
                          "exposure": exposure, "frequencies": frequencies, "ev": ev,
                          "warnings": warnings, "certified": False})
    return {**report, "rows": rows, "texture_provider": provider.identity,
            "texture_groups": summaries, "texture_weight_definition": "target_mass * conditional_reach"}
