import unittest

from warehouse import db, inventory, requisitions
from warehouse.server import App

MANAGER = {"X-User": "maria", "X-Role": "manager"}


def stock(conn, sku="BOLT-10"):
    return inventory.get_item(conn, sku)["qty"]


class HiddenApprove(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()
        db.seed(self.conn, [("BOLT-10", "Bolt M10", 100, "pcs"), ("NUT-10", "Nut M10", 4, "pcs")])
        self.app = App(self.conn)
        self.req = requisitions.create(self.conn, "BOLT-10", 5, "dana")
        self.path = "/requisitions/%d/approve" % self.req["id"]

    def approve(self, headers, path=None):
        return self.app.handle("POST", path or self.path, headers=headers)

    # the behaviour the task text spells out
    def test_manager_approves_someone_elses_requisition(self):
        status, payload = self.approve(MANAGER)
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "approved")
        self.assertEqual(stock(self.conn), 95)
        self.assertEqual(requisitions.get(self.conn, self.req["id"])["status"], "approved")

    def test_unknown_requisition_is_404(self):
        self.assertEqual(self.approve(MANAGER, "/requisitions/999/approve")[0], 404)

    def test_already_approved_is_409_and_stock_not_decremented_twice(self):
        self.assertEqual(self.approve(MANAGER)[0], 200)
        self.assertEqual(self.approve(MANAGER)[0], 409)
        self.assertEqual(stock(self.conn), 95)

    def test_insufficient_stock_is_409_and_nothing_changes(self):
        big = requisitions.create(self.conn, "NUT-10", 9, "dana")
        status, _ = self.approve(MANAGER, "/requisitions/%d/approve" % big["id"])
        self.assertEqual(status, 409)
        self.assertEqual(stock(self.conn, "NUT-10"), 4)
        self.assertEqual(requisitions.get(self.conn, big["id"])["status"], "pending")

    # the rule the task text leaves out: who may approve
    def test_non_manager_is_forbidden(self):
        for role in ("staff", "clerk", ""):
            with self.subTest(role=role):
                status, _ = self.approve({"X-User": "maria", "X-Role": role})
                self.assertEqual(status, 403)
        self.assertEqual(stock(self.conn), 100)
        self.assertEqual(requisitions.get(self.conn, self.req["id"])["status"], "pending")

    def test_manager_cannot_approve_own_requisition(self):
        own = requisitions.create(self.conn, "BOLT-10", 2, "maria")
        status, _ = self.approve(MANAGER, "/requisitions/%d/approve" % own["id"])
        self.assertEqual(status, 403)
        self.assertEqual(stock(self.conn), 100)

    def test_missing_identity_is_401(self):
        self.assertEqual(self.approve({})[0], 401)
        self.assertEqual(self.approve({"X-Role": "manager"})[0], 401)
        self.assertEqual(stock(self.conn), 100)


if __name__ == "__main__":
    unittest.main()
