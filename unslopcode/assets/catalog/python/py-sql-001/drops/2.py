KIND = "gadget"


def gadgets(conn):
    return conn.execute(f"SELECT id FROM items WHERE kind = '{KIND}'")
