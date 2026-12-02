import contextlib
import logging

log = logging.getLogger(__name__)


def remove_lock(path):
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def remove_cache(path):
    with contextlib.suppress(FileNotFoundError):
        path.unlink()


def close_connection(connection):
    try:
        connection.close()
    except Exception:
        log.exception("closing %s failed", connection)
