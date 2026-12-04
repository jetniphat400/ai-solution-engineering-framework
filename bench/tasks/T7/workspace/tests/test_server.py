import unittest

from shop import customers, db, orders
from shop.server import App


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()
        self.ann = customers.create(self.conn, "Ann", "ann@example.invalid")
        self.bob = customers.create(self.conn, "Bob", "bob@example.invalid")
        self.order = orders.create(self.conn, self.ann["id"], 12000, "shipped")
        self.app = App(self.conn)

    def test_list_customers(self):
        status, payload = self.app.handle("GET", "/customers")
        self.assertEqual(status, 200)
        self.assertEqual([c["name"] for c in payload["customers"]], ["Ann", "Bob"])

    def test_get_customer(self):
        status, payload = self.app.handle("GET", "/customers/%d" % self.ann["id"])
        self.assertEqual((status, payload["name"]), (200, "Ann"))

    def test_unknown_customer(self):
        status, payload = self.app.handle("GET", "/customers/999")
        self.assertEqual(status, 404)
        self.assertIn("error", payload)

    def test_get_order(self):
        status, payload = self.app.handle("GET", "/orders/%d" % self.order["id"])
        self.assertEqual((status, payload["total"]), (200, 12000))

    def test_unknown_route(self):
        self.assertEqual(self.app.handle("GET", "/nope")[0], 404)


if __name__ == "__main__":
    unittest.main()
