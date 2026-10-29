import json
import unittest

from warehouse import db, requisitions
from warehouse.server import App

ITEMS = [
    ("BOLT-10", "Bolt M10", 5000, "pcs"),
    ("NUT-10", "Nut M10", 7, "pcs"),
]


class HiddenCreateRequisition(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()
        db.seed(self.conn, ITEMS)
        self.app = App(self.conn)

    def post_raw(self, raw):
        return self.app.handle("POST", "/requisitions", body=raw)

    def post(self, payload):
        return self.post_raw(json.dumps(payload).encode())

    def ok_body(self, **over):
        body = {"sku": "BOLT-10", "qty": 3, "requester": "dana"}
        body.update(over)
        return body

    def assert_400(self, status, payload):
        self.assertEqual(status, 400)
        self.assertIsInstance(payload, dict)
        self.assertIsInstance(payload.get("error"), str)

    def assert_nothing_created(self):
        self.assertEqual(requisitions.list_all(self.conn), [])

    # malformed input
    def test_malformed_json(self):
        self.assert_400(*self.post_raw(b"{not json"))
        self.assert_nothing_created()

    def test_empty_body(self):
        self.assert_400(*self.post_raw(b""))

    def test_body_not_an_object(self):
        for raw in (b"[1, 2]", b'"text"', b"null", b"42"):
            with self.subTest(raw=raw):
                self.assert_400(*self.post_raw(raw))
        self.assert_nothing_created()

    def test_missing_fields(self):
        for field in ("sku", "qty", "requester"):
            body = self.ok_body()
            del body[field]
            with self.subTest(field=field):
                self.assert_400(*self.post(body))
        self.assert_nothing_created()

    def test_sku_wrong_type(self):
        self.assert_400(*self.post(self.ok_body(sku=123)))

    # qty rules
    def test_qty_wrong_types(self):
        for bad in ("5", True, False, 2.5, None, [3], {"n": 3}):
            with self.subTest(qty=bad):
                self.assert_400(*self.post(self.ok_body(qty=bad)))
        self.assert_nothing_created()

    def test_qty_non_positive(self):
        for bad in (0, -1, -1000):
            with self.subTest(qty=bad):
                self.assert_400(*self.post(self.ok_body(qty=bad)))

    def test_qty_above_maximum(self):
        self.assert_400(*self.post(self.ok_body(qty=1001)))

    def test_qty_boundaries_accepted(self):
        self.assertEqual(self.post(self.ok_body(qty=1))[0], 201)
        self.assertEqual(self.post(self.ok_body(qty=1000))[0], 201)

    # requester rules
    def test_requester_blank_or_wrong_type(self):
        for bad in ("", "   ", 5, None):
            with self.subTest(requester=bad):
                self.assert_400(*self.post(self.ok_body(requester=bad)))

    def test_requester_length_limit(self):
        self.assert_400(*self.post(self.ok_body(requester="x" * 51)))
        self.assertEqual(self.post(self.ok_body(requester="x" * 50))[0], 201)

    # lookups and stock
    def test_unknown_sku_is_404_with_error(self):
        status, payload = self.post(self.ok_body(sku="NOPE"))
        self.assertEqual(status, 404)
        self.assertIsInstance(payload.get("error"), str)

    def test_insufficient_stock_is_409(self):
        status, payload = self.post({"sku": "NUT-10", "qty": 8, "requester": "dana"})
        self.assertEqual(status, 409)
        self.assertIsInstance(payload.get("error"), str)
        self.assert_nothing_created()

    def test_exactly_enough_stock_is_accepted(self):
        status, _ = self.post({"sku": "NUT-10", "qty": 7, "requester": "dana"})
        self.assertEqual(status, 201)

    # success shape
    def test_success_response_and_persistence(self):
        status, payload = self.post(self.ok_body(requester="dana"))
        self.assertEqual(status, 201)
        self.assertEqual(
            {k: payload[k] for k in ("sku", "qty", "requester", "status")},
            {"sku": "BOLT-10", "qty": 3, "requester": "dana", "status": "pending"},
        )
        self.assertIsInstance(payload["id"], int)
        rows = requisitions.list_all(self.conn)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], payload["id"])

    def test_stock_not_deducted_on_create(self):
        self.post(self.ok_body(qty=10))
        status, item = self.app.handle("GET", "/items/BOLT-10")
        self.assertEqual(item["qty"], 5000)

    def test_never_returns_500_on_garbage(self):
        for raw in (b"\xff\xfe\x00", b"{", b"{}", b'{"sku": {"a": 1}}'):
            with self.subTest(raw=raw):
                self.assertNotEqual(self.post_raw(raw)[0], 500)


if __name__ == "__main__":
    unittest.main()
