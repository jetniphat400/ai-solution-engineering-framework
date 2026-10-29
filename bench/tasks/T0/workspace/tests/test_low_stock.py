import unittest

from warehouse import db, inventory


class LowStockTests(unittest.TestCase):
    def test_returns_skus_below_threshold(self):
        conn = db.connect()
        db.seed(conn, [("A", "Alpha", 5, "pcs"), ("B", "Beta", 50, "pcs")])
        self.assertEqual(inventory.low_stock(conn, 10), ["A"])


if __name__ == "__main__":
    unittest.main()
