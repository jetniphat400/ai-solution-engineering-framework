"""Run one unittest start directory and write per-test outcomes as JSON.

    python testrun.py <start_dir> <out_json> [pattern]      (cwd = the workspace under test; pattern default test*.py)

Outcome per test id: pass | fail | error | skip. A failing subTest marks the whole
test as failed (the test counts once). Import errors show up as an error outcome
for the broken module. Standard library only.
"""
import json
import os
import sys
import unittest


class Collector(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.outcomes = {}

    def startTest(self, test):
        super().startTest(test)
        self.outcomes.setdefault(test.id(), "pass")

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.outcomes[test.id()] = "fail"

    def addError(self, test, err):
        super().addError(test, err)
        self.outcomes[test.id()] = "error"

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.outcomes[test.id()] = "skip"

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            self.outcomes[test.id()] = "fail"


def main():
    start, out_path = sys.argv[1], sys.argv[2]
    pattern = sys.argv[3] if len(sys.argv) > 3 else "test*.py"
    sys.path.insert(0, os.getcwd())
    result = Collector()
    if not os.path.isdir(start):
        payload = {"outcomes": {}, "start_dir_missing": True}
    else:
        suite = unittest.TestLoader().discover(start, pattern=pattern)
        suite.run(result)
        payload = {"outcomes": result.outcomes, "start_dir_missing": False}
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)


if __name__ == "__main__":
    main()
