"""Check that every selected sanitizer test actually ran once."""
import argparse
import json
from pathlib import Path


def verify(selection, junit):
    names = [test["name"] for test in selection["tests"]]
    if not names or len(set(names)) != len(names):
        raise ValueError("empty or duplicate sanitizer selection")
    cases = list(junit.iter("testcase"))
    failed = [case.get("name") for case in cases
              if case.find("failure") is not None or case.find("error") is not None]
    if failed:
        raise ValueError(f"sanitizer tests failed: {failed}")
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
