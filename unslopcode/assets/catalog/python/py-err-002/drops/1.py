def close(conn):
    try:
        conn.close()
    except Exception:
        pass  # cleanup: raising here would hide the first error
