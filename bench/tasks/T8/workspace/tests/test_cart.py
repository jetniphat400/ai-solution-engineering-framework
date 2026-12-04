import unittest

from pricing.cart import Cart


class CartTests(unittest.TestCase):
    def test_empty_cart(self):
        cart = Cart()
        self.assertEqual(cart.lines(), [])
        self.assertEqual(cart.subtotal(), 0)

    def test_subtotal_sums_price_times_qty(self):
        cart = Cart()
        cart.add("TEA-250", 8900, 2)
        cart.add("MUG-BLUE", 24500)
        self.assertEqual(cart.subtotal(), 42300)
        self.assertEqual(cart.lines(), [("TEA-250", 8900, 2), ("MUG-BLUE", 24500, 1)])

    def test_rejects_float_prices_and_bad_quantities(self):
        cart = Cart()
        with self.assertRaises(ValueError):
            cart.add("TEA-250", 89.5)
        with self.assertRaises(ValueError):
            cart.add("TEA-250", 8900, 0)


if __name__ == "__main__":
    unittest.main()
