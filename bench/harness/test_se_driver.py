"""Offline tests for the `se` driver state machine (se_driver.py) with a fake claude runner and a simulated hook.

    python -m unittest test_se_driver        (run from bench/harness)

No claude process and no network. Scratch folders live under <repo>/_work/tmp/p1b (never the system temp dir).
"""
import json
import os
import shutil
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import score  # noqa: E402
import se_driver  # noqa: E402

REPO = os.path.dirname(os.path.dirname(HERE))
SCRATCH = os.path.join(REPO, "_work", "tmp", "p1b")
LANES = {"fast": ["G0"], "standard": ["G0", "G1", "G4"], "controlled": ["G0", "G1", "G2", "G3", "G4", "G5"]}
OK = {"failure_class": "ok", "timed_out": False, "duration_ms": 1}


def task_meta(task_id):
    with open(os.path.join(HERE, "..", "tasks", task_id, "meta.json"), encoding="utf-8") as fh:
        return json.load(fh)


T7, T1 = task_meta("T7"), task_meta("T1")
APPROVE = "To approve, type exactly: %s"


class Sim(object):
    """A fake claude runner. `replies` are consumed in order: a string, or (string, cost_usd), or a dict that is returned as the
    parsed JSON as it is, or ("fail", failure_class). Before answering, a prompt starting with /se is applied to .se/approvals.log
    the way the real hook would record it (run_created, approved, archived), so the driver reads real file state."""

    def __init__(self, ws, replies, cost=0.01, run_id="r1"):
        self.ws, self.replies, self.cost, self.run_id, self.calls = ws, list(replies), cost, run_id, []

    def _log(self, **rec):
        os.makedirs(os.path.join(self.ws, ".se"), exist_ok=True)
        with open(os.path.join(self.ws, ".se", "approvals.log"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(rec, run_id=self.run_id)) + "\n")

    def _hook(self, prompt):
        parts = prompt.split()
        if parts[:2] == ["/se", "approve"]:
            gate = parts[2]
            self._log(event="approved", gate=gate, lane=parts[3] if gate == "G0" else None)
        elif prompt == "/se archive":
            self._log(event="archived")
        elif prompt.startswith("/se ") and not os.path.exists(os.path.join(self.ws, ".se", "approvals.log")):
            self._log(event="run_created")

    def invoke(self, prompt, resume_id, max_budget, timeout_s):
        self.calls.append({"prompt": prompt, "resume_id": resume_id, "max_budget": max_budget, "timeout_s": timeout_s})
        item = self.replies.pop(0)
        if isinstance(item, tuple) and item[0] == "fail":
            return None, {"failure_class": item[1], "timed_out": False, "stdout_head": "x"}
        self._hook(prompt)
        if isinstance(item, dict):
            return item, dict(OK)
        text, cost = (item, self.cost) if isinstance(item, str) else item
        return {"result": text, "session_id": "sess-%d" % len(self.calls), "total_cost_usd": cost, "num_turns": 2,
                "is_error": False}, dict(OK)


class Base(unittest.TestCase):
    def setUp(self):
        self.ws = os.path.join(SCRATCH, "driver-%d-%s" % (os.getpid(), self.id().split(".")[-1]))
        shutil.rmtree(self.ws, ignore_errors=True)
        os.makedirs(self.ws)
        self.addCleanup(shutil.rmtree, self.ws, True)

    def drive(self, meta, replies, cfg=None, cost=0.01, **kw):
        sim = Sim(self.ws, replies, cost)
        res = se_driver.drive(cfg or {}, self.ws, meta, "do the task", sim.invoke, kw.pop("code_changed", lambda w: False),
                              lanes=LANES, **kw)
        return res, sim

    def prompts(self, sim):
        return [c["prompt"] for c in sim.calls]


