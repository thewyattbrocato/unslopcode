import logging

log = logging.getLogger(__name__)


def push_orders(client):
    try:
        client.push()
    except Exception as error:  # hit
        log.warning("push failed: %s", error)
        return False
    return True


def refresh(cache):
    try:
        cache.refresh()
    except BaseException:  # hit
        return None
    return cache
