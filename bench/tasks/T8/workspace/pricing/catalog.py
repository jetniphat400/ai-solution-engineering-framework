"""The product price list. Prices are integer satang."""

PRICES = {
    "TEA-250": 8900,
    "MUG-BLUE": 24500,
    "BAG-CANVAS": 39000,
    "CARD-GIFT": 12350,
}


def price(sku):
    """Unit price of a SKU in satang. Raises KeyError for an unknown SKU."""
    return PRICES[sku]
