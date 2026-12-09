#!/usr/bin/env python3
"""Network reachability probe for the hosts the SE workflow and its tooling may need.

    python scripts/se-netprobe.py --label <name> [--timeout SECONDS] [--out-dir DIR]

For every host in HOSTS it sends an HTTPS HEAD request (falling back to a GET whose body is never read when the server
answers HEAD with an error status), honouring HTTPS_PROXY / HTTP_PROXY through urllib's proxy handler, and records
reachable yes/no, the HTTP status or the error type, and the elapsed milliseconds. Any HTTP answer, even 403 or 404, counts as
reachable: it proves DNS, the proxy and TLS work. Results are printed as a table and written to
<repo>/_work/netprobe/<label>-<timestamp>.json (override with --out-dir).

The output never contains environment values or proxy URLs: only whether a proxy is configured, and exception class names.
Playwright browser hosts: https://github.com/microsoft/playwright/blob/main/packages/playwright-core/src/server/registry/index.ts
(DOWNLOAD_HOSTS, fetched 2026-12-09; https://playwright.dev/docs/browsers documents only the PLAYWRIGHT_DOWNLOAD_HOST override).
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
USER_AGENT = "se-netprobe/1"
PROXY_VARS = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")
HOSTS = (
    "github.com",
    "raw.githubusercontent.com",
    "objects.githubusercontent.com",
    "pypi.org",
    "files.pythonhosted.org",
    "registry.npmjs.org",
    "api.osv.dev",
    "api.deps.dev",
    "registry-1.docker.io",
    "semgrep.dev",
    "cdn.playwright.dev",                       # Playwright browser downloads (registry/index.ts, DOWNLOAD_HOSTS)
    "playwright.download.prss.microsoft.com",   # Playwright browser downloads, direct CDN (same list)
)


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


def request(host, method):
    return urllib.request.Request("https://%s/" % host, method=method, headers={"User-Agent": USER_AGENT})


def attempt(opener, host, method, timeout):
    """(status, None) for any HTTP answer, (None, kind) for a failure to get one. The body is never read."""
    try:
        resp = opener.open(request(host, method), timeout=timeout)
    except urllib.error.HTTPError as exc:
        exc.close()
        return exc.code, None
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return None, error_kind(exc)
    try:
        return getattr(resp, "status", None) or resp.getcode(), None
    finally:
        resp.close()


def probe_host(host, opener, timeout=TIMEOUT_S, clock=time.monotonic):
    start = clock()
    status, kind = attempt(opener, host, "HEAD", timeout)
    method = "HEAD"
    if status is not None and status >= 400:        # many servers refuse HEAD: ask again with GET (headers only)
        status, kind = attempt(opener, host, "GET", timeout)
        method = "GET"
    elapsed = int(round((clock() - start) * 1000))
    return {"host": host, "reachable": status is not None, "status": status, "error": kind, "method": method,
            "elapsed_ms": elapsed}


def build_opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler())      # reads *_PROXY from the environment


def proxy_configured():
    return any(os.environ.get(v) for v in PROXY_VARS)


def safe_label(label):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,60}", label or "") or label in (".", ".."):
        raise ValueError("--label must be 1-60 characters of letters, digits, _ . -")
    return label


def format_table(results):
    rows = [("host", "reachable", "status / error", "ms")]
    for r in results:
        rows.append((r["host"], "yes" if r["reachable"] else "no", str(r["status"] if r["reachable"] else r["error"]),
                     str(r["elapsed_ms"])))
    widths = [max(len(row[i]) for row in rows) for i in range(4)]
    lines = ["  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)).rstrip() for row in rows]
    lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(lines)


def run_probe(label, opener, hosts=HOSTS, timeout=TIMEOUT_S, out_dir=DEFAULT_OUT_DIR, now=time.localtime):
    stamp = time.strftime("%Y%m%d-%H%M%S", now())
    results = [probe_host(h, opener, timeout) for h in hosts]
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
    print("\nproxy configured: %s; reachable %d of %d" % ("yes" if proxy_configured() else "no",
                                                         sum(r["reachable"] for r in results), len(results)))
    print("written: %s" % path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
