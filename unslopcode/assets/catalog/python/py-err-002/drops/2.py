import os


def forget(path):
    try:
        os.remove(path)
    except Exception:
        pass  # the file may not exist, so any failure here is safe to ignore
