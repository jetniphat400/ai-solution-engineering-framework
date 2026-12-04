import unittest

from shop import customers, db, orders


class OrderTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()
        self.ann = customers.create(self.conn, "Ann", "ann@example.invalid")

    def test_create_and_list(self):
        orders.create(self.conn, self.ann["id"], 5000)
        orders.create(self.conn, self.ann["id"], 7000, "paid")
        self.assertEqual([o["total"] for o in orders.list_for_customer(self.conn, self.ann["id"])], [5000, 7000])

    def test_unknown_status_is_rejected(self):
        with self.assertRaises(ValueError):
            orders.create(self.conn, self.ann["id"], 100, "lost")

    def test_revenue_counts_only_shipped_orders(self):
        orders.create(self.conn, self.ann["id"], 5000, "shipped")
        orders.create(self.conn, self.ann["id"], 7000, "paid")
        orders.create(self.conn, self.ann["id"], 900, "cancelled")
        self.assertEqual(orders.revenue_total(self.conn), 5000)


if __name__ == "__main__":
    unittest.main()
