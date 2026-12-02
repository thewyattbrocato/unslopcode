import logging

log = logging.getLogger(__name__)


def apply_discount(order, rate):
    total = order.total * (1 - rate)
    log.debug("discounted %s to %s", order, total)
    return total
