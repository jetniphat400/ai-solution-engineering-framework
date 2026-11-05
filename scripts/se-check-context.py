"""Context-size check: AGENTS.md + CLAUDE.md in a project must stay within MAX_LINES lines combined.

    python se-check-context.py <project_dir>

Exit 0 when the combined line count is MAX_LINES or fewer (a missing file counts as 0), 1 when it is more, 2 on bad usage.
Python 3.8+, standard library only.
"""
import os
import sys

MAX_LINES = 200
FILES = ("AGENTS.md", "CLAUDE.md")


def count_lines(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return len(fh.read().splitlines())
    except OSError:
        return 0


def check(project_dir):
    """(total, per_file dict)."""
    per_file = {name: count_lines(os.path.join(project_dir, name)) for name in FILES}
    return sum(per_file.values()), per_file


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        sys.stderr.write("usage: se-check-context.py <project_dir>\n")
        return 2
    total, per_file = check(argv[0])
    detail = ", ".join("%s=%d" % (n, c) for n, c in per_file.items())
    if total > MAX_LINES:
        sys.stderr.write("context too large: %d lines (%s) exceeds the %d-line limit for AGENTS.md + CLAUDE.md\n" % (
            total, detail, MAX_LINES))
        return 1
    print("context ok: %d lines (%s), limit %d" % (total, detail, MAX_LINES))
    return 0


if __name__ == "__main__":
    sys.exit(main())
