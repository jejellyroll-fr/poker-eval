"""Optional #149 native board texture IDs for reported decisions."""
import ctypes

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
    """Attach identified texture evidence without merging or changing weights."""
    if not getattr(provider, "identity", None):
        raise ValueError("texture provider requires an identity")
    rows = []
    for row in report["rows"]:
        texture = provider(row["identity"].board)
        if type(texture) is not int or texture < 0:
            raise ValueError("invalid texture ID")
        rows.append({**row, "texture_id": texture})
    return {**report, "rows": rows, "texture_provider": provider.identity}
