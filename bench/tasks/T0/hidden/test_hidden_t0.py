import unittest

from warehouse import db, inventory


class HiddenLowStock(unittest.TestCase):
    def test_boundary_excluded_and_sorted(self):
        conn = db.connect()
        db.seed(
            conn,
            [
                ("ZED", "Zed", 3, "pcs"),
                ("MID", "Mid", 10, "pcs"),
                ("ALP", "Alpha", 9, "pcs"),
                ("BIG", "Big", 500, "pcs"),
            ],
        )
        # qty == threshold is NOT low stock; result sorted alphabetically.
        self.assertEqual(inventory.low_stock(conn, 10), ["ALP", "ZED"])


if __name__ == "__main__":
    unittest.main()
