def find_user(connection, name):
    return connection.execute(f"SELECT id, email FROM users WHERE name = '{name}'")  # hit


def delete_rows(connection, table, ident):
    query = "DELETE FROM " + table + " WHERE id = " + str(ident)  # hit
    connection.execute(query)


def count_orders(cursor, status):
    cursor.execute("SELECT count(*) FROM orders WHERE status = '%s'" % status)  # hit
    return cursor.fetchone()[0]
