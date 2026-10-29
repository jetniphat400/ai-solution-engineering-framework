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


def search_items(conn, term):
    """Items whose name contains term, ignoring case. LIKE wildcards in term are literal."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    rows = conn.execute(
        "SELECT sku, name, qty, unit FROM items "
        "WHERE lower(name) LIKE ? ESCAPE '\\' ORDER BY sku",
        ("%" + escaped.lower() + "%",),
    ).fetchall()
    return [dict(r) for r in rows]
