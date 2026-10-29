"""Pricing for requisition invoices."""

TAX = {"TH": 0.07, "SG": 0.09, "MY": 0.06}
DEFAULT_TAX = 0.07
HAZMAT_FEE = 0.07


def discount_rate(customer_type, category, qty):
    """Combined discount for one line, as a fraction (0.15 means 15%)."""
    if category == "clearance":
        return 0.0
    if customer_type == "staff":
        return 0.05 if category == "hazmat" else 0.15
    if customer_type == "partner":
        return 0.15 if qty >= 100 else 0.10
    if qty >= 100:
        return 0.10
    if qty >= 50:
        return 0.05
    return 0.0


def _line_amounts(item, qty, customer):
    """Return (subtotal, discount, net) for one line, before tax."""
    category = item.get("category", "general")
    subtotal = item["price"] * qty
    discount = round(subtotal * discount_rate(customer.get("type", "retail"), category, qty), 2)
    net = subtotal - discount
    if category == "hazmat":
        net = net + round(net * HAZMAT_FEE, 2)
    return subtotal, discount, net


def _tax_rate(customer):
    return TAX.get(customer.get("country", "TH"), DEFAULT_TAX)


def price_line(item, qty, customer):
    subtotal, discount, net = _line_amounts(item, qty, customer)
    tax = round(net * _tax_rate(customer), 2)
    return {
        "subtotal": round(subtotal, 2),
        "discount": discount,
        "tax": tax,
        "total": round(net + tax, 2),
    }


def invoice(lines, customer):
    # Tax is charged once on the invoice net, not per line.
    sub_total = 0
    disc_total = 0
    net_total = 0
    for item, qty in lines:
        subtotal, discount, net = _line_amounts(item, qty, customer)
        sub_total += subtotal
        disc_total += discount
        net_total += net
    tax = round(net_total * _tax_rate(customer), 2)
    return {
        "subtotal": round(sub_total, 2),
        "discount": round(disc_total, 2),
        "tax": tax,
        "total": round(net_total + tax, 2),
        "line_count": len(lines),
    }
