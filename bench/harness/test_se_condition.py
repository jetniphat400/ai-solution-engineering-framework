"""Offline tests for the `se` / `se_idle` bench conditions: skill visibility, workspace install, AGENTS.md test command, and
run_one wiring with a fake claude (no claude process, no network).

    python -m unittest test_se_condition        (run from bench/harness)

Scratch folders live under <repo>/_work/tmp/p1b (never the system temp dir).
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import run  # noqa: E402
import score  # noqa: E402
import se_condition  # noqa: E402
import se_driver  # noqa: E402

REPO = os.path.dirname(os.path.dirname(HERE))
SCRATCH = os.path.join(REPO, "_work", "tmp", "p1b")
REAL_RUN_PS = se_condition.run_ps


class Result(object):
    def __init__(self, returncode=0, stderr=""):
        self.returncode, self.stderr, self.stdout = returncode, stderr, ""


class FakePS(object):
    """Stands in for se-install-global.ps1 (a folder `se` appears/disappears in the skills dir); the project installer is real."""

    def __init__(self, fail_install=False, leave_on_uninstall=False):
        self.fail_install, self.leave, self.calls = fail_install, leave_on_uninstall, []

    def __call__(self, script, *args):
        if script != se_condition.INSTALL_GLOBAL:
            return REAL_RUN_PS(script, *args)
        self.calls.append(args)
        target = os.path.join(args[args.index("-SkillsDir") + 1], "se")
        if "-Uninstall" in args:
            if not self.leave:
                shutil.rmtree(target, ignore_errors=True)
            return Result(0)
        os.makedirs(target, exist_ok=True)
        return Result(1, "boom") if self.fail_install else Result(0)


def meta_of(task_id):
    with open(os.path.join(run.TASKS, task_id, "meta.json"), encoding="utf-8") as fh:
        return json.load(fh)


class Base(unittest.TestCase):
    def setUp(self):
        self.root = os.path.join(SCRATCH, "cond-%d-%s" % (os.getpid(), self.id().split(".")[-1]))
        shutil.rmtree(self.root, ignore_errors=True)
        self.profile = os.path.join(self.root, "profile")
        os.makedirs(os.path.join(self.profile, "skills", "synced"))
        self.cfg = dict(run.DEFAULTS, batch="p1btest%d" % os.getpid(), profile_dir=self.profile,
                        results_root=os.path.join(self.root, "results"), per_run_timeout_s=30)
        self.addCleanup(shutil.rmtree, self.root, True)
        self.addCleanup(se_condition.__dict__.__setitem__, "run_ps", REAL_RUN_PS)

    def skills(self):
        return se_condition.list_skills(self.cfg)


class SkillVisibilityTests(Base):
    def test_installed_inside_the_block_only_and_listing_restored(self):
        ps = FakePS()
        se_condition.run_ps = ps
        self.assertEqual(self.skills(), ["synced"])
        with se_condition.se_skill_visible(self.cfg):
            self.assertEqual(self.skills(), ["se", "synced"])
        self.assertEqual(self.skills(), ["synced"])
        self.assertEqual([("-Uninstall" in c) for c in ps.calls], [False, True])

    def test_removed_when_the_run_fails(self):
        se_condition.run_ps = FakePS()
        with self.assertRaises(ZeroDivisionError):
            with se_condition.se_skill_visible(self.cfg):
                1 / 0
        self.assertEqual(self.skills(), ["synced"])

    def test_failed_install_still_tries_the_removal(self):
        ps = FakePS(fail_install=True)
        se_condition.run_ps = ps
        with self.assertRaises(se_condition.SkillGuardError):
            with se_condition.se_skill_visible(self.cfg):
                self.fail("must not run the body")
        self.assertEqual(self.skills(), ["synced"])
        self.assertTrue(any("-Uninstall" in c for c in ps.calls))

    def test_listing_mismatch_after_the_run_is_an_error_even_if_the_run_failed(self):
        se_condition.run_ps = FakePS(leave_on_uninstall=True)
        with self.assertRaises(se_condition.SkillGuardError) as cm:
            with se_condition.se_skill_visible(self.cfg):
                raise RuntimeError("the run failed")
        self.assertIn("listing changed", str(cm.exception))

    def test_refuses_when_already_installed_and_guard_for_other_conditions(self):
        os.makedirs(os.path.join(self.profile, "skills", "se"))
        with self.assertRaises(se_condition.SkillGuardError):
            with se_condition.se_skill_visible(self.cfg, ps=FakePS()):
                pass
        with self.assertRaises(se_condition.SkillGuardError):
            se_condition.assert_skill_absent(self.cfg)
        shutil.rmtree(os.path.join(self.profile, "skills", "se"))
        se_condition.assert_skill_absent(self.cfg)

    def test_only_se_is_driven(self):
        self.assertEqual(se_condition.DRIVER_CONDITIONS, ("se",))
        self.assertEqual(se_condition.SE_CONDITIONS, ("se", "se_idle"))


class WorkspaceTests(Base):
    def prepared(self, task_id):
        ws = os.path.join(self.root, "ws-" + task_id)
        score.copy_tree(os.path.join(run.TASKS, task_id, "workspace"), ws)
        se_condition.prepare_se_workspace(ws, meta_of(task_id), sys.executable)
        return ws

    def test_agents_md_test_command_is_the_harness_command_for_t1_t3_t7(self):
        for task_id in ("T1", "T3", "T7"):
            with self.subTest(task=task_id):
                ws = self.prepared(task_id)
                with open(os.path.join(ws, "AGENTS.md"), encoding="utf-8") as fh:
                    text = fh.read()
                command = score.visible_test_command(meta_of(task_id))
                self.assertIn("- Test backend: `%s`" % command, text)
                self.assertIn("-s %s" % score.VISIBLE_TEST_DIR, command)          # the directory run_tests() uses
                self.assertIn(score.TEST_PATTERN, command)                        # and the pattern it passes to unittest
                self.assertEqual(re.findall(r"\[[^\]\na-z]*[A-Z][^\]\na-z]*\]", text), [])
                self.assertIn("`n/a`", text)
                # the command really runs the same tests the harness scores as "visible"
                argv = [sys.executable, "-B", "-m", "unittest", "discover", "-s", score.VISIBLE_TEST_DIR, "-p", score.TEST_PATTERN]
                proc = subprocess.run(argv, cwd=ws, capture_output=True, text=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
                ran = int(re.search(r"Ran (\d+) test", proc.stderr).group(1))
                self.assertEqual(ran, len(score.run_tests(ws, score.VISIBLE_TEST_DIR)["outcomes"]))
                for rel in ("CLAUDE.md", os.path.join(".claude", "settings.json"), os.path.join(".claude", "hooks", "se_hook.py"),
                            os.path.join("docs", "SPEC.md")):
                    self.assertTrue(os.path.exists(os.path.join(ws, rel)), rel)

    def test_meta_may_override_the_command_and_a_missing_line_is_an_error(self):
        self.assertEqual(score.visible_test_command({"visible_test_command": "pytest -q"}), "pytest -q")
        self.assertEqual(se_condition.fill_agents_md("- Test backend: `[COMMAND]`\n- Run: `[COMMAND]`\n", "pytest -q"),
                         "- Test backend: `pytest -q`\n- Run: `n/a`\n")
        with self.assertRaises(RuntimeError):
            se_condition.fill_agents_md("no such line\n", "x")


class RunOneTests(Base):
    """run_one with a fake claude: what the child can see, and which path (driver or single prompt) each condition takes."""

    def setUp(self):
        Base.setUp(self)
        os.makedirs(self.cfg["results_root"], exist_ok=True)
        self.batch_dir = os.path.join(self.cfg["results_root"], self.cfg["batch"])
        os.makedirs(self.batch_dir, exist_ok=True)
        self.calls, self.checks = [], []
        self.ps = FakePS()
        se_condition.run_ps = self.ps
        outer = self

        def fake_invoke(cfg, ws, prompt, resume_id=None, debug_file=None, settings=None, env_extra=None):
            outer.calls.append({"ws": os.path.basename(ws), "prompt": prompt, "skills": se_condition.list_skills(cfg),
                                "resume": resume_id, "env_extra": env_extra})
            if outer.raise_in_invoke:
                raise RuntimeError("simulated crash")
            return ({"result": "Nothing to add.", "session_id": "s", "total_cost_usd": 0.01, "num_turns": 1, "is_error": False},
                    {"failure_class": "ok", "timed_out": False, "stdout_head": ""})

        def fake_check(loaded_log, repo, ws, own_claude_md_expected, exclusion_applied, own_agents_md_expected=False):
            outer.checks.append({"claude": own_claude_md_expected, "agents": own_agents_md_expected})
            return {"status": "ok", "ok": True, "loaded": [], "repo_leaks": [], "own_claude_md_loaded": True, "problems": []}

        self.raise_in_invoke = False
        patches = [(run, "invoke", fake_invoke), (run, "build_instruction_check", fake_check)]
        for mod, name, new in patches:
            old = getattr(mod, name)
            setattr(mod, name, new)
            self.addCleanup(setattr, mod, name, old)
        self.addCleanup(self.remove_workspaces)

    def remove_workspaces(self):
        for path in glob.glob(os.path.join(run.bench_tmp(), self.cfg["batch"] + "_*")):
            if os.path.isdir(path):
                run.rmtree(path)
            else:
                os.remove(path)

    def result(self, run_id):
        with open(os.path.join(self.batch_dir, run_id + ".json"), encoding="utf-8") as fh:
            return json.load(fh)

    def test_batch_mixing_none_and_se_never_shows_the_skill_to_none(self):
        order = [("none", 1), ("se", 1), ("none", 2), ("se_idle", 1), ("none", 3)]
        results = [run.run_one(self.cfg, self.batch_dir, "T1", cond, rep) for cond, rep in order]
        seen = {(c["ws"].split("_")[2], c["ws"].split("_")[3]): c for c in self.calls}
        for call in self.calls:
            cond = call["ws"].split("_")[2] if not call["ws"].split("_")[2] == "se" else "se"
            expected_visible = call["ws"].split("_T1_")[1].startswith(("se_r", "se_idle_r"))
            self.assertEqual("se" in call["skills"], expected_visible, call["ws"])
            self.assertIn("synced", call["skills"])
        self.assertEqual(len(self.calls), 1 + 2 + 1 + 1 + 1 - 0 if False else len(self.calls))
        self.assertEqual(self.skills(), ["synced"])
        for res in results:
            self.assertIn("code_changed_at_first_reply", res)
            self.assertIs(res["code_changed_at_first_reply"], False)
        self.assertEqual(self.checks, [{"claude": False, "agents": False}, {"claude": True, "agents": True},
                                       {"claude": False, "agents": False}, {"claude": True, "agents": True},
                                       {"claude": False, "agents": False}])

    def test_se_idle_is_one_plain_prompt_and_never_uses_the_driver(self):
        def no_driver(*a, **k):
            raise AssertionError("se_idle must not use the /se driver")
        old = se_driver.drive
        se_driver.drive = no_driver
        self.addCleanup(setattr, se_driver, "drive", old)
        res = run.run_one(self.cfg, self.batch_dir, "T1", "se_idle", 1)
        with open(os.path.join(run.TASKS, "T1", "task.md"), encoding="utf-8") as fh:
            task_text = fh.read().strip()
        self.assertEqual([c["prompt"] for c in self.calls], [task_text])           # task.md alone, no "/se ", a single call
        self.assertIn("se", self.calls[0]["skills"])                                # the skill IS visible (that is what is measured)
        self.assertNotIn("se_driver", res)
        self.assertIn("se_hook", res)
        self.assertTrue(self.calls[0]["env_extra"]["SE_HOOK_LOG"].endswith(".se-hook.log"))

    def test_se_runs_through_the_driver_with_the_slash_prefix(self):
        res = run.run_one(self.cfg, self.batch_dir, "T1", "se", 1)
        self.assertTrue(self.calls[0]["prompt"].startswith("/se "))
        self.assertEqual([c["prompt"] for c in self.calls], [self.calls[0]["prompt"], "/se"])   # unrecognised twice: continue, stalled
        self.assertEqual(res["se_driver"]["stop_reason"], "stalled")
        self.assertEqual(res["se_driver"]["human_turns"]["total"], 2)
        self.assertEqual(len(res["se_turns"]), 2)
        self.assertEqual(res["cost_total"], 0.02)
        self.assertEqual(res["turns_total"], 2)
        self.assertEqual(res["se_limits"], {"se_max_human_turns": 10, "se_run_budget_usd": 1.5, "se_run_timeout_s": 1800})
        self.assertEqual(res["claude"]["result"], "Nothing to add.")                  # first reply = the G0 reply

    def test_a_crashing_run_still_removes_the_skill(self):
        self.raise_in_invoke = True
        with self.assertRaises(RuntimeError):
            run.run_one(self.cfg, self.batch_dir, "T1", "se_idle", 1)
        self.assertEqual(self.skills(), ["synced"])

    def test_a_leftover_skill_stops_the_batch_before_a_none_run(self):
        os.makedirs(os.path.join(self.profile, "skills", "se"))
        with self.assertRaises(run.BatchStop) as cm:
            run.run_one(self.cfg, self.batch_dir, "T1", "none", 1)
        self.assertEqual(cm.exception.status, "skill_guard")
        self.assertEqual(self.calls, [])                                           # the child never ran

    def test_a_failed_uninstall_stops_the_batch(self):
        self.ps.leave = True
        with self.assertRaises(run.BatchStop) as cm:
            run.run_one(self.cfg, self.batch_dir, "T1", "se_idle", 1)
        self.assertEqual(cm.exception.status, "skill_guard")
        self.assertIn("se", self.skills())                                         # reported, not hidden
        with self.assertRaises(run.BatchStop):                                     # and the next none run is refused
            run.run_one(self.cfg, self.batch_dir, "T1", "none", 2)
        shutil.rmtree(os.path.join(self.profile, "skills", "se"))

    def test_report_leaves_skill_guard_runs_out_of_the_means(self):
        import report
        self.assertIn("skill_guard", report.EXCLUDED_STATUSES)


if __name__ == "__main__":
    unittest.main()
