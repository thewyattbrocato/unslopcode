import logging

log = logging.getLogger(__name__)


class SyncError(Exception):
    pass


def push_orders(client):
    try:
        client.push()
    except ConnectionError as error:
        raise SyncError("orders upstream unreachable") from error


def run_job(job):
    try:
        job.run()
    except Exception:
        log.exception("job %s failed", job)


def run_step(step):
    try:
        step()
    except Exception:
        step.rollback()
        raise
