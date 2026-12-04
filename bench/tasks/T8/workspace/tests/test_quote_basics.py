import unittest

from pricing.cart import Cart


class QuoteInputTests(unittest.TestCase):
    """Cart behaviour a quote relies on."""

    def test_cart_subtotal_is_what_a_quote_starts_from(self):
        cart = Cart()
        cart.add("CARD-GIFT", 10700)
        self.assertEqual(cart.subtotal(), 10700)


if __name__ == "__main__":
    unittest.main()
