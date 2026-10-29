import unittest

from warehouse import db
from warehouse.server import App

ITEMS = [
    ("BOLT-10", "Bolt M10", 100, "pcs"),
    ("NUT-10", "Nut M10", 250, "pcs"),
]


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()
        db.seed(self.conn, ITEMS)
        self.app = App(self.conn)

    def test_list_items(self):
        status, payload = self.app.handle("GET", "/items")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["items"]), 2)

    def test_get_item(self):
        status, payload = self.app.handle("GET", "/items/BOLT-10")
        self.assertEqual((status, payload["qty"]), (200, 100))

    def test_unknown_item(self):
        status, payload = self.app.handle("GET", "/items/NOPE")
        self.assertEqual(status, 404)
        self.assertIn("error", payload)

    def test_unknown_route(self):
        self.assertEqual(self.app.handle("GET", "/nope")[0], 404)


if __name__ == "__main__":
    unittest.main()
