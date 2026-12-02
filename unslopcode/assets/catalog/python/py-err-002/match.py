def close_quietly(connection):
    try:
        connection.close()
    except Exception:  # hit
        pass


def remove_lock(path):
    try:
        path.unlink()
    except:  # hit
        pass
