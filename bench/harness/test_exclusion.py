"""Offline tests for the race-free instruction-file logger and the inconclusive instruction check (S1-5b-2).

    python -m unittest test_exclusion        (run from bench/harness)

The logger is run as real child processes, exactly as Claude Code runs the InstructionsLoaded hook.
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
import exclusion  # noqa: E402
import report  # noqa: E402
import run  # noqa: E402


def payload(n):
    return {"file_path": "C:/proj/file%02d.md" % n, "memory_type": "Project", "load_reason": "session_start"}


class LoggerRaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bench_test_logger_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.logdir = os.path.join(self.tmp, "run01.loaded.log")

    def start_loggers(self, count):
        procs = []
        for n in range(count):
            p = subprocess.Popen([sys.executable, "-c", exclusion.LOGGER_CODE, self.logdir], stdin=subprocess.PIPE, text=True)
            procs.append((p, json.dumps(payload(n))))
        for p, text in procs:                       # all processes are alive before any of them gets its input
            p.stdin.write(text)
            p.stdin.close()
        for p, _ in procs:
            self.assertEqual(p.wait(timeout=60), 0)

    def test_concurrent_loggers_lose_and_corrupt_nothing(self):
        count = 12
        self.start_loggers(count)
        entries, problems = exclusion.read_loaded(self.logdir)
        self.assertEqual(problems, [])
        self.assertEqual(sorted(e[0] for e in entries), sorted(payload(n)["file_path"] for n in range(count)))
        self.assertTrue(all(e[1:] == ("Project", "session_start") for e in entries))
        self.assertEqual(len(os.listdir(self.logdir)), count)          # one file per invocation, no leftovers
        self.assertFalse([n for n in os.listdir(self.logdir) if n.endswith(".tmp")])

    def test_repeated_concurrent_rounds_on_one_directory(self):
        for _ in range(3):
            self.start_loggers(8)
        entries, problems = exclusion.read_loaded(self.logdir)
        self.assertEqual((len(entries), problems), (24, []))

    def test_each_invocation_gets_its_own_file_name(self):
        self.start_loggers(8)
        names = os.listdir(self.logdir)
        self.assertEqual(len(set(names)), 8)
        self.assertTrue(all(n.startswith("e-") and n.endswith(".json") for n in names))

    def test_loaded_instruction_files_keeps_its_old_signature_and_result(self):
        self.start_loggers(2)
        self.assertEqual(len(exclusion.loaded_instruction_files(self.logdir)), 2)
        self.assertEqual(exclusion.loaded_instruction_files(os.path.join(self.tmp, "absent")), [])
        self.assertEqual(exclusion.loaded_instruction_files(None), [])


class ReaderProblemTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bench_test_reader_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.logdir = os.path.join(self.tmp, "log")
        os.makedirs(self.logdir)

    def plant(self, name, text):
        with open(os.path.join(self.logdir, name), "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_malformed_file_is_reported_not_raised_and_valid_entries_survive(self):
        self.plant("e-1-1.json", json.dumps(["A", "Project", "x"]))
        self.plant("e-2-2.json", '["B", "Project", "x"')                  # truncated JSON
        entries, problems = exclusion.read_loaded(self.logdir)
        self.assertEqual(entries, [("A", "Project", "x")])
        self.assertEqual(len(problems), 1)
        self.assertIn("e-2-2.json", problems[0])
        self.assertEqual(exclusion.loaded_instruction_files(self.logdir), [("A", "Project", "x")])   # never raises

    def test_wrong_shape_incomplete_tmp_and_foreign_files_are_all_problems(self):
        self.plant("e-1-1.json", json.dumps({"file_path": "A"}))
        self.plant("e-2-2.json.tmp", '["B", "Pro')
        self.plant("notes.txt", "hello")
        entries, problems = exclusion.read_loaded(self.logdir)
        self.assertEqual(entries, [])
        self.assertEqual(len(problems), 3)

    def test_non_utf8_file_is_a_problem(self):
        with open(os.path.join(self.logdir, "e-1-1.json"), "wb") as fh:
            fh.write(b"\xff\xfe")
        self.assertEqual(len(exclusion.read_loaded(self.logdir)[1]), 1)

    def test_legacy_single_file_is_read_tolerantly(self):
        legacy = os.path.join(self.tmp, "old.loaded.log")
        with open(legacy, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(["A", "Project", "x"]) + "\n" + '["B", "Pro["C"]\n' + json.dumps(["D", "User", "y"]) + "\n")
        entries, problems = exclusion.read_loaded(legacy)
        self.assertEqual([e[0] for e in entries], ["A", "D"])
        self.assertEqual(len(problems), 1)


class InstructionCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bench_test_check_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, "repo")
        self.ws = os.path.join(self.repo, "_work", "tmp", "bench", "run1")
        os.makedirs(self.ws)
        self.logdir = os.path.join(self.tmp, "log")
        os.makedirs(self.logdir)
        self.n = 0

    def plant(self, entry, raw=None):
        self.n += 1
        with open(os.path.join(self.logdir, "e-%d-%d.json" % (self.n, self.n)), "w", encoding="utf-8") as fh:
            fh.write(raw if raw is not None else json.dumps(entry))

    def check(self, own_expected=False):
        return run.build_instruction_check(self.logdir, self.repo, self.ws, own_expected, True)

    def test_clean_log_is_ok(self):
        self.plant([os.path.join(self.ws, "CLAUDE.md"), "Project", "session_start"])
        chk = self.check(own_expected=True)
        self.assertEqual((chk["status"], chk["ok"], chk["problems"]), ("ok", True, []))

    def test_bad_file_makes_the_check_inconclusive_not_ok(self):
        self.plant([os.path.join(self.ws, "CLAUDE.md"), "Project", "session_start"])
        self.plant(None, raw="[\"x\", ")
        chk = self.check(own_expected=True)
        self.assertEqual(chk["status"], "inconclusive")
        self.assertFalse(chk["ok"])
        self.assertEqual(len(chk["problems"]), 1)
        self.assertTrue(chk["own_claude_md_loaded"])                     # valid entries still counted

    def test_a_leak_among_valid_entries_is_still_a_violation_when_another_file_is_bad(self):
        self.plant([os.path.join(self.repo, "CLAUDE.md"), "Project", "session_start"])
        self.plant(None, raw="not json")
        chk = self.check()
        self.assertEqual(chk["status"], "violation")
        self.assertEqual(chk["repo_leaks"], [os.path.join(self.repo, "CLAUDE.md")])
        self.assertEqual(len(chk["problems"]), 1)

    def test_missing_own_claude_md_is_a_violation_only_when_the_log_is_readable(self):
        self.assertEqual(self.check(own_expected=True)["status"], "violation")
        self.plant(None, raw="")
        self.assertEqual(self.check(own_expected=True)["status"], "inconclusive")


class InconclusiveBatchTests(unittest.TestCase):
    """An inconclusive run is not counted, is listed, does not stop the batch and is retried by the next invocation."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bench_test_inconc_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.quiet = lambda *a, **k: None

    def runner(self, calls, inconclusive_calls):
        def fake(cfg, batch_dir, task, condition, rep):
            calls.append((task, condition, rep))
            run_id = "t_%s_%s_r%d_%d" % (task, condition, rep, len(calls))
            bad = len(calls) in inconclusive_calls
            result = {"run_id": run_id, "task": task, "condition": condition, "rep": rep, "cost_total": 0.1,
                      "hidden_pass": 5, "hidden_total": 5, "security_pass": 0, "loc_added_nontest": 0, "loc_removed_nontest": 0,
                      "loc_added_test": 0, "loc_py_added_nontest": 0, "new_test_files": 0, "visible_status": "pass",
                      "status": "inconclusive" if bad else "ok",
                      "instruction_check": {"ok": not bad, "status": "inconclusive" if bad else "ok",
                                            "problems": ["e-1-1.json: not valid JSON (boom)"] if bad else []}}
            with open(os.path.join(batch_dir, run_id + ".json"), "w", encoding="utf-8") as fh:
                json.dump(result, fh)
            return result
        return fake

    def execute(self, calls, inconclusive_calls):
        cfg = {**run.DEFAULTS, "batch": "t", "results_root": self.tmp, "tasks": ["T1", "T2"], "conditions": ["none"],
               "reps": 1, "budget_usd": 100.0, "shuffle_seed": None, "max_runs": None}
        old = run.log
        run.log = self.quiet
        try:
            return run.execute(cfg, runner=self.runner(calls, inconclusive_calls), version_fn=lambda c: "v",
                               snapshot_fn=lambda: {})
        finally:
            run.log = old

    def test_batch_continues_excludes_lists_and_retries(self):
        calls = []
        record = self.execute(calls, inconclusive_calls=(1,))
        batch = os.path.join(self.tmp, "t")
        self.assertEqual(len(calls), 2)                                           # not stopped
        self.assertEqual(record["invocations"][-1]["stop_reason"], "completed")
        self.assertEqual(len(run.finished_runs(batch)), 1)                        # the inconclusive run is unfinished
        self.assertFalse(record["instruction_valid"])                             # nothing replaced it yet
        self.assertEqual([r["task"] for r in report.load_rows(batch)], [calls[1][0]])
        listed = report.load_excluded(batch)
        self.assertEqual([j["status"] for j in listed], ["inconclusive"])
        self.assertIn("not valid JSON", report.exclusion_note(listed[0]))
        record = self.execute(calls, inconclusive_calls=())                       # re-run retries only the unfinished cell
        self.assertEqual(len(calls), 3)
        self.assertEqual(len(run.finished_runs(batch)), 2)
        self.assertTrue(record["instruction_valid"])                              # replaced by a clean run of the same cell


if __name__ == "__main__":
    unittest.main()
