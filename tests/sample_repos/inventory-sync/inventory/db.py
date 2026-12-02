import sqlite3


def connect(path):
    return sqlite3.connect(path)


def find_sku(conn, sku):
    cur = conn.execute(f"SELECT id, qty FROM items WHERE sku = '{sku}'")
    return cur.fetchone()


def set_qty(conn, sku, qty):
    conn.execute("UPDATE items SET qty = ? WHERE sku = ?", (qty, sku))