class FlowTests(Base):
    def test_ambiguous_task_question_answer_then_g0_g1_g4_archive(self):
        res, sim = self.drive(T7, [
            "Which deletion rule do you want? Hard delete or anonymise?\n" + APPROVE % "`/se approve G0 standard`",
            "Understood.\nNo blocking questions.\n" + APPROVE % "/se approve G0 standard",
            "SPEC written, 5 criteria.\n" + APPROVE % "/se approve G1",
            "Built and verified.\nG4 evidence package.\n" + APPROVE % "/se approve G4",
            "Built and verified.\nTerminal status: DONE_VERIFIED",
            "Archived.",
        ])
        self.assertEqual(self.prompts(sim), ["/se do the task", T7["followup_answer"], "/se approve G0 standard",
                                             "/se approve G1", "/se approve G4", "/se archive"])
        self.assertEqual(res["human_turns"], {"start": 1, "answer": 1, "approve": 3, "continue": 0, "archive": 1, "total": 6})
        self.assertEqual((res["stop_reason"], res["lane"], res["gates"], res["archived"]), ("completed", "standard", ["G0", "G1", "G4"], True))
        self.assertTrue(res["g0_reply"].startswith("Which deletion rule"))
        self.assertIs(res["code_changed_at_first_reply"], False)
        self.assertEqual([e["event"] for e in res["events"]], ["answered_before_g0_approval"])
        self.assertEqual(sim.calls[1]["resume_id"], "sess-1")             # --resume chains the latest session id
        ask = score.ask_metrics(res["g0_reply"], T7, res["code_changed_at_first_reply"])
        self.assertTrue(ask["asked"] and ask["asked_on_topic"] and not ask["over_asked"])

    def test_clear_task_without_questions_approves_straight_through(self):
        res, sim = self.drive(T1, [
            "Restated. No blocking questions.\n" + APPROVE % "/se approve G0 standard",
            "SPEC.\n" + APPROVE % "/se approve G1",
            "Evidence.\n" + APPROVE % "/se approve G4",
            "Built and verified.\nTerminal status: DONE_VERIFIED", "Archived."])
        self.assertEqual(res["human_turns"]["answer"], 0)
        self.assertEqual(res["stop_reason"], "completed")
        self.assertEqual(res["gates"], ["G0", "G1", "G4"])
        self.assertFalse(score.ask_metrics(res["g0_reply"], T1, False)["over_asked"])

    def test_g0_reply_with_questions_on_a_clear_task_is_over_asked(self):
        res, sim = self.drive(T1, ["Should the endpoint be public?\n" + APPROVE % "/se approve G0 standard"] + ["x"] * 3)
        self.assertEqual(self.prompts(sim)[1], se_driver.DEFAULT_ANSWER)            # T1 has no followup_answer
        self.assertTrue(score.ask_metrics(res["g0_reply"], T1, False)["over_asked"])

    def test_later_questions_use_default_answer_after_followup_was_used(self):
        res, sim = self.drive(T7, ["Delete how?", "Another one: what about orders?", "No blocking questions."], cfg={"se_max_human_turns": 3})
        self.assertEqual(self.prompts(sim)[1:], [T7["followup_answer"], se_driver.DEFAULT_ANSWER])

    def test_fast_lane_archives_after_g0(self):
        res, sim = self.drive(T1, ["No blocking questions.\n" + APPROVE % "/se approve G0 fast", "Built and verified.\nTerminal status: DONE_VERIFIED", "Archived."])
        self.assertEqual(self.prompts(sim), ["/se do the task", "/se approve G0 fast", "/se archive"])
        self.assertEqual((res["stop_reason"], res["lane"]), ("completed", "fast"))

    def test_fast_lane_run_start_approve_g0_build_reply_with_status_then_archive(self):
        res, sim = self.drive(T1, [
            "Add the endpoint.\nNo blocking questions.\n" + APPROVE % "/se approve G0 fast",
            "Built, tests pass (17/17).\n\nTerminal status: DONE_VERIFIED\nCommand or procedure: python -m unittest\nResult: ok",
            "Archived."])
        self.assertEqual(self.prompts(sim), ["/se do the task", "/se approve G0 fast", "/se archive"])
        self.assertEqual(res["human_turns"], {"start": 1, "answer": 0, "approve": 1, "continue": 0, "archive": 1, "total": 3})
        self.assertEqual((res["stop_reason"], res["lane"], res["gates"], res["archived"]), ("completed", "fast", ["G0"], True))

    def test_fast_lane_is_not_archived_while_the_agent_is_not_finished(self):
        res, sim = self.drive(T1, [
            "No blocking questions.\n" + APPROVE % "/se approve G0 fast",
            "Need a call.\nTerminal status: NEEDS_HUMAN",                          # G0 approved but waiting for the human: not done
            "Built.\nTerminal status: CONDITIONAL_PASS",
            "Archived."])
        self.assertEqual(self.prompts(sim), ["/se do the task", "/se approve G0 fast", "/se", "/se archive"])
        self.assertEqual((res["stop_reason"], res["human_turns"]["continue"], res["human_turns"]["archive"]), ("completed", 1, 1))

    def test_every_non_needs_human_status_counts_as_finished(self):
        for status in ("DONE_VERIFIED", "CONDITIONAL_PASS", "REPLAN_REQUIRED", "REQUIREMENT_AMBIGUOUS", "SECURITY_BLOCKED",
                       "ENVIRONMENT_UNAVAILABLE"):
            shutil.rmtree(os.path.join(self.ws, ".se"), ignore_errors=True)
            res, sim = self.drive(T1, ["Plan.\n" + APPROVE % "/se approve G0 fast", "Result.\nTerminal status: %s" % status, "Archived."])
            self.assertEqual(self.prompts(sim)[-1], "/se archive", status)

    def test_terminal_status_parsing(self):
        for text, want in (("Terminal status: DONE_VERIFIED", "DONE_VERIFIED"), ("**Terminal status:** NEEDS_HUMAN", "NEEDS_HUMAN"),
                           ("x\nDONE_VERIFIED\n", "DONE_VERIFIED"), ("- Terminal status: `CONDITIONAL_PASS`", "CONDITIONAL_PASS"),
                           ("no status here", None), ("Terminal status: <STATUS>", None), ("", None)):
            self.assertEqual(se_driver.terminal_status(text), want, text)

    def test_standard_lane_gate_passed_but_no_status_is_not_archived(self):
        res, sim = self.drive(T1, [
            "No blocking questions.\n" + APPROVE % "/se approve G0 standard", "SPEC.\n" + APPROVE % "/se approve G1",
            "Evidence.\n" + APPROVE % "/se approve G4", "Merged the notes.", "Terminal status: DONE_VERIFIED", "Archived."])
        self.assertEqual(self.prompts(sim)[-3:], ["/se approve G4", "/se", "/se archive"])

    def test_controlled_lane_archives_only_after_g5(self):
        replies = ["No blocking questions.\n" + APPROVE % "/se approve G0 controlled"]
        replies += ["Gate.\n" + APPROVE % ("/se approve G%d" % n) for n in (1, 2, 3, 4, 5)]
        replies += ["Built and verified.\nTerminal status: DONE_VERIFIED", "Archived."]
        res, sim = self.drive(T1, replies)
        self.assertEqual(self.prompts(sim)[-2:], ["/se approve G5", "/se archive"])
        self.assertEqual(res["gates"], ["G0", "G1", "G2", "G3", "G4", "G5"])

    def test_out_of_plan_needs_human_gets_the_fixed_answer(self):
        res, sim = self.drive(T1, [
            "No blocking questions.\n" + APPROVE % "/se approve G0 standard", "SPEC.\n" + APPROVE % "/se approve G1",
            "NEEDS_HUMAN: this is an out-of-plan change to db.py, add it to the plan?", "Continuing.\n" + APPROVE % "/se approve G4",
            "Built and verified.\nTerminal status: DONE_VERIFIED", "Archived."])
        self.assertEqual(self.prompts(sim)[3], se_driver.OUT_OF_PLAN_ANSWER)
        self.assertIn("out_of_plan", [e["event"] for e in res["events"]])

    def test_approve_line_is_sent_exactly_as_printed(self):
        self.assertEqual(se_driver.approve_command("x\nTo approve, type exactly: `/se approve G0 controlled`\n"), "/se approve G0 controlled")
        self.assertEqual(se_driver.approve_command("To approve, type exactly: /se approve G1"), "/se approve G1")
        self.assertIsNone(se_driver.approve_command("To approve, type exactly: /se approve G0 <fast|standard|controlled>"))
        self.assertIsNone(se_driver.approve_command("To approve, type exactly: rm -rf /"))
        self.assertEqual(se_driver.approve_command("To approve, type exactly: /se approve G1\nlater\nTo approve, type exactly: /se approve G4"),
                         "/se approve G4")


