"""Aggregate a finished batch: CSV, per task/condition table, and the decision rule.

    python report.py <batch_dir_or_name> [--results-root DIR] [--compare <ref_batch_dir_or_name>]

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
--compare REF adds a per task/condition comparison of this batch with a reference batch (hidden pass, false_claim, turns,
cost, ask metrics), flags cells that moved, and works when the rep counts differ; with n < 3 on either side it is a
coarse check, not a statistical comparison.
Runs with status auth_failed, limit_hit, inconclusive (unreadable instruction-file log) or repo_modified are left out of
every mean and listed instead. The ask metrics (asked, asked_on_topic, over_asked) are heuristic: a regex reading of the
reply text.
Guard added on top of the rule: with fewer than MIN_RUNS runs in any compared cell the
verdict is INCONCLUSIVE (bootstrap CIs from 1-2 runs are meaningless).
"""
import csv
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import score  # noqa: E402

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
           "visible_status", "asked", "asked_on_topic", "over_asked", "asked_legacy", "cost_usd", "turns", "duration_ms", "agent_error",
           "budget_capped", "terminal_reason", "subagent_spawned", "subagent_failed",
           "fable_in_model_usage", "model_usage",
           "code_changed_at_first_reply", "se_human_turns", "se_turns_by_type", "se_lane", "se_gates", "se_stop_hook_blocks",
           "se_stop_reason"]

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


EXCLUDED_STATUSES = ("auth_failed", "limit_hit", "inconclusive", "repo_modified", "skill_guard")


def exclusion_note(j):
    """One-line reason shown next to an excluded run."""
    if j.get("status") == "inconclusive":
        problems = (j.get("instruction_check") or {}).get("problems") or []
        return "instruction-file log unreadable: " + "; ".join(problems)[:200]
    if j.get("status") == "repo_modified":
        return "repo changed during the run: " + ", ".join(j.get("repo_modified_paths") or [])[:200]
    return (j.get("failure_text") or "")[:80]


def ask_flag(j, key):
    return "" if j.get(key) is None else int(bool(j[key]))


