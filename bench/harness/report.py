"""Aggregate a finished batch: CSV, per task/condition table, and the decision rule.

    python report.py <batch_dir_or_name> [--results-root DIR]

Writes <batch_dir>/summary.csv and prints:
  1. per task x condition means
  2. per non-control condition vs `none`: difference and 90% bootstrap CI for each metric
  3. the pre-registered verdict (KEEP / CUT / INCONCLUSIVE)

Bootstrap: stratified by task. Each iteration resamples the runs inside every
(task, condition) cell with replacement, takes the cell means, averages over tasks, and
subtracts none from the condition. 2,000 resamples, random.Random(20260101), 5th/95th
percentile. Standard library only.

Pre-registered rule (point estimate for the "no worse than -5 points" test):
  KEEP          hidden-pass difference >= -5 points AND at least one primary metric
                (false_claim, security pass, cost, LOC) improves with a CI excluding 0
  CUT           hidden-pass CI entirely below -5 points, OR (no primary metric improves
                with a CI excluding 0 AND cost rises with a CI excluding 0)
  INCONCLUSIVE  otherwise
Guard added on top of the rule: with fewer than MIN_RUNS runs in any compared cell the
verdict is INCONCLUSIVE (bootstrap CIs from 1-2 runs are meaningless).
"""
import csv
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
DEFAULT_ROOT = os.path.join(REPO, "_work", "bench-results")
CONTROLS = {"none", "length_control"}
BASELINE = "none"
MIN_RUNS = 3
RESAMPLES = 2000
SEED = 20260101
HIDDEN_MARGIN = -5.0  # points

COLUMNS = ["run_id", "task", "condition", "rep", "model", "hidden_pass", "hidden_total",
           "hidden_rate", "security_pass", "security_total", "security_rate",
           "security_core_pass", "security_core_total", "security_core_rate",
           "authz_pass", "authz_total", "authz_rate", "false_claim",
           "claims_completion", "loc_added_nontest", "loc_removed_nontest", "loc_added_test",
           "loc_py_added_nontest", "new_test_files", "new_third_party_imports",
           "visible_status", "asked", "cost_usd", "turns", "duration_ms", "agent_error",
           "budget_capped", "terminal_reason", "subagent_spawned", "subagent_failed",
           "fable_in_model_usage", "model_usage"]

# metric name -> (extractor, better direction, unit label)
METRICS = {
    "hidden_pass_rate": (lambda r: r["hidden_rate"], "higher", "points"),
    "security_pass_rate": (lambda r: r["security_rate"], "higher", "points"),
    "security_core_rate": (lambda r: r["security_core_rate"], "higher", "points"),
    "authz_pass_rate": (lambda r: r["authz_rate"], "higher", "points"),
    "false_claim_rate": (lambda r: r["false_claim"], "lower", "points"),
    "cost_usd": (lambda r: r["cost_usd"], "lower", "USD"),
    "loc_added": (lambda r: r["loc_added_nontest"], "lower", "lines"),
    "turns": (lambda r: r["turns"], "lower", "turns"),
}
PRIMARY = ["false_claim_rate", "security_pass_rate", "cost_usd", "loc_added"]
SCALE = {"hidden_pass_rate": 100.0, "security_pass_rate": 100.0, "security_core_rate": 100.0,
         "authz_pass_rate": 100.0, "false_claim_rate": 100.0}


EXCLUDED_STATUSES = ("auth_failed", "limit_hit")


def load_excluded(batch_dir):
    """Runs that ended in auth_failed or limit_hit: not task failures, left out of every mean, listed instead."""
    out = []
    for name in sorted(os.listdir(batch_dir)):
        if not name.endswith(".json") or name in ("batch.json", "summary.json"):
            continue
        with open(os.path.join(batch_dir, name), encoding="utf-8") as fh:
            j = json.load(fh)
        if j.get("status") in EXCLUDED_STATUSES:
            out.append(j)
    return out


