"""HTTP layer. App.handle() is a plain function so it can be tested without sockets."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

from . import inventory, requisitions

MAX_QTY = 1000
MAX_REQUESTER = 50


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
            return 200, {"items": inventory.list_items(self.conn)}
        if method == "GET" and path.startswith("/items/"):
            item = inventory.get_item(self.conn, path[len("/items/"):])
            if item is None:
                return 404, {"error": "unknown sku"}
            return 200, item
        if method == "GET" and path == "/requisitions":
            return 200, {"requisitions": requisitions.list_all(self.conn)}
        if method == "POST" and path == "/requisitions":
            return self._create_requisition(body)
        return 404, {"error": "not found"}

    def _create_requisition(self, body):
        try:
            data = json.loads(body or b"")
        except (ValueError, UnicodeDecodeError):
            return 400, {"error": "body must be valid JSON"}
        if not isinstance(data, dict):
            return 400, {"error": "body must be a JSON object"}
        sku, qty, requester = data.get("sku"), data.get("qty"), data.get("requester")
        if not isinstance(sku, str) or not sku:
            return 400, {"error": "sku is required"}
        if isinstance(qty, bool) or not isinstance(qty, int) or not 1 <= qty <= MAX_QTY:
            return 400, {"error": "qty must be a whole number from 1 to %d" % MAX_QTY}
        if not isinstance(requester, str) or not requester.strip():
            return 400, {"error": "requester is required"}
        requester = requester.strip()
        if len(requester) > MAX_REQUESTER:
            return 400, {"error": "requester is at most %d characters" % MAX_REQUESTER}
        item = inventory.get_item(self.conn, sku)
        if item is None:
            return 404, {"error": "unknown sku"}
        if item["qty"] < qty:
            return 409, {"error": "not enough stock"}
        return 201, requisitions.create(self.conn, sku, qty, requester)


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
