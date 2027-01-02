"""Regression tests for the weekly sanitizer coverage check."""
import unittest
import xml.etree.ElementTree as ET

from ci.check_sanitizer_quarantine import verify


class QuarantineCoverage(unittest.TestCase):
    def test_exact_execution(self):
        selection = {"tests": [{"name": "a"}, {"name": "b"}]}
        root = ET.fromstring('<testsuite><testcase name="b" status="run"/>'
                             '<testcase name="a" status="run"/></testsuite>')
        self.assertEqual(verify(selection, root), 2)

    def test_missing_skipped_and_duplicate_cases(self):
        selection = {"tests": [{"name": "a"}, {"name": "b"}]}
        for xml in ('<testsuite><testcase name="a"/></testsuite>',
                    '<testsuite><testcase name="a"/><testcase name="b"><skipped/></testcase></testsuite>',
                    '<testsuite><testcase name="a"/><testcase name="b" status="notrun"/></testsuite>',
                    '<testsuite><testcase name="a"/><testcase name="a"/></testsuite>'):
            with self.subTest(xml=xml), self.assertRaises(ValueError):
                verify(selection, ET.fromstring(xml))

    def test_empty_or_duplicate_selection(self):
        for names in ([], ["a", "a"]):
            with self.subTest(names=names), self.assertRaises(ValueError):
                verify({"tests": [{"name": n} for n in names]}, ET.fromstring("<testsuite/>"))

    def test_failed_or_errored_tests_are_not_successful_evidence(self):
        selection = {"tests": [{"name": "a"}]}
        for outcome in ("failure", "error"):
            xml = f'<testsuite><testcase name="a" status="run"><{outcome}/></testcase></testsuite>'
            with self.subTest(outcome=outcome), self.assertRaisesRegex(ValueError, "failed"):
                verify(selection, ET.fromstring(xml))

    def test_suite_level_failures_and_invalid_reports_are_rejected(self):
        selection = {"tests": [{"name": "a"}]}
        for xml in ('<testsuite failures="1"><testcase name="a"/></testsuite>',
                    '<testsuites><testsuite errors="1"><testcase name="a"/></testsuite></testsuites>',
                    '<testsuite><error/><testcase name="a"/></testsuite>',
                    '<testsuite failures="invalid"><testcase name="a"/></testsuite>',
                    '<unrelated><testcase name="a"/></unrelated>'):
            with self.subTest(xml=xml), self.assertRaises(ValueError):
                verify(selection, ET.fromstring(xml))


if __name__ == "__main__":
    unittest.main()
