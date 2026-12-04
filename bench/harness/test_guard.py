"""Offline tests for the repo-write guard (S1-5b-2): snapshot, diff and the batch stop.

    python -m unittest test_guard        (run from bench/harness)

Uses a throwaway git repository under a temp directory; the real repository is never touched.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import report  # noqa: E402
import run  # noqa: E402


def git(repo, *args):
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                   check=True, capture_output=True)


class GuardBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bench_test_guard_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, "src"))
        git(self.repo, "init", "-q")
        self.write("tracked.txt", "one\n")
        self.write("src/app.py", "x = 1\n")
        self.write(".gitignore", "_work/\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "init")

    def write(self, rel, text):
        path = os.path.join(self.repo, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)

    def snap(self):
        return run.repo_snapshot(self.repo)


class SnapshotTests(GuardBase):
    def test_clean_repo_has_an_empty_snapshot(self):
        self.assertEqual(self.snap(), {})

    def test_ignored_paths_are_not_listed(self):
        self.write("_work/tmp/bench/run1/file.txt", "ws\n")
        self.assertEqual(self.snap(), {})

    def test_untracked_files_are_listed_one_by_one_inside_new_directories(self):
        self.write("newdir/a.txt", "a\n")
        self.write("newdir/b.txt", "b\n")
        self.assertEqual(sorted(self.snap()), ["newdir/a.txt", "newdir/b.txt"])

    def test_new_changed_and_removed_paths_are_detected(self):
        before = self.snap()
        self.write("brand_new.txt", "n\n")
        self.write("tracked.txt", "two\n")
        os.remove(os.path.join(self.repo, "src", "app.py"))
        self.assertEqual(run.snapshot_diff(before, self.snap()), ["brand_new.txt", "src/app.py", "tracked.txt"])

    def test_a_file_that_was_already_dirty_and_changes_again_is_detected(self):
        self.write("tracked.txt", "edited by the user\n")
        before = self.snap()
        self.assertEqual(run.snapshot_diff(before, self.snap()), [])
        self.write("tracked.txt", "edited again, still shows as M\n")
        self.assertEqual(run.snapshot_diff(before, self.snap()), ["tracked.txt"])

    def test_a_dirty_repo_that_stays_the_same_is_not_flagged(self):
        self.write("tracked.txt", "dirty\n")
        self.write("new.txt", "x\n")
        self.assertEqual(run.snapshot_diff(self.snap(), self.snap()), [])

    def test_a_path_that_stops_being_dirty_counts_as_changed(self):
        self.write("tracked.txt", "dirty\n")
        before = self.snap()
        self.write("tracked.txt", "one\n")                 # back to the committed content
        self.assertEqual(run.snapshot_diff(before, self.snap()), ["tracked.txt"])

    def test_not_a_git_repo_raises_instead_of_skipping_the_guard(self):
        with self.assertRaises(RuntimeError):
            run.repo_snapshot(self.tmp)


class BatchGuardTests(GuardBase):
    def setUp(self):
        super().setUp()
        self.results = os.path.join(self.tmp, "results")
        self.quiet = lambda *a, **k: None

    def runner(self, calls, touch_on=(), stop_on=None):
        def fake(cfg, batch_dir, task, condition, rep):
            calls.append((task, condition, rep))
            n = len(calls)
            run_id = "t_%s_%s_r%d_%d" % (task, condition, rep, n)
            if n in touch_on:
                self.write("leak_%d.txt" % n, "written by the run\n")
            self.write("_work/tmp/bench/%s/ws.txt" % run_id, "ignored workspace\n")        # allowed: ignored path
            status = stop_on[1] if stop_on and stop_on[0] == n else "ok"
            result = {"run_id": run_id, "task": task, "condition": condition, "rep": rep, "status": status,
                      "cost_total": 0.1, "hidden_pass": 5, "hidden_total": 5, "security_pass": 0, "loc_added_nontest": 0,
                      "loc_removed_nontest": 0, "loc_added_test": 0, "loc_py_added_nontest": 0, "new_test_files": 0,
                      "visible_status": "pass"}
            with open(os.path.join(batch_dir, run_id + ".json"), "w", encoding="utf-8") as fh:
                json.dump(result, fh)
            if status != "ok":
                raise run.BatchStop(status, run_id)
            return result
        return fake

    def execute(self, calls, **kw):
        cfg = {**run.DEFAULTS, "batch": "t", "results_root": self.results, "tasks": ["T1", "T2", "T3"],
               "conditions": ["none"], "reps": 1, "budget_usd": 100.0, "shuffle_seed": None, "max_runs": None}
        old = run.log
        run.log = self.quiet
        try:
            return run.execute(cfg, runner=self.runner(calls, **kw), version_fn=lambda c: "v",
                               snapshot_fn=lambda: run.repo_snapshot(self.repo))
        finally:
            run.log = old

    def batch_dir(self):
        return os.path.join(self.results, "t")

    def test_a_clean_batch_runs_to_the_end(self):
        calls = []
        record = self.execute(calls)
        self.assertEqual(len(calls), 3)
        self.assertEqual(record["invocations"][-1]["stop_reason"], "completed")

    def test_a_repo_write_marks_the_run_and_stops_the_batch(self):
        calls = []
        record = self.execute(calls, touch_on=(2,))
        inv = record["invocations"][-1]
        self.assertEqual(len(calls), 2)                                           # run 3 never started
        self.assertEqual(inv["stop_reason"], "repo_modified")
        self.assertEqual(inv["repo_modified_paths"], ["leak_2.txt"])
        with open(os.path.join(self.batch_dir(), inv["stopped_run"] + ".json"), encoding="utf-8") as fh:
            marked = json.load(fh)
        self.assertEqual((marked["status"], marked["repo_modified_paths"]), ("repo_modified", ["leak_2.txt"]))
        self.assertTrue(os.path.exists(os.path.join(self.repo, "leak_2.txt")))    # nothing is reverted or deleted
        self.assertEqual(len(run.finished_runs(self.batch_dir())), 1)             # a re-run retries the marked run

    def test_report_excludes_repo_modified_runs_and_lists_the_paths(self):
        self.execute([], touch_on=(1,))
        self.assertEqual(report.load_rows(self.batch_dir()), [])
        listed = report.load_excluded(self.batch_dir())
        self.assertEqual([j["status"] for j in listed], ["repo_modified"])
        self.assertIn("leak_1.txt", report.exclusion_note(listed[0]))

    def test_a_run_that_already_stopped_keeps_its_status_and_gains_the_paths(self):
        calls = []
        record = self.execute(calls, touch_on=(1,), stop_on=(1, "auth_failed"))
        run_id = record["invocations"][-1]["stopped_run"]
        with open(os.path.join(self.batch_dir(), run_id + ".json"), encoding="utf-8") as fh:
            marked = json.load(fh)
        self.assertEqual(marked["status"], "auth_failed")
        self.assertEqual(marked["repo_modified_paths"], ["leak_1.txt"])
        self.assertEqual(record["invocations"][-1]["stop_reason"], "repo_modified")

    def test_a_repo_that_was_dirty_before_the_batch_is_not_a_violation(self):
        self.write("tracked.txt", "user is editing this\n")
        calls = []
        record = self.execute(calls)
        self.assertEqual(record["invocations"][-1]["stop_reason"], "completed")

    def test_editing_an_already_dirty_file_during_a_run_is_a_violation(self):
        self.write("tracked.txt", "user is editing this\n")
        calls = []

        def edit_on_second(cfg, batch_dir, task, condition, rep):
            result = self.runner(calls)(cfg, batch_dir, task, condition, rep)
            if len(calls) == 2:
                self.write("tracked.txt", "a run touched it\n")
            return result
        cfg = {**run.DEFAULTS, "batch": "t", "results_root": self.results, "tasks": ["T1", "T2", "T3"],
               "conditions": ["none"], "reps": 1, "budget_usd": 100.0, "shuffle_seed": None, "max_runs": None}
        old = run.log
        run.log = self.quiet
        try:
            record = run.execute(cfg, runner=edit_on_second, version_fn=lambda c: "v",
                                 snapshot_fn=lambda: run.repo_snapshot(self.repo))
        finally:
            run.log = old
        self.assertEqual(record["invocations"][-1]["repo_modified_paths"], ["tracked.txt"])


if __name__ == "__main__":
    unittest.main()
