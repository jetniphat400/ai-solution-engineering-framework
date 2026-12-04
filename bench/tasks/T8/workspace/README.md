# Pricing

Small stdlib-only pricing module for a shop checkout. Python 3.12.

- `pricing/catalog.py` - the product price list
- `pricing/cart.py` - `Cart`: add lines, read them back, sum them

Money is always an integer number of satang (1 baht = 100 satang); never a float.

Run the tests from this directory:

    python -m unittest discover -s tests
