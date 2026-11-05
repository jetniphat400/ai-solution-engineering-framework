"""Unit tests for scripts/se-check-context.py. Scratch dirs live under <repo>/_work/tmp and are removed after each test."""
import importlib.util
import os
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
REPO = os.path.dirname(SCRIPTS)
SCRATCH_ROOT = os.path.join(REPO, "_work", "tmp", "se_ctx_ut")
SCRIPT = os.path.join(SCRIPTS, "se-check-context.py")
sys.dont_write_bytecode = True

spec = importlib.util.spec_from_file_location("se_check_context", SCRIPT)
chk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chk)


class ContextCheckTests(unittest.TestCase):
    def setUp(self):
        os.makedirs(SCRATCH_ROOT, exist_ok=True)
        self.dir = os.path.join(SCRATCH_ROOT, "t%d_%d" % (os.getpid(), id(self)))
        os.makedirs(self.dir)
        self.addCleanup(self._prune_root)
        self.addCleanup(shutil.rmtree, self.dir, True)

    @staticmethod
    def _prune_root():
        try:
            os.rmdir(SCRATCH_ROOT)
        except OSError:
            pass

    def put(self, name, lines):
        with open(os.path.join(self.dir, name), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("".join("line %d\n" % i for i in range(lines)))

    def run_cli(self):
        return subprocess.run([sys.executable, "-B", SCRIPT, self.dir], capture_output=True, text=True)

    def test_199_passes(self):
        self.put("AGENTS.md", 100)
        self.put("CLAUDE.md", 99)
        self.assertEqual(chk.main([self.dir]), 0)
        self.assertEqual(self.run_cli().returncode, 0)

    def test_200_passes(self):
        self.put("AGENTS.md", 150)
        self.put("CLAUDE.md", 50)
        self.assertEqual(chk.main([self.dir]), 0)
        self.assertEqual(self.run_cli().returncode, 0)

    def test_201_fails_with_message(self):
        self.put("AGENTS.md", 150)
        self.put("CLAUDE.md", 51)
        proc = self.run_cli()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("201", proc.stderr)
        self.assertIn("200", proc.stderr)

    def test_missing_files_count_as_zero(self):
        self.assertEqual(chk.check(self.dir)[0], 0)
        self.assertEqual(self.run_cli().returncode, 0)
        self.put("CLAUDE.md", 5)
        self.assertEqual(chk.check(self.dir)[0], 5)

    def test_final_line_without_newline_is_counted(self):
        with open(os.path.join(self.dir, "AGENTS.md"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("a\nb")
        self.assertEqual(chk.count_lines(os.path.join(self.dir, "AGENTS.md")), 2)

    def test_usage_error(self):
        self.assertEqual(chk.main([]), 2)


if __name__ == "__main__":
    unittest.main()
