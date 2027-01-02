"""Load the solver and keep Windows DLL search directories alive."""

import ctypes
import os
from pathlib import Path

_directory_handles = {}


def load_library(path):
    library = Path(path).resolve()
    if os.name == "nt":
        directories = [library.parent]
        root = os.environ.get("POKER_EVAL_DLL_ROOT")
        compiler = os.environ.get("POKER_EVAL_COMPILER_BIN")
        if root:
            directories.extend(sorted({dll.parent for dll in Path(root).rglob("*.dll")}))
        if compiler:
            directories.append(Path(compiler))
        if not root and not compiler:
            directories.extend(Path(p) for p in os.environ.get("PATH", "").split(os.pathsep) if p)
        for directory in directories:
            key = str(directory.resolve())
            if directory.is_dir() and key not in _directory_handles:
                _directory_handles[key] = os.add_dll_directory(key)
    return ctypes.CDLL(str(library))
