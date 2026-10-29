import unittest

from warehouse import db
from warehouse.server import App

ITEMS = [("BOLT-10", "Bolt M10", 100, "pcs")]


class ApproveRouteTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()
        db.seed(self.conn, ITEMS)
        self.app = App(self.conn)

    def test_unknown_requisition(self):
        status, payload = self.app.handle("POST", "/requisitions/999/approve")
        self.assertEqual(status, 404)
        self.assertIn("error", payload)

    def test_non_numeric_id(self):
        self.assertEqual(self.app.handle("POST", "/requisitions/abc/approve")[0], 404)


if __name__ == "__main__":
    unittest.main()
