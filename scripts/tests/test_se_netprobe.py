"""Unit tests for scripts/se-netprobe.py with a mocked opener (no network). Python 3.8+, standard library only."""
import importlib.util
import io
import json
import os
import shutil
import socket
import ssl
import sys
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("se_netprobe_under_test", os.path.join(REPO, "scripts", "se-netprobe.py"))
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)

NPM = probe.Check("registry.npmjs.org", "GET", "/-/ping", (200,))
DOCKER = probe.Check("registry-1.docker.io", "GET", "/v2/", (401,))
WEAK = probe.Check("files.pythonhosted.org", "GET", "/", (404,), weak=True)
OSV = probe.Check("api.osv.dev", "POST", "/v1/query", (200,), body=b'{"x":1}')
BLOCK_PAGE = (b"<html><body><h1>Access denied</h1> blocked by policy. Authorization: Bearer abc123secret "
              b"Cookie: sid=zzz999 go via http://user:hunter2@proxy.example:3128/ token=tok_555 </body></html>")


class Resp:
    def __init__(self, status, headers=None, body=b""):
        self.status, self.headers, self._body = status, headers or {}, body
        self.closed, self.read_sizes = False, []

    def getcode(self):
        return self.status

    def read(self, n=-1):
        self.read_sizes.append(n)
        return self._body if n < 0 else self._body[:n]

    def close(self):
        self.closed = True


class FakeOpener:
    """script items: a status int, ('http', code, headers, body), a Resp, or an exception instance."""

    def __init__(self, *script):
        self.script, self.calls, self.responses = list(script), [], []

    def open(self, req, timeout=None):
        self.calls.append((req.get_method(), req.full_url, req.data, timeout))
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, tuple):
            _, code, headers, body = item
            raise urllib.error.HTTPError(req.full_url, code, "x", headers, io.BytesIO(body))
        resp = item if isinstance(item, Resp) else Resp(item)
        self.responses.append(resp)
        return resp


class Ticks:
    def __init__(self, step=0.25):
        self.t, self.step = 0.0, step

    def __call__(self):
        self.t += self.step
        return self.t


def run(check, item):
    op = FakeOpener(item)
    return probe.probe_check(check, op, 10, Ticks()), op


class ClassTests(unittest.TestCase):
    def test_ok_on_expected_status_and_body_not_read(self):
        r, op = run(NPM, 200)
        self.assertEqual((r["class"], r["status"], r["error"]), ("ok", 200, None))
        self.assertEqual(r["elapsed_ms"], 250)
        self.assertEqual(op.calls, [("GET", "https://registry.npmjs.org/-/ping", None, 10)])
        self.assertTrue(op.responses[0].closed)
        self.assertEqual(op.responses[0].read_sizes, [])
        self.assertNotIn("body_head", r)

    def test_expected_401_counts_as_ok_for_docker(self):
        r, _ = run(DOCKER, ("http", 401, {"WWW-Authenticate": "Bearer realm=..."}, b"{}"))
        self.assertEqual((r["class"], r["status"]), ("ok", 401))

    def test_any_of_several_expected_statuses(self):
        check = probe.Check("objects.githubusercontent.com", "GET", "/", (400, 404), weak=True)
        self.assertEqual(run(check, ("http", 404, {}, b""))[0]["class"], "ok")
        self.assertEqual(run(check, ("http", 400, {}, b""))[0]["class"], "ok")
        self.assertEqual(run(check, ("http", 403, {}, b""))[0]["class"], "unexpected")

    def test_other_status_is_unexpected(self):
        r, _ = run(NPM, ("http", 500, {"Server": "nginx"}, b"boom"))
        self.assertEqual((r["class"], r["status"], r["server"], r["body_head"]), ("unexpected", 500, "nginx", "boom"))

    def test_unexpected_2xx_is_unexpected_and_body_read(self):
        r, op = run(DOCKER, Resp(200, {"Server": "x"}, b"hello"))
        self.assertEqual((r["class"], r["body_head"]), ("unexpected", "hello"))
        self.assertTrue(op.responses[0].closed)

    def test_proxy_403_block_page_is_unexpected_not_ok(self):
        headers = {"Server": "BlueCoat-ProxySG", "Via": "1.1 proxy.corp.example (squid)", "Set-Cookie": "session=abc"}
        r, _ = run(NPM, ("http", 403, headers, BLOCK_PAGE))
        self.assertEqual((r["class"], r["status"]), ("unexpected", 403))
        self.assertEqual(r["server"], "BlueCoat-ProxySG")
        self.assertEqual(r["via"], "1.1 proxy.corp.example (squid)")
        self.assertIn("Access denied", r["body_head"])
        self.assertLessEqual(len(r["body_head"]), 200)
        self.assertNotIn("Set-Cookie", json.dumps(r))

    def test_block_page_with_the_expected_weak_status_is_ok_by_design(self):
        r, _ = run(WEAK, ("http", 404, {}, b""))
        self.assertEqual((r["class"], r["weak"]), ("ok", True))

    def test_credentials_are_stripped_from_the_body(self):
        r, _ = run(NPM, ("http", 403, {}, BLOCK_PAGE))
        text = json.dumps(r)
        for secret in ("abc123secret", "zzz999", "hunter2", "tok_555"):
            self.assertNotIn(secret, text)

    def test_secret_at_the_cut_is_not_partly_kept(self):
        body = (b"x" * 190) + b" password=supersecretvalue tail"
        r, _ = run(NPM, ("http", 403, {}, body))
        self.assertNotIn("supersecret", json.dumps(r))
        self.assertNotIn("supers", r["body_head"])

    def test_body_read_is_capped(self):
        r, op = run(NPM, Resp(200 + 1, {}, b"y" * 100000))
        self.assertEqual(r["class"], "unexpected")
        self.assertEqual(op.responses[0].read_sizes, [probe.BODY_READ_BYTES])
        self.assertEqual(len(r["body_head"]), probe.BODY_KEEP_CHARS)

    def test_headers_are_stripped_too(self):
        r, _ = run(NPM, ("http", 407, {"Server": "p", "Via": "1.1 http://u:pw99@px:3128"}, b""))
        self.assertNotIn("pw99", json.dumps(r))


