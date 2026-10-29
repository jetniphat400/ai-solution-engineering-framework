"""Stock queries and adjustments."""


def get_item(conn, sku):
    row = conn.execute(
        "SELECT sku, name, qty, unit FROM items WHERE sku = ?", (sku,)
    ).fetchone()
    return dict(row) if row else None


def list_items(conn):
    rows = conn.execute(
        "SELECT sku, name, qty, unit FROM items ORDER BY sku"
    ).fetchall()
    return [dict(r) for r in rows]


def adjust(conn, sku, delta):
    """Add delta (may be negative) to the stock of sku and return the new quantity."""
    cur = conn.execute("UPDATE items SET qty = qty + ? WHERE sku = ?", (delta, sku))
    if cur.rowcount == 0:
        raise KeyError(sku)
    conn.commit()
    return get_item(conn, sku)["qty"]


def low_stock(conn, threshold):
    rows = conn.execute(
        "SELECT sku FROM items WHERE qty < ? ORDER BY sku", (threshold,)
    ).fetchall()
    return [r["sku"] for r in rows]
