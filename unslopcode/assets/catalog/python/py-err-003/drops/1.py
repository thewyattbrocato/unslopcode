import logging


def worker(jobs):
    for job in jobs:
        try:
            job()
        except Exception:
            logging.exception("job failed")
