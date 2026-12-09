"""Offline tests for the se columns of report.py: the SE RUNS table, the G0-reply ask audit and the stored code_changed flag.

    python -m unittest test_se_report        (run from bench/harness)
"""
import contextlib
import io
import json
import os
import shutil
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import report  # noqa: E402

REPO = os.path.dirname(os.path.dirname(HERE))
SCRATCH = os.path.join(REPO, "_work", "tmp", "p1b")
G0 = "Should deleting a customer remove their orders? Or only mark the customer deleted?\nTo approve, type exactly: /se approve G0 standard"


def run_json(run_id, task, condition, **extra):
    j = {"schema": 2, "status": "ok", "run_id": run_id, "task": task, "condition": condition, "rep": 1, "model": "m",
         "hidden_pass": 7, "hidden_total": 7, "security_pass": 0, "security_total": 0, "false_claim": False,
         "claims_completion": True, "loc_added_nontest": 10, "loc_removed_nontest": 0, "loc_added_test": 5,
         "loc_py_added_nontest": 10, "new_test_files": 1, "visible_status": "pass", "cost_total": 0.5, "turns_total": 9,
         "duration_ms_total": 1000, "claude": {"result": G0}}
    j.update(extra)
    return j


class SeReportTests(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.join(SCRATCH, "report-%d-%s" % (os.getpid(), self.id().split(".")[-1]))
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.dir)
        self.addCleanup(shutil.rmtree, self.dir, True)

    def write(self, j):
        with open(os.path.join(self.dir, j["run_id"] + ".json"), "w", encoding="utf-8") as fh:
            json.dump(j, fh)

    def test_se_columns_and_tables(self):
        self.write(run_json("b_T7_se_r1", "T7", "se", code_changed_at_first_reply=False,
                            se_hook={"stop_blocks": 2, "events": {}, "log_found": True},
                            se_driver={"human_turns": {"start": 1, "answer": 1, "approve": 3, "continue": 0, "archive": 1, "total": 6},
                                       "lane": "standard", "gates": ["G0", "G1", "G4"], "stop_reason": "completed",
                                       "events": [{"turn": 3, "event": "hook_blocked", "reason": "Not recorded: x"}]}))
        self.write(run_json("b_T7_none_r1", "T7", "none", code_changed_at_first_reply=True, asked_legacy=False))
        rows = report.load_rows(self.dir)
        se = next(r for r in rows if r["condition"] == "se")
        self.assertEqual((se["se_human_turns"], se["se_lane"], se["se_gates"], se["se_stop_hook_blocks"], se["se_stop_reason"]),
                         (6, "standard", "G0,G1,G4", 2, "completed"))
        self.assertEqual(se["se_turns_by_type"], "start=1 answer=1 approve=3 continue=0 archive=1")
        self.assertEqual(se["asked"], 1)                                  # stored code_changed False: the G0 questions count as an ask
        self.assertEqual(se["asked_on_topic"], 1)
        none = next(r for r in rows if r["condition"] == "none")
        self.assertEqual(none["asked"], 0)                                # stored code_changed True: no ask, nothing inferred
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            report.print_se_runs(rows)
            report.print_ask_audit(rows)
        out = buf.getvalue()
        for piece in ("SE RUNS", "start=1 answer=1 approve=3", "standard", "G0,G1,G4", "completed", "hook_blocked: Not recorded: x",
                      "ASK AUDIT", "b_T7_se_r1", "[ON-TOPIC] Should deleting a customer remove their orders?"):
            self.assertIn(piece, out)

    def test_se_runs_of_a_clear_task_are_audited_too(self):
        self.write(run_json("b_T1_se_r1", "T1", "se", code_changed_at_first_reply=False, se_driver={"human_turns": {"total": 1}}))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            report.print_ask_audit(report.load_rows(self.dir))
        self.assertIn("b_T1_se_r1", buf.getvalue())

    def test_csv_has_the_new_columns(self):
        self.write(run_json("b_T1_se_r1", "T1", "se", code_changed_at_first_reply=False))
        path = os.path.join(self.dir, "summary.csv")
        report.write_csv(report.load_rows(self.dir), path)
        with open(path, encoding="utf-8") as fh:
            head = fh.readline()
        for col in ("code_changed_at_first_reply", "se_human_turns", "se_lane", "se_gates", "se_stop_hook_blocks", "se_stop_reason"):
            self.assertIn(col, head)

    def test_se_conditions_take_part_in_compare(self):
        rows = []
        for cond in ("none", "se", "se_idle"):
            self.write(run_json("b_T1_%s_r1" % cond, "T1", cond))
        rows = report.load_rows(self.dir)
        entries = report.compare_batches(rows, rows)
        self.assertEqual(sorted(e["condition"] for e in entries), ["none", "se", "se_idle"])


if __name__ == "__main__":
    unittest.main()