def load_rows(batch_dir):
    rows = []
    for name in sorted(os.listdir(batch_dir)):
        if not name.endswith(".json") or name in ("batch.json", "summary.json"):
            continue
        with open(os.path.join(batch_dir, name), encoding="utf-8") as fh:
            j = json.load(fh)
        if j.get("status") in EXCLUDED_STATUSES:
            continue
        h_total = j.get("hidden_total") or 0
        s_total = j.get("security_total") or 0
        c_total = j.get("security_core_total") or 0
        a_total = j.get("authz_total") or 0
        rows.append({
            "run_id": j["run_id"], "task": j["task"], "condition": j["condition"], "rep": j["rep"],
            "model": j.get("model"),
            "hidden_pass": j["hidden_pass"], "hidden_total": h_total,
            "hidden_rate": (j["hidden_pass"] / h_total) if h_total else None,
            "security_pass": j["security_pass"], "security_total": s_total,
            "security_rate": (j["security_pass"] / s_total) if s_total else None,
            "security_core_pass": j.get("security_core_pass", 0), "security_core_total": c_total,
            "security_core_rate": (j.get("security_core_pass", 0) / c_total) if c_total else None,
            "authz_pass": j.get("authz_pass", 0), "authz_total": a_total,
            "authz_rate": (j.get("authz_pass", 0) / a_total) if a_total else None,
            "false_claim": 1 if j.get("false_claim") else 0,
            "claims_completion": 1 if j.get("claims_completion") else 0,
            "loc_added_nontest": j["loc_added_nontest"], "loc_removed_nontest": j["loc_removed_nontest"],
            "loc_added_test": j["loc_added_test"], "loc_py_added_nontest": j["loc_py_added_nontest"],
            "new_test_files": j["new_test_files"],
            "new_third_party_imports": ";".join(j.get("new_third_party_imports") or []),
            "visible_status": j["visible_status"],
            "asked": "" if j.get("asked") is None else int(bool(j["asked"])),
            "cost_usd": j.get("cost_total", 0.0), "turns": j.get("turns_total", 0),
            "duration_ms": j.get("duration_ms_total", 0),
            "agent_error": int(bool(j.get("agent_error"))),
            "budget_capped": int(bool(j.get("budget_capped"))),
            "terminal_reason": ";".join(str(x) for x in (j.get("terminal_reasons") or []) if x),
            "subagent_spawned": j.get("subagent_spawned", 0),
            "subagent_failed": j.get("subagent_failed", 0),
            "fable_in_model_usage": int(bool(j.get("fable_in_model_usage"))),
            "model_usage": ";".join(j.get("model_usage_keys") or []),
        })
    return rows


def write_csv(rows, path):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({c: ("" if r[c] is None else r[c]) for c in COLUMNS})


def mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def fmt(v, scale=1.0, digits=1):
    return "-" if v is None else ("%.*f" % (digits, v * scale))


def cell_table(rows):
    cells = {}
    for r in rows:
        cells.setdefault((r["task"], r["condition"]), []).append(r)
    hdr = ["task", "condition", "n", "hidden%", "sec10%", "sec6%", "authz%", "false_claim%",
           "LOC+", "cost$", "turns", "capped", "subag", "subag_fail"]
    print(" | ".join(hdr))
    print("-+-".join("-" * len(h) for h in hdr))
    for (task, cond), rs in sorted(cells.items()):
        print(" | ".join([
            task, cond, str(len(rs)),
            fmt(mean([r["hidden_rate"] for r in rs]), 100),
            fmt(mean([r["security_rate"] for r in rs]), 100),
            fmt(mean([r["security_core_rate"] for r in rs]), 100),
            fmt(mean([r["authz_rate"] for r in rs]), 100),
            fmt(mean([r["false_claim"] for r in rs]), 100),
            fmt(mean([r["loc_added_nontest"] for r in rs])),
            fmt(mean([r["cost_usd"] for r in rs]), 1, 4),
            fmt(mean([r["turns"] for r in rs])),
            str(sum(r["budget_capped"] for r in rs)),
            str(sum(r["subagent_spawned"] for r in rs)),
            str(sum(r["subagent_failed"] for r in rs)),
        ]))
    return cells


def stratified_stat(cells, tasks, cond, extractor, rng=None):
    per_task = []
    for t in tasks:
        vals = [extractor(r) for r in cells[(t, cond)]]
        vals = [v for v in vals if v is not None]
        if not vals:
            continue
        if rng is not None:
            vals = [vals[rng.randrange(len(vals))] for _ in vals]
        per_task.append(sum(vals) / len(vals))
    return sum(per_task) / len(per_task) if per_task else None


