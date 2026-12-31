import tempfile
import unittest
from pathlib import Path

from scripts.ci.research_contracts import verify_inventory


class ResearchContractInventoryTests(unittest.TestCase):
    def check_xml(self, cases, suites=("test_a", "test_b")):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "junit.xml"
            path.write_text("<testsuites><testsuite>" + cases + "</testsuite></testsuites>")
            return verify_inventory(path, suites)

    def test_counts_each_module(self):
        self.assertEqual(self.check_xml('<testcase classname="tests.test_a.C"/>'
                                        '<testcase classname="tests.test_b"/>'),
                         {"test_a": 1, "test_b": 1})

    def test_rejects_missing_skipped_and_unrecognized_cases(self):
        for cases in ('<testcase classname="tests.test_a"/>',
                      '<testcase classname="tests.test_a"><skipped/></testcase>'
                      '<testcase classname="tests.test_b"/>',
                      '<testcase classname="tests.test_c"/>',
                      '<testcase classname="tests.test_a"><failure/></testcase>'):
            with self.subTest(cases=cases), self.assertRaises(ValueError):
                self.check_xml(cases)

    def test_rejects_duplicate_inventory(self):
        with self.assertRaises(ValueError):
            self.check_xml("", ("test_a", "test_a"))


if __name__ == "__main__":
    unittest.main()
