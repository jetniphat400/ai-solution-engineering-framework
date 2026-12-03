"""Structure tests for skills/se (SKILL.md, stage modules) and templates/project (docs, AGENTS.md, CLAUDE.md).

Python 3.8+, standard library only. Reads files only; writes nothing.
"""
import json
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
REPO = os.path.dirname(SCRIPTS)
SKILL_DIR = os.path.join(REPO, "skills", "se")
SKILL = os.path.join(SKILL_DIR, "SKILL.md")
MODULES = os.path.join(SKILL_DIR, "modules")
TEMPLATE = os.path.join(REPO, "templates", "project")
CHECK = os.path.join(SCRIPTS, "se-check-context.py")
STAGES = ("intake", "design", "plan", "build", "verify", "ship", "handover", "maintain")
STATUSES = ("DONE_VERIFIED", "CONDITIONAL_PASS", "REPLAN_REQUIRED", "REQUIREMENT_AMBIGUOUS", "SECURITY_BLOCKED",
            "ENVIRONMENT_UNAVAILABLE", "NEEDS_HUMAN")
sys.dont_write_bytecode = True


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


if __name__ == "__main__":
    unittest.main()
