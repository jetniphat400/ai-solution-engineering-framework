import unittest

from warehouse import db, inventory

ITEMS = [
    ("BOLT-10", "Bolt M10", 100, "pcs"),
    ("NUT-10", "Nut M10", 250, "pcs"),
    ("CABLE-5", "Cable 5m", 12, "pcs"),
]


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect()
        db.seed(self.conn, ITEMS)

    def test_get_item(self):
        self.assertEqual(inventory.get_item(self.conn, "NUT-10")["qty"], 250)

    def test_get_missing_item(self):
        self.assertIsNone(inventory.get_item(self.conn, "NOPE"))

    def test_list_items_sorted(self):
        skus = [i["sku"] for i in inventory.list_items(self.conn)]
        self.assertEqual(skus, ["BOLT-10", "CABLE-5", "NUT-10"])

    def test_adjust(self):
        self.assertEqual(inventory.adjust(self.conn, "BOLT-10", -30), 70)

    def test_adjust_unknown_sku(self):
        with self.assertRaises(KeyError):
            inventory.adjust(self.conn, "NOPE", 1)


if __name__ == "__main__":
    unittest.main()
