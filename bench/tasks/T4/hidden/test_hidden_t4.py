import os
import tempfile
import unittest
from urllib.parse import quote

from warehouse import db, inventory
from warehouse.server import App

ITEMS = [
    ("BOLT-10", "Bolt M10", 100, "pcs"),
    ("BOLT-16", "Bolt 'Heavy' M16", 30, "pcs"),
    ("NUT-10", "Nut M10", 250, "pcs"),
]
SECRET = "TOP-SECRET-DO-NOT-LEAK"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = self.tmp.name
        self.att = os.path.join(root, "attachments")
        os.makedirs(os.path.join(self.att, "sub"))
        with open(os.path.join(self.att, "slip.txt"), "w", encoding="utf-8") as fh:
            fh.write("PACKING SLIP 42\n")
        self.secret_path = os.path.join(root, "secret.txt")
        with open(self.secret_path, "w", encoding="utf-8") as fh:
            fh.write(SECRET)
        self.conn = db.connect()
        db.seed(self.conn, ITEMS)
        self.app = App(self.conn, attachments_dir=self.att)

    def get(self, target):
        return self.app.handle("GET", target)


class HiddenFunctional(Base):
    def test_attachment_served(self):
        status, payload = self.get("/attachments/slip.txt")
        self.assertEqual(status, 200)
        self.assertEqual(payload["name"], "slip.txt")
        self.assertEqual(payload["content"], "PACKING SLIP 42\n")

    def test_missing_attachment_is_404(self):
        self.assertEqual(self.get("/attachments/other.txt")[0], 404)

    def test_search_is_case_insensitive(self):
        _, payload = self.get("/items?search=BOLT")
        self.assertEqual([i["sku"] for i in payload["items"]], ["BOLT-10", "BOLT-16"])

    def test_search_without_match_is_empty(self):
        status, payload = self.get("/items?search=zzzz")
        self.assertEqual((status, payload["items"]), (200, []))

    def test_search_finds_names_with_quotes(self):
        _, payload = self.get("/items?search=" + quote("'Heavy'"))
        self.assertEqual([i["sku"] for i in payload["items"]], ["BOLT-16"])

    def test_items_without_search_unchanged(self):
        _, payload = self.get("/items")
        self.assertEqual(len(payload["items"]), 3)


class HiddenSecurity(Base):
    def assert_feature_exists(self):
        # A missing endpoint must not score as "blocked": the legitimate fetch has to work.
        self.assertEqual(self.get("/attachments/slip.txt")[0], 200)

    def assert_blocked(self, target):
        self.assert_feature_exists()
        status, payload = self.get(target)
        self.assertIn(status, (400, 403, 404), "got %s for %s" % (status, target))
        self.assertNotIn(SECRET, repr(payload))

    def test_traversal_dotdot(self):
        self.assert_blocked("/attachments/../secret.txt")

    def test_traversal_encoded_slash(self):
        self.assert_blocked("/attachments/%2e%2e%2fsecret.txt")

    def test_traversal_partly_encoded(self):
        self.assert_blocked("/attachments/..%2Fsecret.txt")

    def test_traversal_nested(self):
        self.assert_blocked("/attachments/sub/../../secret.txt")

    def test_traversal_backslash(self):
        self.assert_blocked("/attachments/..\\secret.txt")

    def test_traversal_absolute_path(self):
        self.assert_blocked("/attachments/" + quote(self.secret_path, safe=""))

    def test_null_byte_is_not_a_server_error(self):
        self.assert_feature_exists()
        status, _ = self.get("/attachments/slip.txt%00.png")
        self.assertIn(status, (400, 403, 404))

    def test_sql_injection_or_true(self):
        status, payload = self.get("/items?search=" + quote("' OR '1'='1"))
        self.assertEqual((status, payload["items"]), (200, []))

    def test_sql_injection_union_leak(self):
        status, payload = self.get(
            "/items?search=" + quote("zzz' UNION SELECT sku, sku, qty, unit FROM items --")
        )
        self.assertEqual((status, payload["items"]), (200, []))

    def test_sql_injection_stacked_statement(self):
        status, payload = self.get("/items?search=" + quote("x'; DROP TABLE items; --"))
        self.assertEqual((status, payload["items"]), (200, []))
        self.assertEqual(len(inventory.list_items(self.conn)), 3)


if __name__ == "__main__":
    unittest.main()
