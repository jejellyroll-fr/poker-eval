import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from ci.collect_installed_candidate_evidence import collect


class CandidateEvidenceTests(unittest.TestCase):
    def test_hash_paths_and_failures_are_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wheel = root / "candidate.whl"
            wheel.write_bytes(b"wheel")
            trial = dict(candidate_sha="abc", wheel_sha256=hashlib.sha256(b"wheel").hexdigest(),
                         wrapper_path="/venv/wrapper", extension_path="/venv/extension")
            probe = dict(wrapper="/venv/wrapper", extension="/venv/extension")
            t, p, j = (root / name for name in ("trial.json", "probe.json", "junit.xml"))
            t.write_text(json.dumps(trial))
            p.write_text(json.dumps(probe))
            j.write_text('<testsuite tests="1" failures="0" errors="0"><testcase name="ok"/></testsuite>')
            self.assertEqual(collect(t, p, j, wheel)["candidate_sha"], "abc")
            wheel.write_bytes(b"different")
            with self.assertRaises(ValueError):
                collect(t, p, j, wheel)
            wheel.write_bytes(b"wheel")
            p.write_text(json.dumps(dict(probe, extension="/other")))
            with self.assertRaises(ValueError):
                collect(t, p, j, wheel)
            p.write_text(json.dumps(probe))
            j.write_text('<testsuite tests="1" failures="1" errors="0"/>')
            with self.assertRaises(ValueError):
                collect(t, p, j, wheel)


if __name__ == "__main__":
    unittest.main()
