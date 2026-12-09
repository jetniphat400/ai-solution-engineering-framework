#!/usr/bin/env python3
"""Network probe for the hosts the SE workflow and its tooling may need.

    python scripts/se-netprobe.py --label <name> [--timeout SECONDS] [--out-dir DIR]

Every host has one concrete check in CHECKS: method, path, optional JSON body and the status code(s) a working path to that
service returns. HTTPS_PROXY / HTTP_PROXY are honoured through urllib's proxy handler. Each result is one of:
  ok           the status is one of the expected ones
  unexpected   any other status (a proxy block page is typically 403 or 407): the status, the Server and Via headers and
               the first 200 characters of the body are recorded, with credentials and cookies stripped
  unreachable  DNS, TLS, timeout or connection error (the exception class name only)
A body is read only for an unexpected answer (at most BODY_READ_BYTES); an ok answer is never read.
A check marked weak has no stable public endpoint; its expected status is what the service returns today, and a proxy that
answers the same status would look ok. Results are printed as a table and written to
<repo>/_work/netprobe/<label>-<timestamp>.json (override with --out-dir). The output never contains environment values or
proxy URLs: only whether a proxy is configured, header values and body text after redaction, and exception class names.

Endpoint sources (not fetched while this was written; the first run on a network is the check):
  registry.npmjs.org  GET /-/ping                        npm registry API (github.com/npm/registry, docs/REGISTRY-API.md)
  pypi.org            GET /simple/pip/                   PEP 503 simple repository API
  registry-1.docker.io GET /v2/                          Docker Registry HTTP API v2: an unauthenticated client gets 401
  api.osv.dev         POST /v1/query                     OSV API, google.github.io/osv.dev/api/
  api.deps.dev        GET /v3/systems/pypi/packages/pip  deps.dev API v3, docs.deps.dev/api/v3/
  raw.githubusercontent.com / github.com                  a public file and /robots.txt
  cdn.playwright.dev, playwright.download.prss.microsoft.com
                      hosts: github.com/microsoft/playwright, packages/playwright-core/src/server/registry/index.ts
                      (DOWNLOAD_HOSTS, read 2026-12-09); the ffmpeg path is the pattern that file builds, revision unverified.
Python 3.8+, standard library only.
"""
import argparse
import json
import os
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DEFAULT_OUT_DIR = os.path.join(REPO, "_work", "netprobe")
TIMEOUT_S = 10.0
USER_AGENT = "se-netprobe/2"
PROXY_VARS = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")
BODY_READ_BYTES = 1024
BODY_KEEP_CHARS = 200
HEADER_KEEP_CHARS = 120
OSV_QUERY = json.dumps({"package": {"name": "jinja2", "ecosystem": "PyPI"}, "version": "2.4.1"}).encode("utf-8")
PLAYWRIGHT_FILE = "/dbazure/download/playwright/builds/ffmpeg/1011/ffmpeg-win64.zip"


class Check(object):
    def __init__(self, host, method, path, expect, weak=False, body=None, note=""):
        self.host, self.method, self.path, self.expect = host, method, path, tuple(expect)
        self.weak, self.body, self.note = weak, body, note

    @property
    def url(self):
        return "https://%s%s" % (self.host, self.path)


CHECKS = (
    Check("github.com", "GET", "/robots.txt", (200,)),
    Check("raw.githubusercontent.com", "GET", "/microsoft/playwright/main/LICENSE", (200,)),
    Check("objects.githubusercontent.com", "GET", "/", (400, 404), weak=True,
          note="serves signed release-asset URLs only; no public endpoint"),
    Check("pypi.org", "GET", "/simple/pip/", (200,)),
    Check("files.pythonhosted.org", "GET", "/", (404,), weak=True, note="file paths are hash-addressed; no stable file"),
    Check("registry.npmjs.org", "GET", "/-/ping", (200,)),
    Check("api.osv.dev", "POST", "/v1/query", (200,), body=OSV_QUERY),
    Check("api.deps.dev", "GET", "/v3/systems/pypi/packages/pip", (200,)),
    Check("registry-1.docker.io", "GET", "/v2/", (401,)),
    Check("semgrep.dev", "GET", "/", (200,), weak=True, note="marketing site; no documented health endpoint"),
    Check("cdn.playwright.dev", "HEAD", PLAYWRIGHT_FILE, (200,), note="file revision unverified"),
    Check("playwright.download.prss.microsoft.com", "HEAD", PLAYWRIGHT_FILE, (200,), note="file revision unverified"),
)

# Credentials and cookies are removed from anything that is recorded from a response. Applied before truncating, so a secret
# that straddles the cut is never partly kept.
SECRET_RES = (
    (re.compile(r"(?i)(https?://)[^/\s:@]+:[^/\s@]+@"), r"\1***@"),
    (re.compile(r"(?i)\b(proxy-authorization|authorization|set-cookie|cookie)\b\s*[:=][^\r\n]*"), r"\1: ***"),
    (re.compile(r"(?i)\b([\w-]*(?:token|password|passwd|secret|api[_-]?key|session[_-]?id|sessionid|auth)[\w-]*)\s*[=:]\s*[\"']?[^\s\"'&<>;,]+"),
     r"\1=***"),
)


