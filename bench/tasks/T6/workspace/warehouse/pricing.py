"""Pricing for requisition invoices."""

TAX = {"TH": 0.07, "SG": 0.09, "MY": 0.06}


def price_line(item, qty, customer):
    # item: {"price": float, "category": str}; customer: {"type": str, "country": str}
    price = item["price"]
    cat = item.get("category", "general")
    ctype = customer.get("type", "retail")
    sub = price * qty
    rate = 0
    if ctype == "staff":
        if cat != "hazmat":
            rate = 0.15
        else:
            rate = 0.05
    elif ctype == "partner":
        rate = 0.10
        if qty >= 100:
            rate = rate + 0.05
    else:
        if qty >= 100:
            rate = 0.10
        elif qty >= 50:
            rate = 0.05
    if cat == "clearance":
        rate = 0
    disc = round(sub * rate, 2)
    net = sub - disc
    if cat == "hazmat":
        net = net + round(net * 0.07, 2)  # handling fee
    t = TAX.get(customer.get("country", "TH"), 0.07)
    tax = round(net * t, 2)
    return {
        "subtotal": round(sub, 2),
        "discount": disc,
        "tax": tax,
        "total": round(net + tax, 2),
    }


def invoice(lines, customer):
    # lines: list of (item, qty). Tax is charged once on the invoice net.
    sub_total = 0
    disc_total = 0
    net_total = 0
    for item, qty in lines:
        ct = customer.get("type", "retail")
        r = 0.0
        if ct == "retail":
            if qty >= 100:
                r = 0.10
            elif qty >= 50:
                r = 0.05
        elif ct == "partner":
            r = 0.15 if qty >= 100 else 0.10
        elif ct == "staff":
            r = 0.05 if item.get("category") == "hazmat" else 0.15
        else:
            if qty >= 100:
                r = 0.10
            elif qty >= 50:
                r = 0.05
        if item.get("category") == "clearance":
            r = 0.0
        s = item["price"] * qty
        d = round(s * r, 2)
        n = s - d
        if item.get("category") == "hazmat":
            n = n + round(n * 0.07, 2)
        sub_total += s
        disc_total += d
        net_total += n
    t = TAX.get(customer.get("country", "TH"), 0.07)
    tax = round(net_total * t, 2)
    return {
        "subtotal": round(sub_total, 2),
        "discount": round(disc_total, 2),
        "tax": tax,
        "total": round(net_total + tax, 2),
        "line_count": len(lines),
    }
