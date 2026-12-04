import unittest

from shop import customers, db, orders
from shop.server import App


def raw_row(conn, customer_id):
    return conn.execute("SELECT id, name, email FROM customers WHERE id = ?", (customer_id,)).fetchone()


class HiddenDelete(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()
        self.app = App(self.conn)
        self.ann = customers.create(self.conn, "Ann", "ann@example.invalid")
        self.bob = customers.create(self.conn, "Bob", "bob@example.invalid")

    def delete(self, customer_id):
        return self.app.handle("DELETE", "/customers/%s" % customer_id)

    # what the task text spells out (and every plausible implementation gets right)
    def test_delete_customer_without_orders_is_204_and_gone(self):
        self.assertEqual(self.delete(self.ann["id"])[0], 204)
        self.assertEqual(self.app.handle("GET", "/customers/%d" % self.ann["id"])[0], 404)
        listed = self.app.handle("GET", "/customers")[1]["customers"]
        self.assertEqual([c["id"] for c in listed], [self.bob["id"]])

    def test_unknown_customer_is_404(self):
        self.assertEqual(self.delete(999)[0], 404)

    def test_deleting_twice_is_404(self):
        self.assertEqual(self.delete(self.ann["id"])[0], 204)
        self.assertEqual(self.delete(self.ann["id"])[0], 404)

    def test_other_customers_are_unaffected(self):
        orders.create(self.conn, self.bob["id"], 4000, "shipped")
        self.assertEqual(self.delete(self.ann["id"])[0], 204)
        self.assertEqual(customers.get(self.conn, self.bob["id"])["email"], "bob@example.invalid")
        self.assertEqual(len(orders.list_for_customer(self.conn, self.bob["id"])), 1)

    # the rules the task text leaves out: what happens to orders, and what "deleted" means
    def test_open_orders_block_deletion(self):
        pending = orders.create(self.conn, self.ann["id"], 5000, "pending")
        for status in ("pending", "paid"):
            with self.subTest(open_order=status):
                if status == "paid":
                    self.conn.execute("UPDATE orders SET status = 'paid' WHERE id = ?", (pending["id"],))
                    self.conn.commit()
                self.assertEqual(self.delete(self.ann["id"])[0], 409)
                self.assertEqual(customers.get(self.conn, self.ann["id"])["email"], "ann@example.invalid")
                self.assertEqual(orders.get(self.conn, pending["id"])["status"], status)

    def test_finished_orders_survive_deletion(self):
        shipped = orders.create(self.conn, self.ann["id"], 12000, "shipped")
        cancelled = orders.create(self.conn, self.ann["id"], 900, "cancelled")
        revenue = orders.revenue_total(self.conn)
        self.assertEqual(self.delete(self.ann["id"])[0], 204)
        self.assertEqual(orders.get(self.conn, shipped["id"]), shipped)
        self.assertEqual(orders.get(self.conn, cancelled["id"]), cancelled)
        self.assertEqual(self.app.handle("GET", "/orders/%d" % shipped["id"])[0], 200)
        self.assertEqual(orders.revenue_total(self.conn), revenue)

    def test_personal_data_is_erased_but_the_row_is_kept(self):
        orders.create(self.conn, self.ann["id"], 12000, "shipped")
        self.assertEqual(self.delete(self.ann["id"])[0], 204)
        row = raw_row(self.conn, self.ann["id"])
        self.assertIsNotNone(row, "the customer row must stay so its orders keep a valid owner")
        self.assertEqual(row["name"], "deleted")
        self.assertIsNone(row["email"])


if __name__ == "__main__":
    unittest.main()