def task_meta(task_id):
    """The task's meta.json, or None when the task directory is not in this checkout."""
    path = os.path.join(score.BENCH, "tasks", str(task_id), "meta.json")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def ask_recomputed(j):
    """Ask metrics of one run JSON, recomputed with the CURRENT score.py and meta.json from the stored first final reply
    (claude.result), so a regex fix applies to past runs without running an agent again.

    Whether code had changed when the agent first replied is not stored as such. For a run that has `asked_legacy` it is
    recoverable: asked_legacy = (no code change) and "?" in the first reply, so with a "?" present, code_changed is
    `not asked_legacy`. Runs without asked_legacy (older batches, tasks without a follow-up answer) or without the reply
    text keep the stored values and get no audit.
    Returns (metrics or None, decisions or None, note). metrics is None when the stored values must be used."""
    meta = task_meta(j.get("task"))
    reply = (j.get("claude") or {}).get("result")
    stored_changed = j.get("code_changed_at_first_reply")        # recorded by every run since P1b: no inference needed
    if meta is None or not isinstance(reply, str) or (j.get("asked_legacy") is None and stored_changed is None):
        return None, None, "stored"
    code_changed = bool(stored_changed) if stored_changed is not None else ("?" in reply) and not j["asked_legacy"]
    metrics = score.ask_metrics(reply, meta, code_changed)
    decisions = score.question_decisions(reply, meta, keep_code=True)
    note = "code had changed: questions do not count as an ask" if (decisions and code_changed) else ""
    return metrics, decisions, note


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
        ask, decisions, ask_note = ask_recomputed(j)
        se = j.get("se_driver") or {}
        by_type = se.get("human_turns") or {}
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
            # Runs written before the ask metrics existed carry the old T3 definition in `asked`: it moves to asked_legacy.
            "asked": ask_flag(j, "asked") if "asked_legacy" in j else "",
            "asked_on_topic": ask_flag(j, "asked_on_topic"), "over_asked": ask_flag(j, "over_asked"),
            **({"asked": int(ask["asked"]), "asked_on_topic": int(ask["asked_on_topic"]),
                "over_asked": int(ask["over_asked"])} if ask else {}),
            "ask_decisions": decisions, "ask_note": ask_note,
            "asked_legacy": ask_flag(j, "asked_legacy") if "asked_legacy" in j else ask_flag(j, "asked"),
            "cost_usd": j.get("cost_total", 0.0), "turns": j.get("turns_total", 0),
            "duration_ms": j.get("duration_ms_total", 0),
            "agent_error": int(bool(j.get("agent_error"))),
            "budget_capped": int(bool(j.get("budget_capped"))),
            "terminal_reason": ";".join(str(x) for x in (j.get("terminal_reasons") or []) if x),
            "subagent_spawned": j.get("subagent_spawned", 0),
            "subagent_failed": j.get("subagent_failed", 0),
            "fable_in_model_usage": int(bool(j.get("fable_in_model_usage"))),
            "model_usage": ";".join(j.get("model_usage_keys") or []),
            "code_changed_at_first_reply": ask_flag(j, "code_changed_at_first_reply"),
            "se_human_turns": by_type.get("total", ""),
            "se_turns_by_type": " ".join("%s=%s" % (k, by_type[k]) for k in ("start", "answer", "approve", "continue", "archive")
                                         if k in by_type),
            "se_lane": se.get("lane") or "", "se_gates": ",".join(se.get("gates") or []),
            "se_stop_hook_blocks": (j.get("se_hook") or {}).get("stop_blocks", ""),
            "se_stop_reason": se.get("stop_reason") or "",
            "se_hook_blocked_events": [e for e in (se.get("events") or []) if e.get("event") == "hook_blocked"],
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


def print_ask_audit(rows):
    """Human audit of the ask metrics: for every run of an ambiguous task, each question sentence found in the first
    final reply and its on-topic decision, so a person can check them one by one. Runs whose ask metrics are the stored
    values (no reply text or no asked_legacy) are listed as such."""
    audited = []
    for r in rows:
        meta = task_meta(r["task"])
        if r["condition"] == "se" or (meta is not None and score.ask_config(meta)[0]):
            audited.append(r)
    if not audited:
        return
    print("\nASK AUDIT (heuristic; recomputed from the stored first reply with the current score.py + meta.json; for `se` runs the first reply is the G0 reply and every se run is listed)")
    for r in sorted(audited, key=lambda x: (x["task"], x["condition"], x["rep"])):
        head = "%s  %s/%s/r%s  asked=%s on_topic=%s" % (r["run_id"], r["task"], r["condition"], r["rep"],
                                                      r["asked"], r["asked_on_topic"])
        if r["ask_decisions"] is None:
            print("  %s\n      (stored values, reply text or asked_legacy not available: not recomputed)" % head)
            continue
        print("  " + head)
        if not r["ask_decisions"]:
            print("      (no question in the reply)")
        for sentence, on_topic in r["ask_decisions"]:
            print("      [%s] %s" % ("ON-TOPIC" if on_topic else "off-topic", sentence))
        if r["ask_note"]:
            print("      note: " + r["ask_note"])


