"""Structure tests for skills/se (SKILL.md, stage modules) and templates/project (docs, AGENTS.md, CLAUDE.md).

Python 3.8+, standard library only. Reads files only; writes nothing.
"""
import json
import os
import re
import subprocess
import sys
import importlib.util
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
REPO = os.path.dirname(SCRIPTS)
SKILL_DIR = os.path.join(REPO, "skills", "se")
SKILL = os.path.join(SKILL_DIR, "SKILL.md")
MODULES = os.path.join(SKILL_DIR, "modules")
TEMPLATE = os.path.join(REPO, "templates", "project")
CHECK = os.path.join(SCRIPTS, "se-check-context.py")
STAGES = ("intake", "design", "plan", "build", "verify", "ship", "readme", "maintain")
STATUSES = ("DONE_VERIFIED", "CONDITIONAL_PASS", "REPLAN_REQUIRED", "REQUIREMENT_AMBIGUOUS", "SECURITY_BLOCKED",
            "ENVIRONMENT_UNAVAILABLE", "NEEDS_HUMAN")
sys.dont_write_bytecode = True


def load_hook():
    path = os.path.join(REPO, "ai-engineering", "hooks", "se_hook.py")
    spec = importlib.util.spec_from_file_location("se_hook_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def finish_template():
    """The six literal lines SKILL.md's Finish section tells the agent to write, with <values> filled in."""
    block = read(SKILL).split("## Finish", 1)[1]
    out = []
    for ln in block.splitlines():
        m = re.match(r"^- `([^`]+)`", ln)
        if m:
            out.append(m.group(1))
    return out


def read(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def lines(path):
    return read(path).splitlines()


def frontmatter(text):
    m = re.match(r"---\r?\n(.*?)\r?\n---\r?\n", text, re.S)
    assert m, "no frontmatter"
    out = {}
    for ln in m.group(1).splitlines():
        k, _, v = ln.partition(":")
        out[k.strip()] = v.strip()
    return out


class SkillTests(unittest.TestCase):
    def test_frontmatter(self):
        fm = frontmatter(read(SKILL))
        self.assertEqual(fm["name"], "se")
        self.assertEqual(fm["disable-model-invocation"], "true")
        desc = fm["description"]
        self.assertTrue(len(desc) >= 2 and desc[0] == '"' and desc[-1] == '"', "description must be double-quoted")
        value = json.loads(desc)          # a JSON string is a valid YAML double-quoted scalar
        self.assertGreater(len(value), 0)
        self.assertLessEqual(len(value), 200)
        self.assertLessEqual(len(value), 1536)

    def test_line_limits(self):
        self.assertLessEqual(len(lines(SKILL)), 80)
        for stage in STAGES:
            self.assertLessEqual(len(lines(os.path.join(MODULES, stage + ".md"))), 40, stage)

    def test_every_module_is_referenced_and_exists(self):
        text = read(SKILL)
        on_disk = sorted(f[:-3] for f in os.listdir(MODULES) if f.endswith(".md"))
        self.assertEqual(on_disk, sorted(STAGES))
        for stage in STAGES:
            self.assertIn("`" + stage + "`", text, "SKILL.md does not reference " + stage)
        self.assertIn("${CLAUDE_SKILL_DIR}/modules/", text)
        for ref in set(re.findall(r"modules/([A-Za-z0-9_-]+)\.md", text)):
            self.assertIn(ref, STAGES)

    def test_modules_have_no_code_fences(self):
        for stage in STAGES:
            self.assertNotIn("```", read(os.path.join(MODULES, stage + ".md")), stage)

    def test_skill_matches_hook_grammar(self):
        text = read(SKILL)
        self.assertIn("/se approve G0 <fast|standard|controlled>", text)
        self.assertIn("/se approve G0 <proposed lane>", text)
        self.assertIn("/se archive", text)
        self.assertIn("/se maintain", text)
        for s in STATUSES:
            self.assertIn(s, text)
        for f in ("Command or procedure", "Result", "Pass or fail", "Evidence location", "Remaining risk"):
            self.assertIn(f, text)
        self.assertIn("Never set `model`", text)

    def test_never_list_has_at_most_five_items(self):
        text = read(SKILL)
        block = text.split("## Never", 1)[1].split("\n## ", 1)[0]
        self.assertLessEqual(len([x for x in block.splitlines() if x.startswith("- ")]), 5)

    def test_ship_module_closes_with_archive_when_nothing_deploys(self):
        text = read(os.path.join(MODULES, "ship.md"))
        self.assertIn("/se archive", text)
        self.assertIn("rollback", text.lower())


class FinishInstructionTests(unittest.TestCase):
    """SKILL.md's Finish instruction must satisfy the hook's own Stop evidence check (se_hook.evidence_problems)."""

    @classmethod
    def setUpClass(cls):
        cls.hook = load_hook()

    def sample_reply(self, status="DONE_VERIFIED"):
        lines = finish_template()
        self.assertEqual(len(lines), 6, lines)
        out = []
        for ln in lines:
            ln = ln.replace("<STATUS>", status)
            out.append(re.sub(r"<value>", "see evidence below", ln))
        return "Work is finished; details follow.\n\n" + "\n".join(out) + "\n"

    def test_template_uses_the_hooks_field_names(self):
        names = [ln.split(":", 1)[0] for ln in finish_template()]
        self.assertEqual(names, ["Terminal status"] + list(self.hook.EVIDENCE_FIELDS))

    def test_sample_reply_following_skill_md_has_no_problems(self):
        for status in self.hook.STATUS_TOKENS:
            self.assertEqual(self.hook.evidence_problems(self.sample_reply(status)), [], status)

    def test_gate_stop_reply_with_needs_human_has_no_problems(self):
        reply = "Plan ready.\nTo approve, type exactly: /se approve G2\n\n" + self.sample_reply("NEEDS_HUMAN")
        self.assertEqual(self.hook.evidence_problems(reply), [])

    def test_prose_reply_without_the_block_is_rejected(self):
        problems = self.hook.evidence_problems("All done. DONE_VERIFIED. Tests pass and the diff is reviewed.")
        self.assertTrue(problems)

    def test_two_statuses_or_an_empty_field_are_rejected(self):
        two = self.sample_reply("DONE_VERIFIED") + "NEEDS_HUMAN\n"
        self.assertTrue(any("expected exactly 1" in p for p in self.hook.evidence_problems(two)))
        empty = self.sample_reply().replace("Result: see evidence below", "Result:")
        self.assertTrue(any("empty" in p for p in self.hook.evidence_problems(empty)))

    def test_finish_section_states_when_it_applies(self):
        text = read(SKILL).split("## Finish", 1)[1]
        for phrase in ("fast, standard or controlled", "outside `docs/` and `.se/`", "gate"):
            self.assertIn(phrase, text)


class TemplateTests(unittest.TestCase):
    def test_agents_template_size_and_sections(self):
        text = read(os.path.join(TEMPLATE, "AGENTS.md"))
        self.assertLessEqual(len(text.splitlines()), 120)
        for h in ("Commands", "Boundaries", "Architecture decisions", "Data safety", "Tests", "Conventions", "Gotchas",
                  "Docs", "Workflow", "Completion status"):
            self.assertRegex(text, r"(?m)^## " + re.escape(h), h)
        self.assertNotRegex(text, r"(?mi)^## (overview|purpose)")
        for s in STATUSES:
            self.assertIn("`" + s + "`", text)

    def test_completion_statuses_equal_the_repository_list(self):
        def statuses(path):
            return re.findall(r"(?m)^- `([A-Z_]+)`\s*$", read(path).split("## Completion status", 1)[1])[:len(STATUSES)]
        self.assertEqual(statuses(os.path.join(TEMPLATE, "AGENTS.md")), list(STATUSES))
        self.assertEqual(statuses(os.path.join(REPO, "AGENTS.md")), list(STATUSES))

    def test_claude_template(self):
        ls = [x for x in lines(os.path.join(TEMPLATE, "CLAUDE.md")) if x.strip()]
        self.assertEqual(ls[0], "@AGENTS.md")
        self.assertEqual(len(ls), 3)

    def test_context_check_passes_on_templates(self):
        r = subprocess.run([sys.executable, "-B", CHECK, TEMPLATE], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_state_spec_plan_headings(self):
        want = {
            "STATE.md": ("Request", "Lane", "Stage", "BASE commit", "Done", "Next", "Open questions", "Decisions", "Evidence"),
            "SPEC.md": ("Requirements", "Out of scope", "ASVS level", "PDPA"),
            "PLAN.md": ("Seams", "Threat notes", "Tasks"),
        }
        for name, heads in want.items():
            text = read(os.path.join(TEMPLATE, "docs", name))
            for h in heads:
                self.assertRegex(text, r"(?m)^## " + re.escape(h) + r"\s*$", name + ": " + h)
        plan = read(os.path.join(TEMPLATE, "docs", "PLAN.md"))
        for field in ("Files:", "Backend tests:", "Frontend tests:", "Blocked by:"):
            self.assertIn(field, plan)

    def test_settings_template_sets_model(self):
        cfg = json.loads(read(os.path.join(TEMPLATE, ".claude", "settings.template.json")).replace("{{PYTHON}}", "py"))
        self.assertEqual(cfg["model"], "sonnet")

    def test_gitattributes_rules(self):
        text = read(os.path.join(REPO, ".gitattributes"))
        self.assertIn("skills/** text eol=lf", text)
        self.assertIn("templates/** text eol=lf", text)


class ConsistencyTests(unittest.TestCase):
    def test_standard_lane_gates_are_g0_g1_g4(self):
        hook = load_hook()
        self.assertEqual(hook.LANES["standard"], ["G0", "G1", "G4"])
        self.assertEqual(hook.PRE_CODE["standard"], ["G0", "G1"])
        skill = read(SKILL)
        rows = {m.group(1): [c.strip() for c in m.group(2).split("|")] for m in
                re.finditer(r"(?m)^\| (\w+(?:, \w+)?) \| (.+) \|$", skill.split("## Stages and gates", 1)[1].split("##", 1)[0])}
        for stage in ("design", "plan", "build", "verify"):
            self.assertTrue(rows[stage][1].startswith("no gate"), stage)
        self.assertEqual(rows["ship"][1], "G4")
        self.assertEqual(rows["design"][2], "G2")
        self.assertEqual(rows["plan"][2], "G3")
        self.assertEqual(rows["ship"][2], "G4")
        self.assertTrue(rows["readme"][2].startswith("G5"))
        self.assertIn("G4 is always required", skill)
        self.assertIn("verify module", skill)

    def test_no_standard_lane_g2_or_archive_without_g4(self):
        for name in ("design.md", "plan.md", "ship.md", "verify.md", "readme.md"):
            for line in read(os.path.join(MODULES, name)).splitlines():
                if "tandard" in line:
                    self.assertNotIn("G2", line, name + ": " + line)
                    self.assertNotIn("G3", line, name + ": " + line)
        ship = read(os.path.join(MODULES, "ship.md"))
        self.assertNotIn("Do not ask them to approve G4", ship)
        self.assertIn("G4 is always required", ship)
        self.assertIn("/se approve G4", ship)

    def test_g4_evidence_package_is_specified_in_verify_only(self):
        verify = read(os.path.join(MODULES, "verify.md"))
        for piece in ("acceptance criterion", "pass or fail", "backend and frontend", "Must, Should, Nice",
                      '"not checked"', "BASE commit", "not verified"):
            self.assertIn(piece, verify)
        self.assertNotIn("not verified", read(SKILL))

    def section(self, title):
        return read(SKILL).split("## " + title, 1)[1].split("\n## ", 1)[0]

    def test_g0_contract_separates_blocking_questions_from_assumptions(self):
        g0 = self.section("G0 contract")
        blocking = next(l for l in g0.splitlines() if l.startswith("- Blocking questions"))
        for category in ("authorization or permissions", "personal data", "money", "deletion or other irreversible actions",
                         "external systems", "acceptance criteria that cannot be inferred"):
            self.assertIn(category, blocking)
        self.assertIn("At most 5, each with a recommended answer", blocking)
        assumptions = next(l for l in g0.splitlines() if l.startswith("- Assumptions"))
        self.assertIn("plain sentence with no question mark", assumptions)
        for label in ("verified", "inferred", "unknown"):
            self.assertIn(label, assumptions)
        self.assertIn('write exactly "No blocking questions."', g0)
        self.assertNotIn("Ask only questions", g0)
        self.assertIn("To approve, type exactly: /se approve G0 <proposed lane>", g0)      # the approve line rule is unchanged
        self.assertIn("Later gates carry no lane", g0)
        self.assertIn("one-line reason", g0)

    def test_lane_selection_criteria(self):
        lanes = {l.split(":", 1)[0][2:]: l for l in self.section("Lane selection").splitlines() if l.startswith("- ") and ":" in l}
        fast, controlled, standard = lanes["fast"], lanes["controlled"], lanes["standard"]
        for piece in ("small", "none of the blocking categories", "no data-model or schema change", "no migration", "no deploy"):
            self.assertIn(piece, fast)
        for piece in ("personal data", "money", "deletion", "authorization changes", "production", "irreversible"):
            self.assertIn(piece, controlled)
        self.assertIn("everything else", standard)

    def test_fast_lane_flow_is_build_verify_finish_archive(self):
        fast = next(l for l in self.section("Lane selection").splitlines() if l.startswith("- Fast lane after G0"))
        for piece in ("build and verify only", "tests must pass", "Finish block", "`/se archive`",
                      "No SPEC, design, plan or readme stage"):
            self.assertIn(piece, fast)
        intake = next(l for l in read(os.path.join(MODULES, "intake.md")).splitlines() if "(fast lane)" in l)
        for piece in ("no SPEC, design, plan, readme or ship stage", "failing test first", "tests must pass", "Finish block",
                      "`/se archive`"):
            self.assertIn(piece, intake)
        # the table gives the fast lane no gate after G0, and the hook enforces the Finish evidence for the fast lane too
        rows = {l.split("|")[1].strip(): [c.strip() for c in l.split("|")[2:-1]] for l in self.section("Stages and gates").splitlines()
                if l.startswith("| ") and not l.startswith("| Stage") and not l.startswith("|---")}
        self.assertEqual(rows["intake (after maintain, for /se maintain)"][0], "G0")
        for stage in ("design", "plan", "build", "verify", "readme", "ship"):
            self.assertEqual(rows[stage][0], "none", stage)
        self.assertEqual(load_hook().LANES["fast"], ["G0"])

    def test_readme_stage_replaces_handover(self):
        self.assertFalse(os.path.exists(os.path.join(MODULES, "handover.md")))
        text = read(os.path.join(MODULES, "readme.md"))
        for piece in ("what the system does", "how to run it", "how to test it", "known limitations", "what changed in this run",
                      "/se approve G5", "before ship"):
            self.assertIn(piece, text)
        self.assertNotIn("Thai", text)
        self.assertNotIn("handover", read(SKILL))
        self.assertNotIn("handover", read(os.path.join(TEMPLATE, "docs", "STATE.md")))

    def test_build_out_of_plan_change_stops_with_needs_human(self):
        build = read(os.path.join(MODULES, "build.md"))
        self.assertNotIn("next gate", build)
        line = next(l for l in build.splitlines() if "out-of-plan" in l)
        self.assertIn("NEEDS_HUMAN", line)
        self.assertIn("Open questions", line)

    def test_size_limits_still_hold(self):
        self.assertLessEqual(len(read(SKILL).splitlines()), 80)
        for stage in STAGES:
            self.assertLessEqual(len(read(os.path.join(MODULES, stage + ".md")).splitlines()), 40)


if __name__ == "__main__":
    unittest.main()