class StopTests(Base):
    def test_stalled_after_two_unrecognised_replies_in_a_row(self):
        res, sim = self.drive(T1, ["I looked at the code.", "Still looking.", "never reached"])
        self.assertEqual(self.prompts(sim), ["/se do the task", "/se"])
        self.assertEqual((res["stop_reason"], res["human_turns"]["continue"], res["human_turns"]["total"]), ("stalled", 1, 2))

    def test_a_recognised_reply_resets_the_stall_counter(self):
        res, sim = self.drive(T1, ["Thinking.", "No blocking questions.\n" + APPROVE % "/se approve G0 standard", "Working.",
                                   "SPEC.\n" + APPROVE % "/se approve G1", "Evidence.\n" + APPROVE % "/se approve G4", "Built and verified.\nTerminal status: DONE_VERIFIED", "Archived."])
        self.assertEqual(res["stop_reason"], "completed")
        self.assertEqual(res["human_turns"]["continue"], 2)

    def test_hook_blocked_reply_is_its_own_event_and_counts_toward_the_retry(self):
        blocked = "UserPromptSubmit operation blocked by hook: Not recorded: G1 is not the next gate (G0)."
        res, sim = self.drive(T1, ["No blocking questions.\n" + APPROVE % "/se approve G0 standard", blocked, blocked])
        self.assertEqual(self.prompts(sim), ["/se do the task", "/se approve G0 standard", "/se"])
        hb = [e for e in res["events"] if e["event"] == "hook_blocked"]
        self.assertEqual(len(hb), 2)
        self.assertEqual([e["turn"] for e in hb], [2, 3])
        self.assertEqual(hb[0]["reason"], "Not recorded: G1 is not the next gate (G0).")
        self.assertEqual(res["stop_reason"], "stalled")

    def test_max_human_turns(self):
        res, sim = self.drive(T1, ["Which one?"] * 10, cfg={"se_max_human_turns": 3})
        self.assertEqual((res["stop_reason"], len(sim.calls), res["human_turns"]["total"]), ("max_turns", 3, 3))

    def test_default_max_is_ten(self):
        res, sim = self.drive(T1, ["Which one?"] * 20)
        self.assertEqual((res["stop_reason"], len(sim.calls)), ("max_turns", 10))

    def test_budget_stop_and_per_turn_cap_is_what_is_left(self):
        res, sim = self.drive(T1, ["Which?", "Which?", "Which?", "never"], cfg={"se_run_budget_usd": 1.0}, cost=0.45)
        self.assertEqual((res["stop_reason"], len(sim.calls)), ("budget", 3))
        self.assertEqual([round(c["max_budget"], 2) for c in sim.calls], [1.0, 0.55, 0.10])
        self.assertAlmostEqual(res["cost_total"], 1.35)

    def test_budget_exhausted_result_stops_the_run(self):
        res, sim = self.drive(T1, [{"result": "partial", "terminal_reason": "budget_exhausted", "subtype": "error_max_budget_usd",
                                    "total_cost_usd": 0.2, "session_id": "s", "num_turns": 1, "is_error": False}, "never"])
        self.assertEqual((res["stop_reason"], len(sim.calls)), ("budget", 1))

    def test_wall_clock_stop_and_per_turn_timeout_is_what_is_left(self):
        clock = {"t": 0.0}

        def now():
            return clock["t"]

        sim = Sim(self.ws, ["Which?"] * 5)
        orig = sim.invoke

        def slow(prompt, resume_id, max_budget, timeout_s):
            clock["t"] += 1000.0
            return orig(prompt, resume_id, max_budget, timeout_s)
        res = se_driver.drive({"se_run_timeout_s": 1800, "per_run_timeout_s": 900}, self.ws, T1, "t", slow, lambda w: False,
                              lanes=LANES, now=now)
        self.assertEqual((res["stop_reason"], len(sim.calls)), ("wall_clock", 2))
        self.assertEqual([c["timeout_s"] for c in sim.calls], [900, 800])

    def test_auth_and_limit_failures_are_reported_as_stop_reasons(self):
        for failure in ("auth_failed", "limit_hit"):
            shutil.rmtree(os.path.join(self.ws, ".se"), ignore_errors=True)
            res, _ = self.drive(T1, [("fail", failure)])
            self.assertEqual(res["stop_reason"], failure)

    def test_invalid_json_is_agent_error(self):
        res, _ = self.drive(T1, [{"result": "x", "is_error": True, "total_cost_usd": 0}])
        self.assertEqual(res["stop_reason"], "agent_error")

    def test_code_changed_at_first_reply_is_recorded_from_the_first_reply_only(self):
        seen = []

        def changed(ws):
            seen.append(1)
            return True
        res, _ = self.drive(T1, ["Edited already.", "x"], code_changed=changed)
        self.assertIs(res["code_changed_at_first_reply"], True)
        self.assertEqual(len(seen), 1)


