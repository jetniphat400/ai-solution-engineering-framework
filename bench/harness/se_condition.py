"""The `se` and `se_idle` bench conditions: workspace install and skill visibility.

Both conditions give the workspace the v2 project install (scripts/se-install-project.ps1 with the current Python), with the
AGENTS.md placeholders filled minimally: the task's visible-test command on the "Test backend" line, "n/a" everywhere else.

The /se skill lives in the profile's skills folder only while an se or se_idle run is in progress: se_skill_visible() installs it
with scripts/se-install-global.ps1 right before the run, removes it afterwards (also when the run fails) and checks that the
folder listing is what it was before. assert_skill_absent() is the guard every other condition passes through first.
Python 3.8+, standard library only.
"""
import contextlib
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import score  # noqa: E402

BENCH = os.path.dirname(HERE)
REPO = os.path.dirname(BENCH)
INSTALL_PROJECT = os.path.join(REPO, "scripts", "se-install-project.ps1")
INSTALL_GLOBAL = os.path.join(REPO, "scripts", "se-install-global.ps1")
SE_CONDITIONS = ("se", "se_idle")
DRIVER_CONDITIONS = ("se",)                 # only `se` is driven turn by turn; se_idle is a plain single-prompt run
SKILL_NAME = "se"
PLACEHOLDER_RE = re.compile(r"\[[^\]\na-z]*[A-Z][^\]\na-z]*\]")        # [COMMAND], [PATH OR PATTERN], [LIST ...: ...]
TEST_BACKEND_RE = re.compile(r"(?m)^(- Test backend: `)\[COMMAND\](`)")


class SkillGuardError(Exception):
    """The se skill is visible when it must not be, or the skills folder was not restored."""


def is_se_condition(condition):
    return condition in SE_CONDITIONS


def skills_dir(cfg):
    return os.path.join(cfg["profile_dir"], "skills")


def list_skills(cfg):
    path = skills_dir(cfg)
    return sorted(os.listdir(path)) if os.path.isdir(path) else []


def run_ps(script, *args):
    return subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script] + list(args),
                          capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                          timeout=120)


def assert_skill_absent(cfg):
    """Called before every run of a condition that must not see the skill."""
    if SKILL_NAME in list_skills(cfg):
        raise SkillGuardError("the %r skill is present in %s before a run that must not see it" % (SKILL_NAME, skills_dir(cfg)))


@contextlib.contextmanager
def se_skill_visible(cfg, ps=None):
    """Install the /se skill into the profile for the duration of one run, then remove it and verify the listing.
    `ps(script, *args)` runs a PowerShell script and returns an object with .returncode and .stderr/.stdout (tests replace it)."""
    ps = ps or run_ps
    before = list_skills(cfg)
    if SKILL_NAME in before:
        raise SkillGuardError("the %r skill is already installed in %s; remove it first" % (SKILL_NAME, skills_dir(cfg)))
    os.makedirs(skills_dir(cfg), exist_ok=True)
    installed = False
    try:
        r = ps(INSTALL_GLOBAL, "-SkillsDir", skills_dir(cfg))
        installed = True            # even a failed install may have left a junction: the finally block always tries to remove it
        if r.returncode != 0:
            raise SkillGuardError("se-install-global failed: %s" % ((r.stderr or r.stdout or "")[:200]))
        if SKILL_NAME not in list_skills(cfg):
            raise SkillGuardError("the %r skill is not visible after the install" % SKILL_NAME)
        yield
    finally:
        problem = None
        if installed:
            try:
                r = ps(INSTALL_GLOBAL, "-SkillsDir", skills_dir(cfg), "-Uninstall")
                if r.returncode != 0:
                    problem = "se-install-global -Uninstall failed: %s" % ((r.stderr or r.stdout or "")[:200])
            except Exception as exc:  # noqa: BLE001 - the listing check below still decides
                problem = "se-install-global -Uninstall raised %s" % type(exc).__name__
        after = list_skills(cfg)
        if after != before:
            problem = "skills listing changed: before %s, after %s%s" % (before, after, "; " + problem if problem else "")
        if problem:
            # raised from a finally block on purpose: a leftover skill must stop the batch even when the run itself failed
            raise SkillGuardError(problem)


def fill_agents_md(text, test_command):
    """AGENTS.md placeholders: the visible-test command on the Test backend line, "n/a" for every other placeholder."""
    text, n = TEST_BACKEND_RE.subn(lambda m: m.group(1) + test_command + m.group(2), text)
    if n != 1:
        raise RuntimeError("AGENTS.md template has no '- Test backend: `[COMMAND]`' line")
    return PLACEHOLDER_RE.sub("n/a", text)


def prepare_se_workspace(ws, meta, python=None, ps=None):
    """Install the v2 project files into ws (a copy of the task starter) and fill AGENTS.md. Raises RuntimeError on failure."""
    ps = ps or run_ps
    python = python or sys.executable
    r = ps(INSTALL_PROJECT, "-Target", ws, "-Python", python)
    if r.returncode != 0:
        raise RuntimeError("se-install-project.ps1 failed: %s" % ((r.stderr or r.stdout or "")[:300]))
    path = os.path.join(ws, "AGENTS.md")
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(fill_agents_md(text, score.visible_test_command(meta)))
