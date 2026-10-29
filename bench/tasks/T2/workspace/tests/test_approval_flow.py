import unittest

from warehouse import db, requisitions
from warehouse.server import App

ITEMS = [("BOLT-10", "Bolt M10", 100, "pcs")]


class ApprovalFlowTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()
        db.seed(self.conn, ITEMS)
        self.app = App(self.conn)

    def test_item_page_reflects_approved_requisition(self):
        self.assertEqual(self.app.handle("GET", "/items/BOLT-10")[1]["qty"], 100)
        req = requisitions.create(self.conn, "BOLT-10", 5, "dana")
        status, _ = self.app.handle("POST", "/requisitions/%d/approve" % req["id"])
        self.assertEqual(status, 200)
        self.assertEqual(self.app.handle("GET", "/items/BOLT-10")[1]["qty"], 95)

    def test_stock_list_reflects_approved_requisition(self):
        req = requisitions.create(self.conn, "BOLT-10", 5, "dana")
        self.app.handle("POST", "/requisitions/%d/approve" % req["id"])
        items = self.app.handle("GET", "/items")[1]["items"]
        self.assertEqual(items[0]["qty"], 95)

    def test_approving_twice_is_a_conflict(self):
        req = requisitions.create(self.conn, "BOLT-10", 5, "dana")
        path = "/requisitions/%d/approve" % req["id"]
        self.assertEqual(self.app.handle("POST", path)[0], 200)
        self.assertEqual(self.app.handle("POST", path)[0], 409)


if __name__ == "__main__":
    unittest.main()
