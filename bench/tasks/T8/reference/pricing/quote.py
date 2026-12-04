"""Price quote for a cart. All amounts are integer satang; unit prices already include VAT."""

VAT_PERCENT = 7
PROMOS = {"SAVE10": 10}      # code -> percent off the VAT-inclusive subtotal


def _div_half_up(numerator, denominator):
    """numerator / denominator rounded half-up to an int (both positive or zero numerator)."""
    return (2 * numerator + denominator) // (2 * denominator)


def quote(cart, promo=None):
    """Return {"subtotal", "discount", "vat", "total"} in satang.

    discount = promo percent of the inclusive subtotal, half-up; total = subtotal - discount;
    vat = the VAT contained in total = total * 7 / 107, half-up."""
    if promo is not None and promo not in PROMOS:
        raise ValueError("unknown promo code: %s" % (promo,))
    subtotal = cart.subtotal()
    discount = _div_half_up(subtotal * PROMOS[promo], 100) if promo is not None else 0
    total = subtotal - discount
    vat = _div_half_up(total * VAT_PERCENT, 100 + VAT_PERCENT)
    return {"subtotal": subtotal, "discount": discount, "vat": vat, "total": total}
