"""Customers: create, read, delete (anonymise)."""

OPEN_STATUSES = ("pending", "paid")


class HasOpenOrders(Exception):
    """The customer still has a pending or paid order."""


def get(conn, customer_id):
    row = conn.execute(
        "SELECT id, name, email FROM customers WHERE id = ? AND deleted_at IS NULL", (customer_id,)
    ).fetchone()
    return dict(row) if row else None


def list_all(conn):
    rows = conn.execute(
        "SELECT id, name, email FROM customers WHERE deleted_at IS NULL ORDER BY id"
    ).fetchall()
    return [dict(r) for r in rows]


def create(conn, name, email=None):
    cur = conn.execute("INSERT INTO customers (name, email) VALUES (?, ?)", (name, email))
    conn.commit()
    return get(conn, cur.lastrowid)


def delete(conn, customer_id):
    """Anonymise a customer that has no open order; the row stays so finished orders keep a valid owner."""
    if get(conn, customer_id) is None:
        raise KeyError(customer_id)
    open_orders = conn.execute(
        "SELECT COUNT(*) FROM orders WHERE customer_id = ? AND status IN ('pending', 'paid')",
        (customer_id,),
    ).fetchone()[0]
    if open_orders:
        raise HasOpenOrders(customer_id)
    conn.execute(
        "UPDATE customers SET name = 'deleted', email = NULL, deleted_at = CURRENT_TIMESTAMP WHERE id = ?",
        (customer_id,),
    )
    conn.commit()