def redact(text, keep):
    text = text or ""
    for rx, repl in SECRET_RES:
        text = rx.sub(repl, text)
    return re.sub(r"\s+", " ", text).strip()[:keep]


def error_kind(exc):
    """A short class label for an exception. Never the message: it can contain a proxy URL with credentials."""
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    if isinstance(reason, socket.gaierror):
        return "dns_failure"
    if isinstance(reason, (socket.timeout, TimeoutError)):
        return "timeout"
    if isinstance(reason, ssl.SSLError):
        return "tls_error"
    return type(reason).__name__


def build_request(check):
    headers = {"User-Agent": USER_AGENT}
    if check.body is not None:
        headers["Content-Type"] = "application/json"
    return urllib.request.Request(check.url, data=check.body, method=check.method, headers=headers)


def header(headers, name):
    try:
        return redact(headers.get(name) or "", HEADER_KEEP_CHARS) if headers is not None else ""
    except (AttributeError, TypeError):
        return ""


def read_head(resp):
    try:
        raw = resp.read(BODY_READ_BYTES)
    except (OSError, ValueError, AttributeError):
        return ""
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="replace")
    return redact(raw, BODY_KEEP_CHARS)


def probe_check(check, opener, timeout=TIMEOUT_S, clock=time.monotonic):
    start = clock()
    status, kind, resp, headers = None, None, None, None
    try:
        resp = opener.open(build_request(check), timeout=timeout)
        status, headers = getattr(resp, "status", None) or resp.getcode(), getattr(resp, "headers", None)
    except urllib.error.HTTPError as exc:
        status, headers, resp = exc.code, exc.headers, exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        kind = error_kind(exc)
    out = {"host": check.host, "method": check.method, "path": check.path, "expect": list(check.expect),
           "weak": check.weak, "status": status, "error": kind}
    if status is None:
        out["class"] = "unreachable"
    elif status in check.expect:
        out["class"] = "ok"
    else:
        out["class"] = "unexpected"
        out["server"], out["via"], out["body_head"] = header(headers, "Server"), header(headers, "Via"), read_head(resp)
    if resp is not None:
        try:
            resp.close()
        except OSError:
            pass
    out["elapsed_ms"] = int(round((clock() - start) * 1000))
    return out


def build_opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler())      # reads *_PROXY from the environment


def proxy_configured():
    return any(os.environ.get(v) for v in PROXY_VARS)


def safe_label(label):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,60}", label or "") or label in (".", ".."):
        raise ValueError("--label must be 1-60 characters of letters, digits, _ . -")
    return label


def format_table(results):
    rows = [("host", "check", "expect", "result", "status / error", "ms")]
    for r in results:
        rows.append((r["host"], "%s %s%s" % (r["method"], r["path"][:34], " (weak)" if r["weak"] else ""),
                     "/".join(str(c) for c in r["expect"]), r["class"],
                     str(r["status"] if r["status"] is not None else r["error"]), str(r["elapsed_ms"])))
    widths = [max(len(row[i]) for row in rows) for i in range(6)]
    lines = ["  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)).rstrip() for row in rows]
    lines.insert(1, "  ".join("-" * w for w in widths))
    detail = ["  %s: server=%r via=%r body=%r" % (r["host"], r["server"], r["via"], r["body_head"])
              for r in results if r["class"] == "unexpected"]
    return "\n".join(lines + (["", "unexpected answers (headers and body start, credentials stripped):"] + detail if detail else []))


def run_probe(label, opener, checks=CHECKS, timeout=TIMEOUT_S, out_dir=DEFAULT_OUT_DIR, now=time.localtime):
    stamp = time.strftime("%Y%m%d-%H%M%S", now())
    results = [probe_check(c, opener, timeout) for c in checks]
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "%s-%s.json" % (label, stamp))
    doc = {"label": label, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S", now()), "proxy_configured": proxy_configured(),
           "timeout_s": timeout, "results": results}
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(doc, fh, indent=2)
        fh.write("\n")
    return results, path


def main(argv=None):
    ap = argparse.ArgumentParser(description="Probe HTTPS reachability of the SE tooling hosts.")
    ap.add_argument("--label", required=True)
    ap.add_argument("--timeout", type=float, default=TIMEOUT_S)
    ap.add_argument("--out-dir", default=DEFAULT_OUT_DIR)
    args = ap.parse_args(argv)
    try:
        label = safe_label(args.label)
    except ValueError as exc:
        sys.stderr.write("%s\n" % exc)
        return 2
    results, path = run_probe(label, build_opener(), timeout=args.timeout, out_dir=args.out_dir)
    print(format_table(results))
    counts = {k: sum(r["class"] == k for r in results) for k in ("ok", "unexpected", "unreachable")}
    print("\nproxy configured: %s; ok %d, unexpected %d, unreachable %d (of %d)" % (
        "yes" if proxy_configured() else "no", counts["ok"], counts["unexpected"], counts["unreachable"], len(results)))
    print("written: %s" % path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
