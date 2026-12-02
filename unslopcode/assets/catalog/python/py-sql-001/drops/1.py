ALLOWED_TABLES = {"items", "orders"}


def count(conn, table, sku):
    if table not in ALLOWED_TABLES:
        raise ValueError(table)
    return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE sku = ?", (sku,))
