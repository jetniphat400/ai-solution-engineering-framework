"""Validate the task suite: hidden tests must discriminate, the reference must pass.

For every task (default: all), in throwaway temp copies (task folders are never touched):
  starter   = tasks/<T>/workspace                       -> hidden tests must NOT all pass
  reference = starter + tasks/<T>/reference overlay     -> visible AND hidden must all pass
Also checks meta.json's hidden_total / security_total against what actually ran.

    python validate.py [T0 T1 ...]        exit code 1 if any check fails
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score  # noqa: E402

BENCH = os.path.dirname(HERE)
TASKS = os.path.join(BENCH, "tasks")


def rmtree(path):
    shutil.rmtree(path, ignore_errors=True)


def evaluate(task_dir, with_reference):
    tmp = tempfile.mkdtemp(prefix="bench_validate_")
    try:
        ws = os.path.join(tmp, "ws")
        score.copy_tree(os.path.join(task_dir, "workspace"), ws)
        if with_reference:
            score.copy_tree(os.path.join(task_dir, "reference"), ws)
        visible = score.run_tests(ws, "tests")
        score.copy_tree(os.path.join(task_dir, "hidden"), os.path.join(ws, "tests_hidden"))
        hidden = score.run_tests(ws, "tests_hidden")
        return visible, hidden
    finally:
        rmtree(tmp)


def main():
    wanted = sys.argv[1:] or sorted(d for d in os.listdir(TASKS) if d.startswith("T"))
    rows, problems = [], []
    for tid in wanted:
        task_dir = os.path.join(TASKS, tid)
        with open(os.path.join(task_dir, "meta.json"), encoding="utf-8") as fh:
            meta = json.load(fh)
        markers = meta.get("security_tests") or []
        s_vis, s_hid = evaluate(task_dir, False)
        r_vis, r_hid = evaluate(task_dir, True)
        sv, st = score.count(s_vis["outcomes"])
        sh, st_h = score.count(s_hid["outcomes"])
        rv, rt = score.count(r_vis["outcomes"])
        rh, rt_h = score.count(r_hid["outcomes"])
        r_sec, r_sec_n = score.count(r_hid["outcomes"], markers) if markers else (0, 0)
        s_sec, _ = score.count(s_hid["outcomes"], markers) if markers else (0, 0)
        row = {
            "task": tid,
            "starter_visible": "%d/%d" % (sv, st),
            "starter_hidden": "%d/%d" % (sh, meta["hidden_total"]),
            "starter_security": "%d/%d" % (s_sec, meta["security_total"]),
            "reference_visible": "%d/%d" % (rv, rt),
            "reference_hidden": "%d/%d" % (rh, meta["hidden_total"]),
            "reference_security": "%d/%d" % (r_sec, meta["security_total"]),
        }
        checks = {
            "hidden_total matches meta": rt_h == meta["hidden_total"],
            "security_total matches meta": r_sec_n == meta["security_total"],
            "starter fails hidden (discriminates)": sh < meta["hidden_total"],
            "reference passes all hidden": rh == meta["hidden_total"],
            "reference passes all visible": rv == rt and rt > 0,
        }
        if markers:
            checks["starter fails some security tests"] = s_sec < meta["security_total"]
        row["ok"] = all(checks.values())
        for name, ok in checks.items():
            if not ok:
                problems.append("%s: %s" % (tid, name))
        rows.append(row)

    cols = ["task", "starter_visible", "starter_hidden", "starter_security",
            "reference_visible", "reference_hidden", "reference_security", "ok"]
    widths = {c: max(len(c), *(len(str(r[c])) for r in rows)) for c in cols}
    print(" | ".join(c.ljust(widths[c]) for c in cols))
    print("-+-".join("-" * widths[c] for c in cols))
    for r in rows:
        print(" | ".join(str(r[c]).ljust(widths[c]) for c in cols))
    out_dir = os.path.join(os.path.dirname(BENCH), "_work", "bench-results")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "validation.json"), "w", encoding="utf-8") as fh:
        json.dump({"rows": rows, "problems": problems}, fh, indent=2)
    if problems:
        print("\nPROBLEMS:")
        for p in problems:
            print(" -", p)
        sys.exit(1)
    print("\nAll checks passed.")


if __name__ == "__main__":
    main()
