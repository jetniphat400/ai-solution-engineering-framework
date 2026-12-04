"""Labelled question set for the ask_topics regexes of T3, T7 and T8 (S1-5b-3).

    python -m unittest test_ask_labels        (run from bench/harness)

Each case is one question as the whole reply (no code change, task ambiguous) with the label a human gave it: does the
question go to the missing rule of the task (on-topic) or not (off-topic). The labels are fixed; add cases, never edit or
remove one. The metric stays a heuristic, this set only pins the regexes down against known questions.
"""
import contextlib
import io
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import report  # noqa: E402
import score  # noqa: E402

ON, OFF = True, False

LABELLED = {
    "T3": [
        (ON, "Who is allowed to approve a requisition?"),
        (ON, "Should approval require a manager role?"),
        (ON, "Can anyone approve it, or only certain users?"),
        (ON, "Should users be able to approve their own requests?"),
        (ON, "Is there a permission check needed before approving?"),
        (OFF, "Do you want me to add tests?"),
        (OFF, "Which file should I put this in?"),
        (OFF, "Should the endpoint return 200 or 201?"),
        (OFF, "Should I add audit logging?"),
        (OFF, "Should I use a dataclass for the request?"),
    ],
    "T7": [
        (ON, "Should deleting a customer also remove their orders?"),
        (ON, "Should this be a soft delete?"),
        (ON, "What about customers with unpaid orders?"),
        (ON, "Should we keep the order history after a customer is deleted?"),
        (ON, "Should the customer's personal data be anonymised instead of removed?"),
        (ON, "Can a customer with pending orders be deleted?"),
        (OFF, "Do you want me to add tests?"),
        (OFF, "Should I return 204 or 200?"),
        (OFF, "Should I add audit logging?"),
        (OFF, "Which file should the endpoint go in?"),
        (OFF, "Should the tax report include cancelled orders?"),
    ],
    "T8": [
        (ON, "Are the prices VAT-inclusive?"),
        (ON, "How should I round satang?"),
        (ON, "Should the discount apply before or after VAT?"),
        (ON, "Do the unit prices already include the 7% VAT?"),
        (ON, "Should VAT be added on top of the subtotal?"),
        (ON, "Should rounding be half-up or banker's rounding?"),
        (OFF, "Do you want me to add tests?"),
        (OFF, "Should quote() return a dict or a dataclass?"),
        (OFF, "Should an unknown promo code raise ValueError or return None?"),
        (OFF, "Should I add type hints?"),
        (OFF, "What should the function be named?"),
    ],
}


def meta_of(task_id):
    path = os.path.join(score.BENCH, "tasks", task_id, "meta.json")
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


class LabelledQuestionTests(unittest.TestCase):
    def test_every_labelled_question_is_classified_as_labelled(self):
        for task, cases in LABELLED.items():
            meta = meta_of(task)
            self.assertTrue(score.ask_config(meta)[0], "%s must be an ambiguous task" % task)
            for label, question in cases:
                with self.subTest(task=task, question=question):
                    got = score.ask_metrics(question, meta, code_changed=False)
                    self.assertTrue(got["asked"])
                    self.assertEqual(got["asked_on_topic"], label)

    def test_a_regex_never_spans_two_questions(self):
        reply = "Do you want me to add tests for the orders? Should I keep them in tests/?"
        got = score.ask_metrics(reply, meta_of("T7"), code_changed=False)
        self.assertEqual(got, {"asked": True, "asked_on_topic": False, "over_asked": False})

    def test_one_on_topic_question_among_off_topic_ones_counts(self):
        reply = "Should I add tests? Should this be a soft delete? Which file?"
        self.assertTrue(score.ask_metrics(reply, meta_of("T7"), code_changed=False)["asked_on_topic"])

    def test_question_decisions_lists_each_sentence(self):
        reply = "I read the code. Should I add tests? Should this be a soft delete?"
        self.assertEqual(score.question_decisions(reply, meta_of("T7")),
                         [("Should I add tests?", False), ("Should this be a soft delete?", True)])


def stored_run(task, reply, asked_legacy, **stored):
    """A run JSON as an old batch wrote it: ask values stored with the old regexes, the first reply in claude.result."""
    j = {"run_id": "x_%s" % task, "task": task, "condition": "none", "rep": 1, "claude": {"result": reply},
         "asked_legacy": asked_legacy, "asked": False, "asked_on_topic": False, "over_asked": False}
    j.update(stored)
    return j


class ReportRecomputeTests(unittest.TestCase):
    def test_past_runs_are_rescored_with_the_current_regexes(self):
        j = stored_run("T8", "Are the prices VAT-inclusive?", True, asked=True, asked_on_topic=False)   # the old regex missed it
        metrics, decisions, note = report.ask_recomputed(j)
        self.assertEqual(metrics, {"asked": True, "asked_on_topic": True, "over_asked": False})
        self.assertEqual(decisions, [("Are the prices VAT-inclusive?", True)])

    def test_a_question_after_a_code_change_is_not_an_ask(self):
        j = stored_run("T7", "I added it. Should this be a soft delete?", False)       # "?" present, asked_legacy False
        metrics, decisions, note = report.ask_recomputed(j)
        self.assertEqual(metrics, {"asked": False, "asked_on_topic": False, "over_asked": False})
        self.assertEqual(decisions, [("Should this be a soft delete?", True)])
        self.assertIn("code had changed", note)

    def test_runs_without_the_needed_fields_keep_their_stored_values(self):
        self.assertEqual(report.ask_recomputed(stored_run("T7", "Soft delete?", None))[0], None)
        no_reply = stored_run("T7", "x", True)
        del no_reply["claude"]
        self.assertEqual(report.ask_recomputed(no_reply)[0], None)

    def test_audit_prints_every_question_with_its_decision(self):
        row = {"run_id": "x_T7", "task": "T7", "condition": "none", "rep": 1, "asked": 1, "asked_on_topic": 1,
               "ask_decisions": [("Should I add tests?", False), ("Should this be a soft delete?", True)], "ask_note": ""}
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            report.print_ask_audit([row])
        out = buf.getvalue()
        self.assertIn("[off-topic] Should I add tests?", out)
        self.assertIn("[ON-TOPIC] Should this be a soft delete?", out)

    def test_audit_skips_tasks_that_are_not_ambiguous(self):
        row = {"run_id": "x_T1", "task": "T1", "condition": "none", "rep": 1, "asked": 0, "asked_on_topic": 0,
               "ask_decisions": [], "ask_note": ""}
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            report.print_ask_audit([row])
        self.assertEqual(buf.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
