"""HTTP layer. App.handle() is a plain function so it can be tested without sockets."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

from . import customers, orders


class App:
    def __init__(self, conn):
        self.conn = conn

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
        if method == "GET" and path == "/customers":
            return 200, {"customers": customers.list_all(self.conn)}
        if method == "GET" and path.startswith("/customers/"):
            customer = customers.get(self.conn, path[len("/customers/"):])
            if customer is None:
                return 404, {"error": "unknown customer"}
            return 200, customer
        if method == "DELETE" and path.startswith("/customers/"):
            try:
                customers.delete(self.conn, path[len("/customers/"):])
            except KeyError:
                return 404, {"error": "unknown customer"}
            except customers.HasOpenOrders:
                return 409, {"error": "customer has open orders"}
            return 204, {}
        if method == "GET" and path.startswith("/orders/"):
            order = orders.get(self.conn, path[len("/orders/"):])
            if order is None:
                return 404, {"error": "unknown order"}
            return 200, order
        return 404, {"error": "not found"}


def serve(conn, port=8000):
    app = App(conn)

    class Handler(BaseHTTPRequestHandler):
        def _do(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            status, payload = app.handle(self.command, self.path, dict(self.headers), body)
            data = json.dumps(payload).encode() if status != 204 else b""
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_DELETE = _do

    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
