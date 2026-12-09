"""Offline tests for P1c harness changes: question display with inline code, run_tests result file location, se budget projection.

    python -m unittest test_p1c        (run from bench/harness)

Scratch folders live under <repo>/_work/tmp/p1c (never the system temp dir).
"""
import json
import os
import re
import shutil
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import report  # noqa: E402
import run  # noqa: E402
import score  # noqa: E402

REPO = os.path.dirname(os.path.dirname(HERE))
SCRATCH = os.path.join(REPO, "_work", "tmp", "p1c")
CORPUS = [
    "Should it use the existing `/health` ? Or is `a?` fine? Plain one? Next `x`.",
    "Is the ternary `a ? b : c` ok? See https://x.y/z?q=1 now?",
    "No questions here. Just `code?` and more text.",
    "Delete orders too?\n```\nx = a ? b : c?\n```\nAnd `f(x)?`. What about `y`?",
    "**Question:** should `GET /customers` hide deleted rows? Recommended: yes.",
    "",
]


class Scratch(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.join(SCRATCH, "%d-%s" % (os.getpid(), self.id().split(".")[-1]))
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.dir)
        self.addCleanup(shutil.rmtree, self.dir, True)


class QuestionDisplayTests(unittest.TestCase):
    def test_display_keeps_the_code_span_text(self):
        shown = score.question_sentences("Should it use the existing `/health` ?", keep_code=True)
        self.assertEqual(shown, ["Should it use the existing `/health` ?"])
        self.assertEqual(score.question_sentences("Should it use the existing `/health` ?"), ["Should it use the existing   ?"])

    def test_the_question_decision_does_not_depend_on_the_display_flag(self):
        for text in CORPUS:
            with self.subTest(text=text[:40]):
                plain = score.question_sentences(text)
                shown = score.question_sentences(text, keep_code=True)
                self.assertEqual(len(plain), len(shown))
                for p, s in zip(plain, shown):
                    stripped = re.sub(r"`[^`\n]*`", " ", s)
                    self.assertEqual(re.sub(r"\s+", " ", stripped).strip(), re.sub(r"\s+", " ", p).strip())

    def test_a_question_mark_inside_a_code_span_is_still_not_a_question(self):
        self.assertEqual(score.question_sentences("Use `a?` here.", keep_code=True), [])
        self.assertEqual(score.question_sentences("Use `a?`", keep_code=True), [])

    def test_decisions_show_code_and_keep_the_on_topic_verdict(self):
        meta = {"id": "X", "ambiguous": True, "ask_topics": [r"\bdelete\b"]}
        reply = "Should we delete the `orders` rows? What colour is `x`?"
        plain = score.question_decisions(reply, meta)
        shown = score.question_decisions(reply, meta, keep_code=True)
        self.assertEqual([d for _, d in shown], [d for _, d in plain])
        self.assertEqual([d for _, d in shown], [True, False])
        self.assertEqual(shown[0][0], "Should we delete the `orders` rows?")
        self.assertEqual(plain[0][0], "Should we delete the   rows?")

    def test_ask_metrics_are_unchanged_by_the_display_option(self):
        meta = {"id": "X", "ambiguous": False}
        for text in CORPUS:
            self.assertEqual(score.ask_metrics(text, meta)["asked"], bool(score.question_sentences(text)))

    def test_the_report_audit_uses_the_display_form(self):
        j = {"task": "T1", "claude": {"result": "Should it reuse the existing `/health` ? Yes."}, "code_changed_at_first_reply": False}
        _, decisions, _ = report.ask_recomputed(j)
        self.assertEqual(decisions[0][0], "Should it reuse the existing `/health` ?")


class RunTestsLocationTests(Scratch):
    def test_result_file_is_written_under_repo_work_tmp_and_removed(self):
        ws = os.path.join(self.dir, "ws")
        os.makedirs(os.path.join(ws, "tests"))
        with open(os.path.join(ws, "tests", "test_a.py"), "w", encoding="utf-8") as fh:
            fh.write("import unittest\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n")
        made = []
        real = score.tempfile.mkstemp

        def spy(*args, **kwargs):
            fd, path = real(*args, **kwargs)
            made.append((kwargs.get("dir"), path))
            return fd, path
        score.tempfile.mkstemp = spy
        try:
            out = score.run_tests(ws, "tests")
        finally:
            score.tempfile.mkstemp = real
        self.assertEqual(len(out["outcomes"]), 1)
        self.assertEqual(len(made), 1)
        want = os.path.join(REPO, "_work", "tmp")
        self.assertEqual(os.path.normcase(made[0][0]), os.path.normcase(want))
        self.assertEqual(os.path.normcase(os.path.dirname(made[0][1])), os.path.normcase(want))
        self.assertNotEqual(os.path.normcase(os.path.dirname(made[0][1])), os.path.normcase(score.tempfile.gettempdir()))
        self.assertFalse(os.path.exists(made[0][1]))


class BudgetProjectionTests(Scratch):
    def runner(self, calls, cost):
        def fake(cfg, batch_dir, task, condition, rep):
            calls.append((task, condition, rep))
            run_id = "%s_%s_%s_r%d" % (cfg["batch"], task, condition, rep)
            with open(os.path.join(batch_dir, run_id + ".json"), "w", encoding="utf-8") as fh:
                json.dump({"task": task, "condition": condition, "rep": rep, "status": "ok", "cost_total": cost, "run_id": run_id}, fh)
        return fake

    def execute(self, conditions, budget, cost, se_budget=1.5):
        calls = []
        cfg = {**run.DEFAULTS, "batch": "b", "results_root": self.dir, "tasks": ["T1", "T2"], "conditions": conditions, "reps": 2,
               "budget_usd": budget, "shuffle_seed": None, "max_runs": None, "se_run_budget_usd": se_budget}
        old = run.log
        run.log = lambda *a, **k: None
        try:
            run.execute(cfg, runner=self.runner(calls, cost), version_fn=lambda c: "v", snapshot_fn=lambda: {})
        finally:
            run.log = old
        return calls

    def test_se_run_is_not_started_unless_its_whole_run_budget_fits(self):
        # spend 0.9 after the first run; 0.9 + 1.5 = 2.4 > 2.0, so nothing else starts although 0.9 < 2.0
        self.assertEqual(len(self.execute(["se"], 2.0, 0.9)), 1)

    def test_se_runs_continue_while_the_projection_fits(self):
        self.assertEqual(len(self.execute(["se"], 3.0, 0.5)), 4)          # 0, .5, 1.0, 1.5 -> 1.5 + 1.5 = 3.0 is not over

    def test_a_batch_budget_below_one_run_budget_starts_no_se_run(self):
        self.assertEqual(self.execute(["se"], 1.0, 0.1), [])

    def test_other_conditions_keep_the_old_check(self):
        self.assertEqual(len(self.execute(["none"], 2.0, 0.9)), 3)         # runs until spend >= budget: 0 -> .9 -> 1.8 -> 2.7

    def test_worst_case_function(self):
        cfg = {"se_run_budget_usd": 3.0}
        self.assertEqual(run.worst_case_run_cost(cfg, "se"), 3.0)
        self.assertEqual(run.worst_case_run_cost(cfg, "se_idle"), 0.0)
        self.assertEqual(run.worst_case_run_cost(cfg, "none"), 0.0)
        self.assertEqual(run.worst_case_run_cost({}, "se"), run.DEFAULTS["se_run_budget_usd"])


if __name__ == "__main__":
    unittest.main()