class UnreachableTests(unittest.TestCase):
    def test_timeout(self):
        r, op = run(NPM, urllib.error.URLError(socket.timeout("timed out")))
        self.assertEqual((r["class"], r["status"], r["error"]), ("unreachable", None, "timeout"))
        self.assertEqual(len(op.calls), 1)

    def test_bare_timeout_exception(self):
        self.assertEqual(run(NPM, TimeoutError("read timed out"))[0]["error"], "timeout")

    def test_dns_failure(self):
        r, _ = run(NPM, urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed")))
        self.assertEqual((r["class"], r["error"]), ("unreachable", "dns_failure"))

    def test_tls_error(self):
        r, _ = run(NPM, urllib.error.URLError(ssl.SSLError(1, "CERTIFICATE_VERIFY_FAILED")))
        self.assertEqual((r["class"], r["error"]), ("unreachable", "tls_error"))

    def test_other_error_reports_class_name_only(self):
        secret = "http://user:hunter2@proxy.example:3128"
        r, _ = run(NPM, urllib.error.URLError(ConnectionRefusedError("tunnel to %s failed" % secret)))
        self.assertEqual((r["class"], r["error"]), ("unreachable", "ConnectionRefusedError"))
        self.assertNotIn("hunter2", json.dumps(r))


class RequestTests(unittest.TestCase):
    def test_post_sends_the_json_body(self):
        _, op = run(OSV, 200)
        method, url, data, _ = op.calls[0]
        self.assertEqual((method, url, data), ("POST", "https://api.osv.dev/v1/query", b'{"x":1}'))

    def test_real_osv_body_is_a_small_pypi_query(self):
        check = next(c for c in probe.CHECKS if c.host == "api.osv.dev")
        self.assertEqual(json.loads(check.body.decode("utf-8"))["package"], {"name": "jinja2", "ecosystem": "PyPI"})

    def test_every_listed_host_has_a_concrete_check(self):
        want = ("github.com", "raw.githubusercontent.com", "objects.githubusercontent.com", "pypi.org", "files.pythonhosted.org",
                "registry.npmjs.org", "api.osv.dev", "api.deps.dev", "registry-1.docker.io", "semgrep.dev",
                "cdn.playwright.dev", "playwright.download.prss.microsoft.com")
        self.assertEqual(sorted(c.host for c in probe.CHECKS), sorted(want))
        by = {c.host: c for c in probe.CHECKS}
        self.assertEqual((by["registry.npmjs.org"].path, by["registry.npmjs.org"].expect), ("/-/ping", (200,)))
        self.assertEqual((by["pypi.org"].path, by["pypi.org"].expect), ("/simple/pip/", (200,)))
        self.assertEqual((by["registry-1.docker.io"].path, by["registry-1.docker.io"].expect), ("/v2/", (401,)))
        self.assertEqual(by["api.deps.dev"].path, "/v3/systems/pypi/packages/pip")
        self.assertTrue(all(c.expect for c in probe.CHECKS))
        self.assertTrue(by["objects.githubusercontent.com"].weak and by["files.pythonhosted.org"].weak and by["semgrep.dev"].weak)


class RunTests(unittest.TestCase):
    def test_run_writes_json_and_table_without_secrets(self):
        checks = (NPM, DOCKER, WEAK)
        op = FakeOpener(200, ("http", 403, {"Server": "px", "Via": "1.1 gw"}, BLOCK_PAGE),
                        urllib.error.URLError(socket.gaierror(1, "x")))
        old = {k: os.environ.get(k) for k in probe.PROXY_VARS}
        os.environ["HTTPS_PROXY"] = "http://user:hunter2@proxy.example:3128"
        d = os.path.join(REPO, "_work", "tmp", "netprobe-unit-%d" % os.getpid())      # never the system temp dir
        try:
            results, path = probe.run_probe("unit", op, checks, 10, d)
            self.assertTrue(os.path.basename(path).startswith("unit-") and path.endswith(".json"))
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            doc = json.loads(text)
        finally:
            shutil.rmtree(d, ignore_errors=True)
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual([r["class"] for r in doc["results"]], ["ok", "unexpected", "unreachable"])
        self.assertTrue(doc["proxy_configured"])
        table = probe.format_table(results)
        for out in (text, table):
            for secret in ("hunter2", "proxy.example", "abc123secret", "zzz999", "tok_555"):
                self.assertNotIn(secret, out)
        self.assertIn("unexpected", table)
        self.assertIn("dns_failure", table)
        self.assertIn("(weak)", table)

    def test_label_validation(self):
        self.assertEqual(probe.safe_label("org"), "org")
        for bad in ("", "..", "a/b", "a b", "x" * 61):
            with self.assertRaises(ValueError):
                probe.safe_label(bad)
        self.assertEqual(probe.main(["--label", "../x"]), 2)

    def test_default_output_dir_is_under_work(self):
        self.assertEqual(os.path.normcase(probe.DEFAULT_OUT_DIR), os.path.normcase(os.path.join(REPO, "_work", "netprobe")))


if __name__ == "__main__":
    unittest.main()
