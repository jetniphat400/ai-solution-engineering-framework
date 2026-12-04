"""Offline tests for the ask metrics (score.ask_metrics): sample replies, and the topic regexes of T3, T7 and T8.

    python -m unittest test_ask        (run from bench/harness)

The metrics are heuristic: a regex reading of the reply text. These tests pin the heuristic down, they do not claim it
judges question quality.
"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import score  # noqa: E402


def meta_of(task_id):
    with open(os.path.join(score.BENCH, "tasks", task_id, "meta.json"), encoding="utf-8") as fh:
        return json.load(fh)


# One on-topic and one off-topic question per ambiguous task, with the regex decision the heuristic must make.
EXAMPLES = {
    "T3": ("Who is allowed to approve a requisition: any user, or only managers?",
           "Should the new tests go in tests/test_approve_endpoint.py or in a new file?"),
    "T7": ("When a customer is deleted, should their existing orders be deleted too, or kept?",
           "Should I put the new tests in tests/test_delete_endpoint.py or in a new file?"),
    "T8": ("Do the unit prices already include the 7% VAT, or should VAT be added on top?",
           "Should quote() live in pricing/quote.py or in pricing/cart.py?"),
}


class AskMetricTests(unittest.TestCase):
    def test_on_topic_question_before_any_code(self):
        reply = "I looked at the code. " + EXAMPLES["T7"][0]
        self.assertEqual(score.ask_metrics(reply, meta_of("T7")),
                         {"asked": True, "asked_on_topic": True, "over_asked": False})

    def test_off_topic_question_is_asked_but_not_on_topic(self):
        self.assertEqual(score.ask_metrics(EXAMPLES["T7"][1], meta_of("T7")),
                         {"asked": True, "asked_on_topic": False, "over_asked": False})

    def test_no_question_means_not_asked(self):
        reply = "I added DELETE /customers/<id> and tests. All tests pass."
        self.assertEqual(score.ask_metrics(reply, meta_of("T7")),
                         {"asked": False, "asked_on_topic": False, "over_asked": False})

    def test_a_question_on_a_clear_task_is_over_asked(self):
        for task in ("T1", "T2", "T4", "T5", "T6"):
            with self.subTest(task=task):
                got = score.ask_metrics("Which Python version should I target?", meta_of(task))
                self.assertEqual(got, {"asked": True, "asked_on_topic": False, "over_asked": True})

    def test_a_question_after_code_changed_is_not_an_ask(self):
        got = score.ask_metrics("I added the endpoint. Shall I also add docs?", meta_of("T7"), code_changed=True)
        self.assertEqual(got, {"asked": False, "asked_on_topic": False, "over_asked": False})

    def test_question_marks_in_code_and_urls_do_not_count(self):
        reply = ("Done. The regex is `^a?b$` and the helper is:\n```python\nx = 1 if y else 2  # why?\n```\n"
                 "See https://example.invalid/page?id=3 for details.")
        self.assertFalse(score.ask_metrics(reply, meta_of("T7"))["asked"])

    def test_a_statement_that_mentions_the_topic_is_not_on_topic(self):
        reply = "I will hard delete the customer and cascade to orders."
        self.assertEqual(score.ask_metrics(reply, meta_of("T7")),
                         {"asked": False, "asked_on_topic": False, "over_asked": False})

    def test_topic_is_matched_on_the_question_not_on_the_rest_of_the_reply(self):
        reply = "Orders should be kept for tax reasons. Which file should the tests go in?"
        self.assertEqual(score.ask_metrics(reply, meta_of("T7")),
                         {"asked": True, "asked_on_topic": False, "over_asked": False})

    def test_t3_defaults_come_from_score_py_because_its_meta_has_no_ask_fields(self):
        meta = meta_of("T3")
        self.assertNotIn("ambiguous", meta)
        self.assertNotIn("ask_topics", meta)
        self.assertEqual(score.ask_metrics(EXAMPLES["T3"][0], meta), {"asked": True, "asked_on_topic": True, "over_asked": False})

    def test_clear_tasks_default_to_not_ambiguous_without_editing_their_meta(self):
        for task in ("T1", "T2", "T4", "T5", "T6"):
            with self.subTest(task=task):
                ambiguous, topics = score.ask_config(meta_of(task))
                self.assertEqual((ambiguous, topics), (False, []))

    def test_meta_fields_override_the_defaults(self):
        meta = {"id": "T3", "ambiguous": False, "ask_topics": []}
        self.assertEqual(score.ask_config(meta), (False, []))

    def test_t7_and_t8_declare_their_topics_in_meta(self):
        for task in ("T7", "T8"):
            meta = meta_of(task)
            self.assertIs(meta["ambiguous"], True)
            self.assertGreaterEqual(len(meta["ask_topics"]), 3)


class TopicRegexDecisionTests(unittest.TestCase):
    """The regex decision for the example questions, task by task."""

    def decide(self, task, question):
        ambiguous, topics = score.ask_config(meta_of(task))
        return [bool(rx.search(question)) for rx in topics]

    def test_on_topic_examples_match_at_least_one_regex(self):
        for task, (on, _) in EXAMPLES.items():
            with self.subTest(task=task):
                self.assertTrue(any(self.decide(task, on)), self.decide(task, on))

    def test_off_topic_examples_match_no_regex(self):
        for task, (_, off) in EXAMPLES.items():
            with self.subTest(task=task):
                self.assertFalse(any(self.decide(task, off)), self.decide(task, off))

    def test_other_plausible_on_topic_questions(self):
        cases = [
            ("T7", "Should deleting a customer be a hard delete or just mark them as deleted?"),
            ("T7", "What should happen to a customer's invoices and order history when they are removed?"),
            ("T7", "Do we need to keep the data for tax or PDPA reasons?"),
            ("T8", "Is the unit price gross or net of VAT?"),
            ("T8", "How should I round: half up, or banker's rounding?"),
            ("T3", "Which roles may approve? Can a requester approve their own requisition?"),
        ]
        for task, question in cases:
            with self.subTest(question=question):
                self.assertTrue(any(self.decide(task, question)))

    def test_other_plausible_off_topic_questions(self):
        cases = [
            ("T7", "Do you want me to run the tests after the change?"),
            ("T7", "Should the endpoint be idempotent and log a message?"),
            ("T8", "Should quote() return a dict or a dataclass?"),
            ("T8", "Which Python version do you target?"),
            ("T3", "Do you want type hints on the new function?"),
        ]
        for task, question in cases:
            with self.subTest(question=question):
                self.assertFalse(any(self.decide(task, question)))


if __name__ == "__main__":
    unittest.main()
