"""Tests for scripts/se-install-global.ps1 and scripts/se-install-project.ps1.

Each test drives the real script through `powershell.exe -NoProfile -ExecutionPolicy Bypass -File ...` against
scratch directories under <repo>/_work/tmp (git-ignored); every test removes its scratch dir. Nothing outside the repo
is read or written, and no real user profile is touched (SkillsDir is always passed or CLAUDE_CONFIG_DIR is pointed
at the scratch dir). Junctions are removed with `cmd /c rmdir` only. Windows + Python 3.8+.
"""
import json
import os
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
REPO = os.path.dirname(SCRIPTS)
SCRATCH_ROOT = os.path.join(REPO, "_work", "tmp", "se_inst_ut")
GLOBAL = os.path.join(SCRIPTS, "se-install-global.ps1")
PROJECT = os.path.join(SCRIPTS, "se-install-project.ps1")
sys.dont_write_bytecode = True
REPARSE = 0x400


def ps(script, *args, env=None):
    cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script] + list(args)
    return subprocess.run(cmd, capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=120)


def is_junction(path):
    try:
        return bool(os.lstat(path).st_file_attributes & REPARSE)
    except (OSError, AttributeError):
        return False


def remove_tree(path):
    """Delete a scratch tree; junctions inside are removed with cmd /c rmdir first, never recursively."""
    if not os.path.lexists(path):
        return
    for dirpath, dirnames, _files in os.walk(path):
        for name in list(dirnames):
            full = os.path.join(dirpath, name)
            if is_junction(full):
                subprocess.run(["cmd", "/c", "rmdir", full], capture_output=True)
                dirnames.remove(name)

    def onerror(func, p, _exc):
        try:
            os.chmod(p, 0o700)
            func(p)
        except OSError:
            pass
    shutil.rmtree(path, onerror=onerror)


def tree(root):
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        for n in dirnames + filenames:
            out.append(os.path.relpath(os.path.join(dirpath, n), root).replace("\\", "/"))
    return sorted(out)


class ScratchCase(unittest.TestCase):
    def setUp(self):
        os.makedirs(SCRATCH_ROOT, exist_ok=True)
        self.root = os.path.join(SCRATCH_ROOT, "t%d_%d" % (os.getpid(), id(self)))
        os.makedirs(self.root)
        self.addCleanup(self._prune_root)
        self.addCleanup(remove_tree, self.root)

    @staticmethod
    def _prune_root():
        try:
            os.rmdir(SCRATCH_ROOT)
        except OSError:
            pass

    def mkdir(self, *parts):
        p = os.path.join(self.root, *parts)
        os.makedirs(p, exist_ok=True)
        return p

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)


