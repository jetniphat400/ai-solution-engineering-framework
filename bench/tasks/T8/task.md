Add `quote(cart, promo=None)` in `pricing/quote.py`. It returns a dict with the integer satang amounts `subtotal`, `discount`, `vat` and `total` for the cart.

The only promo code is `SAVE10`, which gives 10% off; any other code raises `ValueError`. VAT is 7%.

Add tests in `tests/`.