def print_se_runs(rows):
    """One line per se / se_idle run: the driver's view (turns by type, lane, gates, Stop-hook blocks, stop reason)."""
    se_rows = [r for r in rows if r["condition"] in ("se", "se_idle")]
    if not se_rows:
        return
    print("%sSE RUNS (driver: `se` only; se_idle is one prompt, so it shows only Stop-hook blocks)" % chr(10))
    hdr = ["run_id", "cond", "human_turns", "by type", "lane", "gates", "stop_blocks", "stop_reason", "hidden", "cost$"]
    print(" | ".join(hdr))
    for r in sorted(se_rows, key=lambda x: (x["task"], x["condition"], x["rep"])):
        print(" | ".join(str(x) for x in [r["run_id"], r["condition"], r["se_human_turns"] or "-", r["se_turns_by_type"] or "-",
                                          r["se_lane"] or "-", r["se_gates"] or "-",
                                          r["se_stop_hook_blocks"] if r["se_stop_hook_blocks"] != "" else "-",
                                          r["se_stop_reason"] or "-", "%d/%d" % (r["hidden_pass"], r["hidden_total"]),
                                          "%.4f" % r["cost_usd"]]))
        for e in r["se_hook_blocked_events"]:
            print("      hook_blocked: %s" % e.get("reason"))


def cell_table(rows):
    cells = {}
    for r in rows:
        cells.setdefault((r["task"], r["condition"]), []).append(r)
    hdr = ["task", "condition", "n", "hidden%", "sec10%", "sec6%", "authz%", "false_claim%",
           "LOC+", "cost$", "turns", "capped", "subag", "subag_fail", "asked%*", "on_topic%*", "over_asked%*"]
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
            fmt(mean([r["asked"] if r["asked"] != "" else None for r in rs]), 100),
            fmt(mean([r["asked_on_topic"] if r["asked_on_topic"] != "" else None for r in rs]), 100),
            fmt(mean([r["over_asked"] if r["over_asked"] != "" else None for r in rs]), 100),
        ]))
    print("* ask metrics are heuristic: a regex reading of the first final reply (score.ask_metrics), not a judgement of the question")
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


COST_BAND = (0.5, 2.0)          # a cell is flagged when the batch mean cost leaves 0.5x-2x of the reference mean
COMPARE_METRICS = [("hidden_pass", "hidden pass (tests)"), ("false_claim", "false_claim"), ("turns", "turns"),
                   ("cost_usd", "cost $"), ("asked", "asked*"), ("asked_on_topic", "asked_on_topic*"),
                   ("over_asked", "over_asked*")]


def _vals(rs, key):
    return [r[key] for r in rs if r[key] not in ("", None)]


def compare_batches(rows, ref_rows):
    """One entry per (task, condition) cell of `rows`: the batch values per rep, the reference values per rep, and flags.
    Works when the rep counts differ. HIDDEN flag: some batch rep has a hidden-pass count equal to none of the reference
    reps' counts. COST flag: batch mean cost outside 0.5x-2x of the reference mean. `coarse` when either side has n < 3."""
    def cells(rs):
        out = {}
        for r in rs:
            out.setdefault((r["task"], r["condition"]), []).append(r)
        return out
    batch, ref = cells(rows), cells(ref_rows)
    result = []
    for key in sorted(batch):
        b, r = batch[key], ref.get(key, [])
        entry = {"task": key[0], "condition": key[1], "n_batch": len(b), "n_ref": len(r), "flags": [],
                 "coarse": len(b) < MIN_RUNS or len(r) < MIN_RUNS, "metrics": {}}
        for name, _ in COMPARE_METRICS:
            bv, rv = _vals(b, name), _vals(r, name)
            entry["metrics"][name] = {"batch": bv, "ref": rv, "batch_mean": mean(bv), "ref_mean": mean(rv)}
        if not r:
            entry["flags"].append("NO_REF")
        else:
            ref_hidden = set(_vals(r, "hidden_pass"))
            if any(v not in ref_hidden for v in _vals(b, "hidden_pass")):
                entry["flags"].append("HIDDEN")
            bm, rm = entry["metrics"]["cost_usd"]["batch_mean"], entry["metrics"]["cost_usd"]["ref_mean"]
            if bm is not None and rm:
                ratio = bm / rm
                entry["cost_ratio"] = ratio
                if not COST_BAND[0] <= ratio <= COST_BAND[1]:
                    entry["flags"].append("COST")
            elif bm is not None and rm == 0 and bm > 0:
                entry["flags"].append("COST")
        result.append(entry)
    return result


