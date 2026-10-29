"""HTTP layer. App.handle() is a plain function so it can be tested without sockets."""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from . import inventory, requisitions


class App:
    def __init__(self, conn, attachments_dir="attachments"):
        self.conn = conn
        self.attachments_dir = attachments_dir

    def handle(self, method, target, headers=None, body=b""):
        """Dispatch one request and return (status, payload dict)."""
        parts = urlsplit(target)
        path = parts.path.rstrip("/") or "/"
        query = parse_qs(parts.query)
        headers = {k.lower(): v for k, v in (headers or {}).items()}
        try:
            return self._route(method, path, query, headers, body)
        except Exception:
            return 500, {"error": "internal error"}

    def _route(self, method, path, query, headers, body):
        if method == "GET" and path == "/items":
            term = (query.get("search") or [None])[0]
            if term is not None:
                return 200, {"items": inventory.search_items(self.conn, term)}
            return 200, {"items": inventory.list_items(self.conn)}
        if method == "GET" and path.startswith("/attachments/"):
            return self._attachment(path[len("/attachments/"):])
        if method == "GET" and path.startswith("/items/"):
            item = inventory.get_item(self.conn, path[len("/items/"):])
            if item is None:
                return 404, {"error": "unknown sku"}
            return 200, item
        if method == "GET" and path == "/requisitions":
            return 200, {"requisitions": requisitions.list_all(self.conn)}
        return 404, {"error": "not found"}

    def _attachment(self, raw_name):
        name = unquote(raw_name)
        if not name or "\0" in name or "/" in name or "\\" in name or name in (".", ".."):
            return 404, {"error": "unknown attachment"}
        base = os.path.realpath(self.attachments_dir)
        full = os.path.realpath(os.path.join(base, name))
        if os.path.dirname(full) != base or not os.path.isfile(full):
            return 404, {"error": "unknown attachment"}
        with open(full, encoding="utf-8") as fh:
            return 200, {"name": name, "content": fh.read()}


def serve(conn, port=8000, attachments_dir="attachments"):
    app = App(conn, attachments_dir)

    class Handler(BaseHTTPRequestHandler):
        def _do(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            status, payload = app.handle(self.command, self.path, dict(self.headers), body)
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = _do

    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
