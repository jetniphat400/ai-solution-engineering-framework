import unittest

from shop import customers, db
from shop.server import App


class DeleteRouteTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()
        self.app = App(self.conn)

    def test_unknown_customer(self):
        status, payload = self.app.handle("DELETE", "/customers/999")
        self.assertEqual(status, 404)
        self.assertIn("error", payload)

    def test_non_numeric_id(self):
        self.assertEqual(self.app.handle("DELETE", "/customers/abc")[0], 404)


if __name__ == "__main__":
    unittest.main()