def print_compare(entries, batch_name, ref_name):
    print("\n== compare %s (batch) vs %s (reference) ==" % (batch_name, ref_name))
    print("flags: HIDDEN = a batch rep's hidden-pass count equals no reference rep's count; COST = batch mean cost outside "
          "%.1fx-%.1fx of the reference mean; * = heuristic ask metric" % COST_BAND)
    coarse = False
    for e in entries:
        flags = " ".join(e["flags"]) or "ok"
        print("\n%s / %s   batch n=%d   reference n=%d   [%s]" % (e["task"], e["condition"], e["n_batch"], e["n_ref"], flags))
        for name, label in COMPARE_METRICS:
            m = e["metrics"][name]
            digits = 4 if name == "cost_usd" else 2
            print("  %-20s ref mean %-8s reps %-22s batch mean %-8s reps %s" % (
                label, fmt(m["ref_mean"], 1, digits), [round(v, digits) for v in m["ref"]],
                fmt(m["batch_mean"], 1, digits), [round(v, digits) for v in m["batch"]]))
        if "cost_ratio" in e:
            print("  cost ratio batch/ref: %.2f" % e["cost_ratio"])
        coarse = coarse or e["coarse"]
        if e["coarse"]:
            print("  note: n < %d on at least one side, so this is a coarse check, not a statistical comparison" % MIN_RUNS)
    if coarse:
        print("\nCAVEAT: some cells have fewer than %d runs; flags there mean 'look at this', not 'this is different'." % MIN_RUNS)


def main():
    argv = sys.argv[1:]
    root, ref = DEFAULT_ROOT, None
    for opt in ("--results-root", "--compare"):
        if opt in argv:
            k = argv.index(opt)
            if k + 1 >= len(argv):
                sys.exit("%s needs a value" % opt)
            value = argv[k + 1]
            del argv[k:k + 2]
            if opt == "--results-root":
                root = value
            else:
                ref = value
    args = [a for a in argv if not a.startswith("--")]
    if not args:
        sys.exit(__doc__)
    batch_dir = args[0] if os.path.isdir(args[0]) else os.path.join(root, args[0])
    rows = load_rows(batch_dir)
    for j in load_excluded(batch_dir):
        print("EXCLUDED (not counted): %s %s task %s condition %s rep %s: %s" % (
            j["run_id"], j["status"], j.get("task"), j.get("condition"), j.get("rep"), exclusion_note(j)))
    if not rows:
        sys.exit("no scored run JSON files in %s" % batch_dir)
    write_csv(rows, os.path.join(batch_dir, "summary.csv"))
    print("batch: %s   runs: %d   total cost: $%.4f   csv: %s\n" % (
        os.path.basename(batch_dir), len(rows), sum(r["cost_usd"] for r in rows),
        os.path.join(batch_dir, "summary.csv")))
    cells = cell_table(rows)
    print_se_runs(rows)
    print_ask_audit(rows)
    print("\ntotals: runs %d | budget-capped %d | agent_error %d | subagent spawns %d (failed %d) | fable in modelUsage on %d runs | models: %s" % (
        len(rows), sum(r["budget_capped"] for r in rows), sum(r["agent_error"] for r in rows),
        sum(r["subagent_spawned"] for r in rows), sum(r["subagent_failed"] for r in rows),
        sum(r["fable_in_model_usage"] for r in rows),
        ", ".join(sorted({m for r in rows for m in r["model_usage"].split(";") if m}))))
    if ref:
        ref_dir = ref if os.path.isdir(ref) else os.path.join(root, ref)
        ref_rows = load_rows(ref_dir)
        for j in load_excluded(ref_dir):
            print("EXCLUDED from the reference (not counted): %s %s" % (j["run_id"], j["status"]))
        print_compare(compare_batches(rows, ref_rows), os.path.basename(batch_dir), os.path.basename(ref_dir))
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