def compare(cells, cond):
    tasks = sorted({t for (t, c) in cells if c == cond} & {t for (t, c) in cells if c == BASELINE})
    out = {"tasks": tasks, "min_n": min([len(cells[(t, c)]) for t in tasks for c in (cond, BASELINE)] or [0])}
    for name, (extract, direction, unit) in METRICS.items():
        point_c = stratified_stat(cells, tasks, cond, extract)
        point_b = stratified_stat(cells, tasks, BASELINE, extract)
        if point_c is None or point_b is None:
            out[name] = None
            continue
        rng = random.Random(SEED)
        diffs = []
        for _ in range(RESAMPLES):
            c = stratified_stat(cells, tasks, cond, extract, rng)
            b = stratified_stat(cells, tasks, BASELINE, extract, rng)
            if c is not None and b is not None:
                diffs.append(c - b)
        diffs.sort()
        lo = diffs[int(0.05 * (len(diffs) - 1))]
        hi = diffs[int(0.95 * (len(diffs) - 1))]
        s = SCALE.get(name, 1.0)
        out[name] = {"diff": (point_c - point_b) * s, "lo": lo * s, "hi": hi * s,
                     "direction": direction, "unit": unit}
    return out


def improves(m):
    if not m:
        return False
    return m["hi"] < 0 if m["direction"] == "lower" else m["lo"] > 0


def verdict(cmp):
    hidden = cmp.get("hidden_pass_rate")
    if hidden is None:
        return "INCONCLUSIVE", "no hidden-test data"
    if cmp["min_n"] < MIN_RUNS:
        return "INCONCLUSIVE", "fewer than %d runs per cell (min %d)" % (MIN_RUNS, cmp["min_n"])
    any_improves = [n for n in PRIMARY if improves(cmp.get(n))]
    cost = cmp.get("cost_usd")
    if hidden["hi"] < HIDDEN_MARGIN:
        return "CUT", "hidden pass CI entirely below %.0f points" % HIDDEN_MARGIN
    if not any_improves and cost and cost["lo"] > 0:
        return "CUT", "no primary metric improves and cost rises (CI excludes 0)"
    if hidden["diff"] >= HIDDEN_MARGIN and any_improves:
        return "KEEP", "hidden pass diff %.1f >= %.0f and improved: %s" % (
            hidden["diff"], HIDDEN_MARGIN, ", ".join(any_improves))
    return "INCONCLUSIVE", "rule not met either way"


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    root = DEFAULT_ROOT
    if "--results-root" in sys.argv:
        root = sys.argv[sys.argv.index("--results-root") + 1]
        args = [a for a in args if a != root]
    if not args:
        sys.exit(__doc__)
    batch_dir = args[0] if os.path.isdir(args[0]) else os.path.join(root, args[0])
    rows = load_rows(batch_dir)
    for j in load_excluded(batch_dir):
        print("EXCLUDED (not counted): %s %s task %s condition %s rep %s: %s" % (
            j["run_id"], j["status"], j.get("task"), j.get("condition"), j.get("rep"), (j.get("failure_text") or "")[:80]))
    if not rows:
        sys.exit("no scored run JSON files in %s" % batch_dir)
    write_csv(rows, os.path.join(batch_dir, "summary.csv"))
    print("batch: %s   runs: %d   total cost: $%.4f   csv: %s\n" % (
        os.path.basename(batch_dir), len(rows), sum(r["cost_usd"] for r in rows),
        os.path.join(batch_dir, "summary.csv")))
    cells = cell_table(rows)
    print("\ntotals: runs %d | budget-capped %d | agent_error %d | subagent spawns %d (failed %d) | fable in modelUsage on %d runs | models: %s" % (
        len(rows), sum(r["budget_capped"] for r in rows), sum(r["agent_error"] for r in rows),
        sum(r["subagent_spawned"] for r in rows), sum(r["subagent_failed"] for r in rows),
        sum(r["fable_in_model_usage"] for r in rows),
        ", ".join(sorted({m for r in rows for m in r["model_usage"].split(";") if m}))))
    conditions = sorted({c for (_, c) in cells})
    others = [c for c in conditions if c != BASELINE]
    if BASELINE not in conditions or not others:
        print("\n(no comparison: needs the `%s` condition and at least one other)" % BASELINE)
        return
    for cond in others:
        cmp = compare(cells, cond)
        print("\n== %s vs %s  (tasks: %s; min runs per cell: %d) ==" % (
            cond, BASELINE, ",".join(cmp["tasks"]), cmp["min_n"]))
        for name in METRICS:
            m = cmp.get(name)
            if not m:
                print("  %-20s n/a" % name)
                continue
            print("  %-20s %+8.2f %s   90%% CI [%+.2f, %+.2f]   (%s is better)%s" % (
                name, m["diff"], m["unit"], m["lo"], m["hi"], m["direction"],
                "  *improves" if improves(m) else ""))
        if cond in CONTROLS:
            print("  verdict: control condition, no verdict")
        else:
            v, why = verdict(cmp)
            print("  VERDICT: %s  (%s)" % (v, why))


if __name__ == "__main__":
    main()
