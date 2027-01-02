import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from research.cd_cfr import native_library


class NativeLibraryTests(unittest.TestCase):
    def test_windows_registers_and_retains_dependency_directories(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            solver, dependency, compiler = (root / name for name in ("solver", "dependency", "compiler"))
            for directory in (solver, dependency, compiler):
                directory.mkdir()
            (dependency / "runtime.dll").touch()
            handles = []

            def register(path):
                handles.append((path, object()))
                return handles[-1][1]

            fake_os = SimpleNamespace(name="nt", pathsep=os.pathsep, add_dll_directory=register,
                environ={"POKER_EVAL_DLL_ROOT": str(root), "POKER_EVAL_COMPILER_BIN": str(compiler)})
            with patch.object(native_library, "os", fake_os), \
                    patch.object(native_library.ctypes, "CDLL", return_value=object()) as load, \
                    patch.object(native_library, "_directory_handles", {}):
                native_library.load_library(solver / "solver.dll")
                native_library.load_library(solver / "solver.dll")
                self.assertEqual({p for p, _ in handles}, {str(d.resolve()) for d in (solver, dependency, compiler)})
                self.assertEqual(len(handles), 3)
                self.assertEqual(len(native_library._directory_handles), 3)
                load.assert_called_with(str((solver / "solver.dll").resolve()))


if __name__ == "__main__":
    unittest.main()
