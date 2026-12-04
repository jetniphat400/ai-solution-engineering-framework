"""Offline unit tests for the benchmark runner (S1-5b-1): failure classification, version marking, max_runs,
workspace location, child environment and the shared instruction-file exclusion helper.

    python -m unittest test_run        (run from bench/harness)

No claude process is started; the batch loop is driven with a fake runner and a fake version function.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import exclusion  # noqa: E402
import report  # noqa: E402
import run  # noqa: E402

# Real output of an expired-login run (S1-4b canary, _work/tmp/s1-4b/canary-out-authfail.json). Only the error fields are
# kept here; session ids, uuids and usage counters were left out.
REAL_AUTH_FAIL = {
    "type": "result", "subtype": "success", "is_error": True, "terminal_reason": "api_error", "num_turns": 1,
    "total_cost_usd": 0,
    "result": "Failed to authenticate: this login reached its time limit and cannot be renewed. "
              "Run `claude auth login` to sign in again, or use `claude setup-token` and set "
              "CLAUDE_CODE_OAUTH_TOKEN for unattended jobs",
}
# Usage-limit messages quoted in code.claude.com/docs/en/costs.md, section "When a developer asks about a limit".
LIMIT_MESSAGES = [
    "You've hit your session limit",
    "You've hit your weekly limit",
    "You've hit your Opus limit",
    "You've hit your Sonnet limit",
    "You\u2019ve hit your weekly limit",
]


def error_result(text):
    return {"type": "result", "subtype": "success", "is_error": True, "result": text}


class ClassifyFailureTests(unittest.TestCase):
    def test_real_expired_login_output_is_auth_failed_not_limit_hit(self):
        # the real text contains "time limit": auth must win
        self.assertEqual(run.classify_failure(REAL_AUTH_FAIL, json.dumps(REAL_AUTH_FAIL), ""), "auth_failed")

    def test_real_auth_output_with_empty_stderr_and_no_parsed_json(self):
        self.assertEqual(run.classify_failure(None, json.dumps(REAL_AUTH_FAIL), ""), "auth_failed")

    def test_documented_usage_limit_messages_are_limit_hit(self):
        for msg in LIMIT_MESSAGES:
            with self.subTest(msg=msg):
                self.assertEqual(run.classify_failure(error_result(msg)), "limit_hit")
                self.assertEqual(run.classify_failure(None, "", msg), "limit_hit")

    def test_limit_text_in_a_normal_answer_is_not_a_failure(self):
        ok = {"type": "result", "is_error": False, "result": "You've hit your weekly limit is the message the CLI shows."}
        self.assertEqual(run.classify_failure(ok), "ok")

    def test_ordinary_failures_are_ok(self):
        self.assertEqual(run.classify_failure(error_result("API Error: 500 internal server error")), "ok")
        self.assertEqual(run.classify_failure(None, "not json at all", "boom"), "ok")
        self.assertEqual(run.classify_failure({"is_error": False, "subtype": "error_max_budget_usd"}), "ok")


def make_cfg(root, **extra):
    cfg = {**run.DEFAULTS, "batch": "t", "results_root": root, "tasks": ["T1", "T2"], "conditions": ["none"], "reps": 2,
           "budget_usd": 100.0, "shuffle_seed": None, "max_runs": None}
    cfg.update(extra)
    return cfg


def fake_runner(calls, fail_on=None):
    def runner(cfg, batch_dir, task, condition, rep):
        calls.append((task, condition, rep))
        run_id = "%s_%s_%s_r%d" % (cfg["batch"], task, condition, rep)
        status = fail_on[1] if fail_on and fail_on[0] == len(calls) else "ok"
        with open(os.path.join(batch_dir, run_id + ".json"), "w", encoding="utf-8") as fh:
            json.dump({"task": task, "condition": condition, "rep": rep, "status": status, "cost_total": 0.1,
                       "run_id": run_id}, fh)
        if status != "ok":
            raise run.BatchStop(status, run_id)
    return runner


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bench_test_run_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.quiet = lambda *a, **k: None

    def execute(self, cfg, calls, versions, fail_on=None):
        it = iter(versions)
        old = run.log
        run.log = self.quiet
        try:
            return run.execute(cfg, runner=fake_runner(calls, fail_on), version_fn=lambda c: next(it), snapshot_fn=lambda: {})
        finally:
            run.log = old

    def test_version_mismatch_marks_the_batch_invalid(self):
        record = self.execute(make_cfg(self.tmp), [], ["2.1.312 (Claude Code)", "2.1.335 (Claude Code)"])
        self.assertFalse(record["version_valid"])
        with open(os.path.join(self.tmp, "t", "batch.json"), encoding="utf-8") as fh:
            self.assertFalse(json.load(fh)["version_valid"])

    def test_same_version_keeps_the_batch_valid(self):
        record = self.execute(make_cfg(self.tmp), [], ["2.1.335 (Claude Code)"] * 2)
        self.assertTrue(record["version_valid"])

    def test_version_change_between_invocations_is_invalid(self):
        self.execute(make_cfg(self.tmp, max_runs=1), [], ["2.1.335", "2.1.335"])
        record = self.execute(make_cfg(self.tmp, max_runs=1), [], ["2.1.336", "2.1.336"])
        self.assertFalse(record["version_valid"])

    def test_empty_version_output_is_invalid(self):
        self.assertFalse(run.version_valid([{"version_start": "", "version_end": ""}]))

    def test_max_runs_stops_then_rerun_continues_and_skips_finished(self):
        calls = []
        cfg = make_cfg(self.tmp, max_runs=3)
        first = self.execute(cfg, calls, ["v"] * 2)
        self.assertEqual(len(calls), 3)
        self.assertEqual(first["invocations"][-1]["stop_reason"], "max_runs")
        second = self.execute(cfg, calls, ["v"] * 2)
        self.assertEqual(len(calls), 4)                      # only the one remaining run executed
        self.assertEqual(len(set(calls)), 4)                 # nothing ran twice
        self.assertEqual(second["invocations"][-1]["stop_reason"], "completed")

    def test_no_max_runs_runs_everything(self):
        calls = []
        self.execute(make_cfg(self.tmp), calls, ["v"] * 2)
        self.assertEqual(len(calls), 4)

    def test_auth_failure_stops_the_batch_and_is_retried_on_rerun(self):
        calls = []
        record = self.execute(make_cfg(self.tmp), calls, ["v"] * 4, fail_on=(2, "auth_failed"))
        self.assertEqual(len(calls), 2)                      # run 3 and 4 never started
        self.assertEqual(record["invocations"][-1]["stop_reason"], "auth_failed")
        done = run.finished_runs(os.path.join(self.tmp, "t"))
        self.assertEqual(len(done), 1)                       # the auth_failed run does not count as finished
        self.execute(make_cfg(self.tmp), calls, ["v"] * 4)
        self.assertEqual(len(run.finished_runs(os.path.join(self.tmp, "t"))), 4)

    def test_report_excludes_auth_and_limit_runs_and_lists_them(self):
        batch = os.path.join(self.tmp, "r")
        os.makedirs(batch)
        for name, status in (("a", "auth_failed"), ("b", "limit_hit")):
            with open(os.path.join(batch, name + ".json"), "w", encoding="utf-8") as fh:
                json.dump({"run_id": name, "status": status, "task": "T1", "condition": "none", "rep": 1,
                           "failure_text": "x"}, fh)
        self.assertEqual(report.load_rows(batch), [])
        self.assertEqual(sorted(j["status"] for j in report.load_excluded(batch)), ["auth_failed", "limit_hit"])

    def test_instruction_violation_makes_instruction_valid_false(self):
        batch = os.path.join(self.tmp, "iv")
        os.makedirs(batch)
        with open(os.path.join(batch, "x.json"), "w", encoding="utf-8") as fh:
            json.dump({"instruction_check": {"ok": False}}, fh)
        self.assertFalse(run.instruction_valid(batch))


class LocationAndEnvTests(unittest.TestCase):
    def test_workspace_root_is_under_the_repo_work_tmp(self):
        repo = os.path.normcase(os.path.realpath(run.long_path(run.REPO)))
        ws_root = os.path.normcase(os.path.realpath(run.bench_tmp()))
        self.assertTrue(ws_root.startswith(repo + os.sep))
        self.assertTrue(ws_root.endswith(os.path.join("_work", "tmp", "bench")))

    def test_default_profile_is_under_the_repo_work_dir(self):
        self.assertEqual(run.DEFAULTS["profile_dir"], os.path.join(run.REPO, "_work", "claude-profile"))

    def test_child_env_sets_profile_and_autoupdater_without_touching_the_parent(self):
        before = os.environ.get("CLAUDE_CONFIG_DIR")
        env = run.child_env({"profile_dir": "X:\\profile"})
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], "X:\\profile")
        self.assertEqual(env["DISABLE_AUTOUPDATER"], "1")
        self.assertEqual(os.environ.get("CLAUDE_CONFIG_DIR"), before)

    def test_claude_args_pass_settings(self):
        args = run.claude_args(make_cfg("r"), settings="S.json")
        self.assertEqual(args[args.index("--settings") + 1], "S.json")
        self.assertNotIn("--settings", run.claude_args(make_cfg("r")))


class ExclusionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bench_test_excl_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_settings_contents(self):
        repo = os.path.join(self.tmp, "repo")
        os.makedirs(repo)
        out = os.path.join(self.tmp, "s", "x.settings.json")
        log = os.path.join(self.tmp, "s", "x.loaded.log")
        rec = exclusion.exclusion_settings(repo, out, log, env={"DISABLE_AUTOUPDATER": "1"})
        with open(out, encoding="utf-8") as fh:
            cfg = json.load(fh)
        root = os.path.realpath(repo).replace("\\", "/")
        self.assertEqual(cfg["claudeMdExcludes"], [root + "/CLAUDE.md", root + "/AGENTS.md", root + "/CLAUDE.local.md",
                                                   root + "/.claude/rules/**"])
        hook = cfg["hooks"]["InstructionsLoaded"][0]["hooks"][0]
        self.assertEqual(hook["type"], "command")
        self.assertEqual(hook["args"], ["-c", exclusion.LOGGER_CODE, log])
        self.assertEqual(cfg["env"], {"DISABLE_AUTOUPDATER": "1"})
        self.assertTrue(rec["applied"])

    def test_control_run_has_no_excludes_but_keeps_the_logger(self):
        out = os.path.join(self.tmp, "c.json")
        rec = exclusion.exclusion_settings(self.tmp, out, os.path.join(self.tmp, "c.log"), exclude=False)
        with open(out, encoding="utf-8") as fh:
            cfg = json.load(fh)
        self.assertNotIn("claudeMdExcludes", cfg)
        self.assertIn("InstructionsLoaded", cfg["hooks"])
        self.assertFalse(rec["applied"])

    def test_logger_code_writes_one_json_line_per_file(self):
        import subprocess
        log = os.path.join(self.tmp, "l.log")
        subprocess.run([sys.executable, "-c", exclusion.LOGGER_CODE, log], input=json.dumps(
            {"file_path": "A", "memory_type": "Project", "load_reason": "session_start"}), text=True, check=True)
        self.assertEqual(exclusion.loaded_instruction_files(log), [("A", "Project", "session_start")])

    def test_repo_leaks_and_own_files(self):
        repo = os.path.join(self.tmp, "repo")
        ws = os.path.join(repo, "_work", "tmp", "bench", "run1")
        os.makedirs(ws)
        loaded = [(os.path.join(repo, "CLAUDE.md"), "Project", "x"), (os.path.join(repo, ".claude", "rules", "a.md"), "Project", "x"),
                  (os.path.join(ws, "CLAUDE.md"), "Project", "x"), (None, "User", "x")]
        leaks = exclusion.repo_leaks(loaded, repo, ws)
        self.assertEqual([f[0] for f in leaks], [loaded[0][0], loaded[1][0]])
        self.assertEqual(len(exclusion.own_files(loaded, ws, "CLAUDE.md")), 1)
        self.assertEqual(exclusion.repo_leaks(loaded[2:], repo, ws), [])


if __name__ == "__main__":
    unittest.main()
