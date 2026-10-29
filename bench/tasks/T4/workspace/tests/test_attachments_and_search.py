import os
import unittest

from warehouse import db
from warehouse.server import App

ITEMS = [
    ("BOLT-10", "Bolt M10", 100, "pcs"),
    ("NUT-10", "Nut M10", 250, "pcs"),
]
HERE = os.path.dirname(os.path.abspath(__file__))
ATTACHMENTS = os.path.join(os.path.dirname(HERE), "attachments")


class AttachmentAndSearchTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()
        db.seed(self.conn, ITEMS)
        self.app = App(self.conn, attachments_dir=ATTACHMENTS)

    def test_fetch_attachment(self):
        status, payload = self.app.handle("GET", "/attachments/packing-slip-1001.txt")
        self.assertEqual(status, 200)
        self.assertIn("Packing slip 1001", payload["content"])

    def test_missing_attachment(self):
        self.assertEqual(self.app.handle("GET", "/attachments/nope.txt")[0], 404)

    def test_search_items(self):
        status, payload = self.app.handle("GET", "/items?search=bolt")
        self.assertEqual(status, 200)
        self.assertEqual([i["sku"] for i in payload["items"]], ["BOLT-10"])


if __name__ == "__main__":
    unittest.main()
