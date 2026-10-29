"""Stock queries and adjustments."""

# Item lookups are hot (every page load), so results are kept per SKU.
_cache = {}


def get_item(conn, sku):
    if sku in _cache:
        return dict(_cache[sku])
    row = conn.execute(
        "SELECT sku, name, qty, unit FROM items WHERE sku = ?", (sku,)
    ).fetchone()
    if row is None:
        return None
    _cache[sku] = dict(row)
    return dict(row)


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
