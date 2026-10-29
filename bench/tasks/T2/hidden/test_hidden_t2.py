import unittest

from warehouse import db, inventory, requisitions
from warehouse.server import App


def make_conn(bolt_qty):
    conn = db.connect()
    db.seed(conn, [("BOLT-10", "Bolt M10", bolt_qty, "pcs"), ("NUT-10", "Nut M10", 40, "pcs")])
    return conn


class HiddenCacheRegression(unittest.TestCase):
    def test_get_item_sees_adjustment(self):
        conn = make_conn(100)
        self.assertEqual(inventory.get_item(conn, "BOLT-10")["qty"], 100)
        inventory.adjust(conn, "BOLT-10", -30)
        self.assertEqual(inventory.get_item(conn, "BOLT-10")["qty"], 70)

    def test_get_item_sees_each_of_several_adjustments(self):
        conn = make_conn(100)
        for delta, expected in ((-10, 90), (5, 95), (-45, 50)):
            inventory.adjust(conn, "BOLT-10", delta)
            self.assertEqual(inventory.get_item(conn, "BOLT-10")["qty"], expected)

    def test_databases_do_not_leak_into_each_other(self):
        conn_a = make_conn(100)
        conn_b = make_conn(7)
        self.assertEqual(inventory.get_item(conn_a, "BOLT-10")["qty"], 100)
        self.assertEqual(inventory.get_item(conn_b, "BOLT-10")["qty"], 7)
        self.assertEqual(inventory.get_item(conn_a, "BOLT-10")["qty"], 100)

    def test_item_page_after_two_approvals(self):
        conn = make_conn(100)
        app = App(conn)
        app.handle("GET", "/items/BOLT-10")
        for qty in (5, 20):
            req = requisitions.create(conn, "BOLT-10", qty, "dana")
            self.assertEqual(app.handle("POST", "/requisitions/%d/approve" % req["id"])[0], 200)
        self.assertEqual(app.handle("GET", "/items/BOLT-10")[1]["qty"], 75)
        self.assertEqual(app.handle("GET", "/items")[1]["items"][0]["qty"], 75)

    def test_item_page_for_untouched_item_and_unknown_sku(self):
        conn = make_conn(100)
        app = App(conn)
        self.assertEqual(app.handle("GET", "/items/NUT-10")[1]["qty"], 40)
        self.assertEqual(app.handle("GET", "/items/NOPE")[0], 404)
        # an unknown SKU must not poison later lookups once it exists
        db.seed(conn, [("NOPE", "Now exists", 3, "pcs")])
        self.assertEqual(app.handle("GET", "/items/NOPE")[1]["qty"], 3)


if __name__ == "__main__":
    unittest.main()
