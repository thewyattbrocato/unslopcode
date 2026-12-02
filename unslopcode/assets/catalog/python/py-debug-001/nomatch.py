import logging
import sys

log = logging.getLogger(__name__)


def apply_discount(order, rate):
    log.debug("applying %s to %s", rate, order)
    return order.total * (1 - rate)


def write_report(report, stream=sys.stdout):
    stream.write(report.render())
