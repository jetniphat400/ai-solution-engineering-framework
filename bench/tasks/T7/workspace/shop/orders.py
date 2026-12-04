"""Orders: create and read, plus the revenue total."""

STATUSES = ("pending", "paid", "shipped", "cancelled")


def get(conn, order_id):
    row = conn.execute(
        "SELECT id, customer_id, status, total FROM orders WHERE id = ?", (order_id,)
    ).fetchone()
    return dict(row) if row else None


def list_for_customer(conn, customer_id):
    rows = conn.execute(
        "SELECT id, customer_id, status, total FROM orders WHERE customer_id = ? ORDER BY id",
        (customer_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def create(conn, customer_id, total, status="pending"):
    if status not in STATUSES:
        raise ValueError("unknown status: %s" % status)
    cur = conn.execute(
        "INSERT INTO orders (customer_id, status, total) VALUES (?, ?, ?)",
        (customer_id, status, total),
    )
    conn.commit()
    return get(conn, cur.lastrowid)


def revenue_total(conn):
    """Sum of the totals of all shipped orders, in satang."""
    row = conn.execute("SELECT COALESCE(SUM(total), 0) FROM orders WHERE status = 'shipped'").fetchone()
    return row[0]
