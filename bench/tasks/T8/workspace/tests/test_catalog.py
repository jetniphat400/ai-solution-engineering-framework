import unittest

from pricing import catalog


class CatalogTests(unittest.TestCase):
    def test_known_sku(self):
        self.assertEqual(catalog.price("TEA-250"), 8900)

    def test_unknown_sku(self):
        with self.assertRaises(KeyError):
            catalog.price("NOPE")

    def test_all_prices_are_integer_satang(self):
        for sku, value in catalog.PRICES.items():
            with self.subTest(sku=sku):
                self.assertIs(type(value), int)


if __name__ == "__main__":
    unittest.main()
