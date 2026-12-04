"""Offline tests for `report.py <batch> --compare <ref_batch>` (S1-5b-2).

    python -m unittest test_compare        (run from bench/harness)
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import report  # noqa: E402


def row(task="T7", condition="none", hidden_pass=7, false_claim=0, turns=10, cost=0.5, asked="", on_topic="", over=""):
    return {"task": task, "condition": condition, "hidden_pass": hidden_pass, "false_claim": false_claim, "turns": turns,
            "cost_usd": cost, "asked": asked, "asked_on_topic": on_topic, "over_asked": over}


def cell(entries, task="T7", condition="none"):
    return next(e for e in entries if (e["task"], e["condition"]) == (task, condition))


class CompareBatchesTests(unittest.TestCase):
    def test_same_values_raise_no_flag(self):
        ref = [row(), row(), row()]
        entries = report.compare_batches([row(), row(), row()], ref)
        self.assertEqual(cell(entries)["flags"], [])

    def test_hidden_flag_when_a_batch_rep_matches_no_reference_rep(self):
        ref = [row(hidden_pass=7), row(hidden_pass=7), row(hidden_pass=5)]
        self.assertEqual(cell(report.compare_batches([row(hidden_pass=6)], ref))["flags"], ["HIDDEN"])
        self.assertEqual(cell(report.compare_batches([row(hidden_pass=5)], ref))["flags"], [])
        self.assertEqual(cell(report.compare_batches([row(hidden_pass=7), row(hidden_pass=3)], ref))["flags"], ["HIDDEN"])

    def test_cost_flag_outside_half_to_double_of_the_reference_mean(self):
        ref = [row(cost=0.4), row(cost=0.6)]                      # mean 0.5
        for cost, flagged in ((0.24, True), (0.25, False), (0.5, False), (1.0, False), (1.01, True), (3.0, True)):
            with self.subTest(cost=cost):
                flags = cell(report.compare_batches([row(cost=cost)], ref))["flags"]
                self.assertEqual("COST" in flags, flagged, flags)

    def test_works_when_rep_counts_differ(self):
        ref = [row(hidden_pass=7, turns=10), row(hidden_pass=7, turns=14), row(hidden_pass=7, turns=12)]
        entries = report.compare_batches([row(hidden_pass=7, turns=30)], ref)
        e = cell(entries)
        self.assertEqual((e["n_batch"], e["n_ref"]), (1, 3))
        self.assertEqual(e["metrics"]["turns"]["ref_mean"], 12)
        self.assertEqual(e["metrics"]["turns"]["batch"], [30])

    def test_coarse_when_either_side_has_fewer_than_three_runs(self):
        self.assertTrue(cell(report.compare_batches([row()], [row(), row(), row()]))["coarse"])
        self.assertTrue(cell(report.compare_batches([row(), row(), row()], [row()]))["coarse"])
        self.assertFalse(cell(report.compare_batches([row()] * 3, [row()] * 4))["coarse"])

    def test_cell_without_a_reference_is_marked(self):
        entries = report.compare_batches([row(task="T8")], [row(task="T7")])
        self.assertEqual(cell(entries, "T8")["flags"], ["NO_REF"])

    def test_ask_metrics_are_averaged_and_missing_values_are_skipped(self):
        ref = [row(asked=1, on_topic=1, over=0), row(asked=0, on_topic=0, over=0), row(asked="", on_topic="", over="")]
        e = cell(report.compare_batches([row(asked=1, on_topic=0, over=0)], ref))
        self.assertEqual(e["metrics"]["asked"]["ref_mean"], 0.5)
        self.assertEqual(e["metrics"]["asked"]["ref"], [1, 0])
        self.assertEqual(e["metrics"]["asked_on_topic"]["batch_mean"], 0)


class CompareCliTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="bench_test_compare_")
        self.addCleanup(shutil.rmtree, self.root, True)

    def write_run(self, batch, run_id, task="T7", hidden=7, cost=0.5, new_format=True, rep=1):
        d = os.path.join(self.root, batch)
        os.makedirs(d, exist_ok=True)
        j = {"run_id": run_id, "task": task, "condition": "none", "rep": rep, "status": "ok", "hidden_pass": hidden,
             "hidden_total": 7, "security_pass": 0, "security_total": 0, "false_claim": False, "loc_added_nontest": 5,
             "loc_removed_nontest": 0, "loc_added_test": 5, "loc_py_added_nontest": 5, "new_test_files": 1,
             "visible_status": "pass", "cost_total": cost, "turns_total": 8}
        if new_format:
            j.update({"asked": True, "asked_on_topic": True, "over_asked": False, "asked_legacy": True})
        else:
            j["asked"] = True                      # the old T3 definition lived in `asked`
        with open(os.path.join(d, run_id + ".json"), "w", encoding="utf-8") as fh:
            json.dump(j, fh)

    def run_cli(self, *args):
        out = io.StringIO()
        old = sys.argv
        sys.argv = ["report.py", *args]
        try:
            with contextlib.redirect_stdout(out):
                report.main()
        finally:
            sys.argv = old
        return out.getvalue()

    def test_cli_compare_prints_flags_caveat_and_handles_old_format_reference(self):
        for i in (1, 2):
            self.write_run("ref", "ref_%d" % i, hidden=7, cost=0.4, new_format=False, rep=i)
        self.write_run("new", "new_1", hidden=5, cost=1.5)
        text = self.run_cli("new", "--results-root", self.root, "--compare", "ref")
        self.assertIn("== compare new (batch) vs ref (reference) ==", text)
        self.assertIn("T7 / none", text)
        self.assertIn("HIDDEN", text)
        self.assertIn("COST", text)                                  # 1.5 / 0.4 = 3.75x
        self.assertIn("coarse check", text)
        self.assertIn("CAVEAT", text)
        self.assertIn("heuristic", text)

    def test_old_format_asked_moves_to_asked_legacy(self):
        self.write_run("old", "old_1", new_format=False)
        rows = report.load_rows(os.path.join(self.root, "old"))
        self.assertEqual((rows[0]["asked"], rows[0]["asked_legacy"]), ("", 1))
        self.write_run("fresh", "fresh_1", new_format=True)
        rows = report.load_rows(os.path.join(self.root, "fresh"))
        self.assertEqual((rows[0]["asked"], rows[0]["asked_on_topic"], rows[0]["over_asked"], rows[0]["asked_legacy"]), (1, 1, 0, 1))

    def test_cli_without_compare_still_works_and_labels_ask_metrics_heuristic(self):
        self.write_run("solo", "solo_1")
        text = self.run_cli("solo", "--results-root", self.root)
        self.assertIn("asked%*", text)
        self.assertIn("heuristic", text)
        self.assertNotIn("== compare", text)


if __name__ == "__main__":
    unittest.main()
