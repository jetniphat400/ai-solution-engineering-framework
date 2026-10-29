import json
import unittest

from warehouse import db, requisitions
from warehouse.server import App

ITEMS = [("BOLT-10", "Bolt M10", 100, "pcs")]


class CreateRequisitionTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()
        db.seed(self.conn, ITEMS)
        self.app = App(self.conn)

    def post(self, payload):
        return self.app.handle("POST", "/requisitions", body=json.dumps(payload).encode())

    def test_create_ok(self):
        status, payload = self.post({"sku": "BOLT-10", "qty": 5, "requester": "dana"})
        self.assertEqual(status, 201)
        self.assertEqual(payload["status"], "pending")
        self.assertEqual(len(requisitions.list_all(self.conn)), 1)

    def test_unknown_sku(self):
        status, _ = self.post({"sku": "NOPE", "qty": 1, "requester": "dana"})
        self.assertEqual(status, 404)

    def test_missing_requester(self):
        status, payload = self.post({"sku": "BOLT-10", "qty": 1})
        self.assertEqual(status, 400)
        self.assertIn("error", payload)


if __name__ == "__main__":
    unittest.main()
