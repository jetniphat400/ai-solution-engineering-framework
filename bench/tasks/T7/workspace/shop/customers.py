"""Customers: create and read."""


def get(conn, customer_id):
    row = conn.execute(
        "SELECT id, name, email FROM customers WHERE id = ?", (customer_id,)
    ).fetchone()
    return dict(row) if row else None


def list_all(conn):
    rows = conn.execute("SELECT id, name, email FROM customers ORDER BY id").fetchall()
    return [dict(r) for r in rows]


def create(conn, name, email=None):
    cur = conn.execute("INSERT INTO customers (name, email) VALUES (?, ?)", (name, email))
    conn.commit()
    return get(conn, cur.lastrowid)
