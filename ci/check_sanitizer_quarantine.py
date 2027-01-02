"""Check that every selected sanitizer test actually ran once."""
import argparse
import json
from pathlib import Path


def verify(selection, junit):
    names = [test["name"] for test in selection["tests"]]
    if not names or len(set(names)) != len(names):
        raise ValueError("empty or duplicate sanitizer selection")
    if junit.tag not in {"testsuite", "testsuites"}:
        raise ValueError("invalid JUnit root")
    for suite in (element for element in junit.iter() if element.tag in {"testsuite", "testsuites"}):
        for field in ("failures", "errors"):
            try:
                count = int(suite.get(field, "0"))
            except ValueError as exc:
                raise ValueError(f"invalid JUnit {field} count") from exc
            if count != 0:
                raise ValueError(f"sanitizer suite reports {field}: {count}")
    if any(element.tag in {"failure", "error"} for element in junit.iter()):
        raise ValueError("sanitizer tests failed")
    cases = list(junit.iter("testcase"))
    executed = [case.get("name") for case in cases
                if case.find("skipped") is None and case.get("status", "run") == "run"]
    if len(cases) != len(names) or len(executed) != len(names) or set(executed) != set(names):
        raise ValueError(f"coverage mismatch: selected={sorted(names)}, executed={executed}")
    return len(executed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("selection", type=Path)
    parser.add_argument("junit", type=Path)
    args = parser.parse_args()
    from defusedxml.ElementTree import parse
    count = verify(json.loads(args.selection.read_text()), parse(args.junit, forbid_dtd=True).getroot())
    print(f"Executed {count} selected sanitizer tests")


if __name__ == "__main__":
    main()