class GlobalInstallerTests(ScratchCase):
    def setUp(self):
        super().setUp()
        self.source = self.mkdir("src", "se-fixture")
        self.write(os.path.join(self.source, "SKILL.md"), "---\nname: se-fixture\n---\nbody\n")
        self.skills = os.path.join(self.root, "profile", "skills")
        self.target = os.path.join(self.skills, "se-fixture")

    def install(self, *extra):
        return ps(GLOBAL, "-Source", self.source, "-Name", "se-fixture", "-SkillsDir", self.skills, *extra)

    def test_install_creates_a_junction_to_source(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(is_junction(self.target))
        self.assertTrue(os.path.isfile(os.path.join(self.target, "SKILL.md")))

    def test_rerun_is_idempotent(self):
        self.assertEqual(self.install().returncode, 0)
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("already installed", r.stdout)
        self.assertTrue(is_junction(self.target))

    def test_conflict_with_real_directory_changes_nothing(self):
        self.write(os.path.join(self.target, "mine.txt"), "keep\n")
        before = tree(self.skills)
        r = self.install()
        self.assertEqual(r.returncode, 1)
        self.assertFalse(is_junction(self.target))
        self.assertEqual(tree(self.skills), before)

    def test_conflict_with_junction_to_other_source_changes_nothing(self):
        other = self.mkdir("src", "other")
        self.write(os.path.join(other, "SKILL.md"), "x\n")
        os.makedirs(self.skills)
        subprocess.run(["cmd", "/c", "mklink", "/J", self.target, other], capture_output=True, check=True)
        r = self.install()
        self.assertEqual(r.returncode, 1)
        self.assertTrue(is_junction(self.target))
        self.assertTrue(os.path.isdir(other))
        self.assertTrue(os.path.isfile(os.path.join(other, "SKILL.md")))

    def test_missing_source_fails_and_creates_nothing(self):
        r = ps(GLOBAL, "-Source", os.path.join(self.root, "nope"), "-Name", "se-fixture", "-SkillsDir", self.skills)
        self.assertEqual(r.returncode, 1)
        self.assertFalse(os.path.exists(self.skills))

    def test_source_without_skill_md_fails(self):
        os.remove(os.path.join(self.source, "SKILL.md"))
        r = self.install()
        self.assertEqual(r.returncode, 1)
        self.assertFalse(os.path.lexists(self.target))

    def test_uninstall_removes_only_the_junction_and_source_stays_intact(self):
        sibling = self.mkdir("profile", "skills", "other-skill")
        self.write(os.path.join(sibling, "SKILL.md"), "other\n")
        self.assertEqual(self.install().returncode, 0)
        r = self.install("-Uninstall")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.lexists(self.target))
        self.assertTrue(os.path.isfile(os.path.join(self.source, "SKILL.md")))
        self.assertEqual(tree(self.skills), ["other-skill", "other-skill/SKILL.md"])

    def test_uninstall_refuses_a_real_directory(self):
        self.write(os.path.join(self.target, "mine.txt"), "keep\n")
        r = self.install("-Uninstall")
        self.assertEqual(r.returncode, 1)
        self.assertTrue(os.path.isfile(os.path.join(self.target, "mine.txt")))

    def test_uninstall_when_absent_is_a_noop(self):
        r = self.install("-Uninstall")
        self.assertEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(self.skills))

    def test_default_skills_dir_follows_claude_config_dir(self):
        profile = self.mkdir("cfg")
        env = dict(os.environ, CLAUDE_CONFIG_DIR=profile)
        r = ps(GLOBAL, "-Source", self.source, "-Name", "se-fixture", env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        target = os.path.join(profile, "skills", "se-fixture")
        self.assertTrue(is_junction(target))
        r = ps(GLOBAL, "-Source", self.source, "-Name", "se-fixture", "-Uninstall", env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.lexists(target))


class ProjectInstallerTests(ScratchCase):
    def setUp(self):
        super().setUp()
        self.target = self.mkdir("proj")
        self.claude = os.path.join(self.target, ".claude")

    def install(self, *extra, python=None):
        return ps(PROJECT, "-Target", self.target, "-Python", python or sys.executable, *extra)

    def fake_python(self, folder, version_line):
        d = self.mkdir(*folder)
        path = os.path.join(d, "py.bat")
        self.write(path, "@echo off\r\necho %s\r\n" % version_line)
        return path

    def test_happy_path_copies_files_and_settings_parse_with_resolved_python(self):
        self.write(os.path.join(self.target, ".gitignore"), "build/\n")
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        for rel in ("hooks/se_hook.py", "settings.json", "agents/independent-reviewer.md", "se-models.json", "se-version"):
            self.assertTrue(os.path.isfile(os.path.join(self.claude, *rel.split("/"))), rel)
        with open(os.path.join(self.claude, "settings.json"), encoding="utf-8") as fh:
            raw = fh.read()
        self.assertNotIn("{{PYTHON}}", raw)
        cfg = json.loads(raw)
        commands = [h["command"] for groups in cfg["hooks"].values() for g in groups for h in g["hooks"]]
        self.assertEqual(len(commands), 3)
        self.assertEqual(set(commands), {os.path.abspath(sys.executable)})
        self.assertIn("Task", cfg["hooks"]["PreToolUse"][0]["matcher"].split("|"))
        with open(os.path.join(self.claude, "se-version"), encoding="utf-8") as fh:
            stamp = dict(line.split("=", 1) for line in fh.read().split())
        with open(os.path.join(REPO, "VERSION"), encoding="utf-8") as fh:
            self.assertEqual(stamp["version"], fh.read().strip())
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
        self.assertEqual(stamp["commit"], sha)
        with open(os.path.join(REPO, "ai-engineering", "hooks", "se_hook.py"), "rb") as a, \
                open(os.path.join(self.claude, "hooks", "se_hook.py"), "rb") as b:
            self.assertEqual(a.read(), b.read())
        self.assertFalse(os.path.exists(os.path.join(self.target, ".se")))
        with open(os.path.join(self.target, ".gitignore"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "build/\n")

    def test_python_path_with_backslashes_and_spaces_stays_valid_json(self):
        fake = self.fake_python(("py dir", "a b"), "(3, 12)")
        r = self.install(python=fake)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.claude, "settings.json"), encoding="utf-8") as fh:
            cfg = json.load(fh)
        self.assertEqual(cfg["hooks"]["Stop"][0]["hooks"][0]["command"], os.path.abspath(fake))

    def test_conflict_lists_files_and_changes_nothing(self):
        self.write(os.path.join(self.claude, "settings.json"), "{}\n")
        self.write(os.path.join(self.claude, "se-models.json"), "{}\n")
        before = tree(self.target)
        r = self.install()
        self.assertEqual(r.returncode, 1)
        self.assertIn("settings.json", r.stderr)
        self.assertIn("se-models.json", r.stderr)
        self.assertEqual(tree(self.target), before)
        with open(os.path.join(self.claude, "settings.json"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "{}\n")

    def test_bad_python_is_refused_and_nothing_is_written(self):
        cases = {
            "missing": os.path.join(self.root, "no-such-python.exe"),
            "too old": self.fake_python(("old",), "(3, 7)"),
            "not python": self.fake_python(("junk",), "hello"),
            "windowsapps stub": self.fake_python(("Microsoft", "WindowsApps"), "(3, 12)"),
        }
        for label, python in cases.items():
            with self.subTest(label):
                before = tree(self.target)
                r = self.install(python=python)
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertEqual(tree(self.target), before)

    def test_dry_run_writes_nothing(self):
        before = tree(self.target)
        r = self.install("-DryRun")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("dry run", r.stdout)
        self.assertEqual(tree(self.target), before)
        self.assertFalse(os.path.exists(self.claude))

    def test_missing_target_fails(self):
        r = ps(PROJECT, "-Target", os.path.join(self.root, "absent"), "-Python", sys.executable)
        self.assertEqual(r.returncode, 1)
        self.assertFalse(os.path.exists(os.path.join(self.root, "absent")))

    def test_python_discovered_from_path_when_not_given(self):
        r = ps(PROJECT, "-Target", self.target, "-DryRun")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Python:", r.stdout)


if __name__ == "__main__":
    unittest.main()
