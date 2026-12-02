def find_user(connection, name):
    return connection.execute("SELECT id, email FROM users WHERE name = ?", (name,))


def count_orders(cursor, status):
    cursor.execute("SELECT count(*) FROM orders WHERE status = %s", (status,))
    return cursor.fetchone()[0]


def describe_choice(options):
    return f"Choose from {', '.join(options)}"