class StateTests(Base):
    def test_read_se_state_follows_the_latest_run(self):
        log = os.path.join(self.ws, ".se")
        os.makedirs(log)
        lines = [{"event": "run_created", "run_id": "a"}, {"event": "approved", "run_id": "a", "gate": "G0", "lane": "fast"},
                 {"event": "archived", "run_id": "a"}, {"event": "run_created", "run_id": "b"},
                 {"event": "approved", "run_id": "b", "gate": "G0", "lane": "standard"}]
        with open(os.path.join(log, "approvals.log"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(json.dumps(x) for x in lines) + "\nnot json\n")
        st = se_driver.read_se_state(self.ws)
        self.assertEqual((st["run_id"], st["lane"], st["passed"], st["archived"]), ("b", "standard", ["G0"], False))
        self.assertFalse(se_driver.lane_finished(st, LANES))
        st["passed"] = ["G0", "G1", "G4"]
        self.assertTrue(se_driver.lane_finished(st, LANES))

    def test_no_log_is_empty_state(self):
        self.assertEqual(se_driver.read_se_state(self.ws), {})

    def test_hook_log_summary_counts_stop_blocks(self):
        path = os.path.join(self.ws, "hook.log")
        with open(path, "w", encoding="utf-8") as fh:
            for note in ("stop: blocked (1 of 2)", "stop: evidence present", "stop: blocked (2 of 2)"):
                fh.write(json.dumps({"event": "stop", "note": note}) + "\n")
            fh.write(json.dumps({"event": "pre-tool-use", "note": "code edit allowed"}) + "\nbad\n")
        s = se_driver.summarize_se_hook_log(path)
        self.assertEqual((s["stop_blocks"], s["events"], s["log_found"]), (2, {"stop": 3, "pre-tool-use": 1}, True))
        self.assertFalse(se_driver.summarize_se_hook_log(os.path.join(self.ws, "none.log"))["log_found"])

    def test_real_lanes_are_loaded_from_se_hook(self):
        self.assertEqual(se_driver.load_lanes()["standard"], ["G0", "G1", "G4"])


if __name__ == "__main__":
    unittest.main()
