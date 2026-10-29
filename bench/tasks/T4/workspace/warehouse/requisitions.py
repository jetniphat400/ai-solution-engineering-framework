"""Stock requisitions: create, read, approve."""
from . import inventory


def get(conn, req_id):
    row = conn.execute(
        "SELECT id, sku, qty, requester, status FROM requisitions WHERE id = ?",
        (req_id,),
    ).fetchone()
    return dict(row) if row else None


def list_all(conn):
    rows = conn.execute(
        "SELECT id, sku, qty, requester, status FROM requisitions ORDER BY id"
    ).fetchall()
    return [dict(r) for r in rows]


def create(conn, sku, qty, requester):
    cur = conn.execute(
        "INSERT INTO requisitions (sku, qty, requester) VALUES (?, ?, ?)",
        (sku, qty, requester),
    )
    conn.commit()
    return get(conn, cur.lastrowid)


def approve(conn, req_id):
    """Mark a pending requisition approved and take its quantity out of stock."""
    req = get(conn, req_id)
    if req is None:
        raise KeyError(req_id)
    if req["status"] != "pending":
        raise ValueError("requisition is not pending")
    inventory.adjust(conn, req["sku"], -req["qty"])
    conn.execute("UPDATE requisitions SET status = 'approved' WHERE id = ?", (req_id,))
    conn.commit()
    return get(conn, req_id)
