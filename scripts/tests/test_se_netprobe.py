"""Unit tests for scripts/se-netprobe.py with a mocked opener (no network). Python 3.8+, standard library only."""
import importlib.util
import io
import json
import os
import socket
import sys
import shutil
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("se_netprobe_under_test", os.path.join(REPO, "scripts", "se-netprobe.py"))
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class Resp:
    def __init__(self, status):
        self.status, self.closed, self.read_called = status, False, False

    def getcode(self):
        return self.status

    def read(self, *a):
        self.read_called = True
        return b""

    def close(self):
        self.closed = True


class FakeOpener:
    """script: list of results per call, each a status int, an HTTP error code as ('http', n), or an exception instance."""

    def __init__(self, script):
        self.script, self.calls, self.responses = list(script), [], []

    def open(self, req, timeout=None):
        self.calls.append((req.get_method(), req.full_url, timeout))
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, tuple):
            raise urllib.error.HTTPError(req.full_url, item[1], "x", {}, io.BytesIO(b""))
        resp = Resp(item)
        self.responses.append(resp)
        return resp


class ClockTicks:
    def __init__(self, step=0.25):
        self.t, self.step = 0.0, step

    def __call__(self):
        self.t += self.step
        return self.t


class ProbeHostTests(unittest.TestCase):
    def test_reachable_head(self):
        op = FakeOpener([200])
        r = probe.probe_host("pypi.org", op, 10, ClockTicks())
        self.assertEqual((r["reachable"], r["status"], r["error"], r["method"]), (True, 200, None, "HEAD"))
        self.assertEqual(r["elapsed_ms"], 250)
        self.assertEqual(op.calls, [("HEAD", "https://pypi.org/", 10)])
        self.assertTrue(op.responses[0].closed)
        self.assertFalse(op.responses[0].read_called)          # the body is never read

    def test_head_refused_falls_back_to_get(self):
        op = FakeOpener([("http", 405), 200])
        r = probe.probe_host("semgrep.dev", op, 10, ClockTicks())
        self.assertEqual((r["reachable"], r["status"], r["method"]), (True, 200, "GET"))
        self.assertEqual([c[0] for c in op.calls], ["HEAD", "GET"])
        self.assertFalse(op.responses[0].read_called)

    def test_http_error_still_counts_as_reachable(self):
        op = FakeOpener([("http", 403), ("http", 403)])
        r = probe.probe_host("registry-1.docker.io", op, 10, ClockTicks())
        self.assertEqual((r["reachable"], r["status"], r["error"], r["method"]), (True, 403, None, "GET"))

    def test_timeout(self):
        op = FakeOpener([urllib.error.URLError(socket.timeout("timed out"))])
        r = probe.probe_host("api.osv.dev", op, 10, ClockTicks())
        self.assertEqual((r["reachable"], r["status"], r["error"]), (False, None, "timeout"))
        self.assertEqual(len(op.calls), 1)                      # no GET retry after a connection failure

    def test_bare_timeout_exception(self):
        r = probe.probe_host("api.osv.dev", FakeOpener([TimeoutError("read timed out")]), 10, ClockTicks())
        self.assertEqual((r["reachable"], r["error"]), (False, "timeout"))

    def test_dns_failure(self):
        op = FakeOpener([urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed"))])
        r = probe.probe_host("no-such.invalid", op, 10, ClockTicks())
        self.assertEqual((r["reachable"], r["status"], r["error"]), (False, None, "dns_failure"))

    def test_other_error_reports_class_name_only(self):
        secret = "http://user:hunter2@proxy.example:3128"
        op = FakeOpener([urllib.error.URLError(ConnectionRefusedError("tunnel to %s failed" % secret))])
        r = probe.probe_host("github.com", op, 10, ClockTicks())
        self.assertEqual(r["error"], "ConnectionRefusedError")
        self.assertNotIn("hunter2", json.dumps(r))


class RunTests(unittest.TestCase):
    def test_run_writes_json_and_table_without_secrets(self):
        hosts = ("a.example", "b.example", "c.example")
        op = FakeOpener([200, urllib.error.URLError(socket.gaierror(1, "x")), TimeoutError()])
        old = {k: os.environ.get(k) for k in probe.PROXY_VARS}
        os.environ["HTTPS_PROXY"] = "http://user:hunter2@proxy.example:3128"
        try:
            d = os.path.join(REPO, "_work", "tmp", "netprobe-unit-%d" % os.getpid())      # never the system temp dir
            try:
                results, path = probe.run_probe("unit", op, hosts, 10, d)
                self.assertTrue(os.path.basename(path).startswith("unit-") and path.endswith(".json"))
                with open(path, encoding="utf-8") as fh:
                    text = fh.read()
                doc = json.loads(text)
            finally:
                shutil.rmtree(d, ignore_errors=True)
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual([r["reachable"] for r in doc["results"]], [True, False, False])
        self.assertTrue(doc["proxy_configured"])
        self.assertNotIn("hunter2", text)
        self.assertNotIn("proxy.example", text)
        table = probe.format_table(results)
        self.assertIn("dns_failure", table)
        self.assertIn("timeout", table)
        self.assertNotIn("hunter2", table)

    def test_hosts_include_required_names(self):
        for h in ("github.com", "raw.githubusercontent.com", "objects.githubusercontent.com", "pypi.org", "files.pythonhosted.org",
                  "registry.npmjs.org", "api.osv.dev", "api.deps.dev", "registry-1.docker.io", "semgrep.dev",
                  "cdn.playwright.dev", "playwright.download.prss.microsoft.com"):
            self.assertIn(h, probe.HOSTS)

    def test_label_validation(self):
        self.assertEqual(probe.safe_label("personal"), "personal")
        for bad in ("", "..", "a/b", "a b", "x" * 61):
            with self.assertRaises(ValueError):
                probe.safe_label(bad)
        self.assertEqual(probe.main(["--label", "../x"]), 2)

    def test_default_output_dir_is_under_work(self):
        self.assertEqual(os.path.normcase(probe.DEFAULT_OUT_DIR), os.path.normcase(os.path.join(REPO, "_work", "netprobe")))


if __name__ == "__main__":
    unittest.main()
