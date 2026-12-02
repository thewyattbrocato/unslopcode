# Agent-written fixture. Named *_test.py so the rule's test-file glob applies.
import asyncio
import time


def test_worker_finishes(worker):
    worker.start()
    time.sleep(2)  # hit
    assert worker.done


def test_retry_backoff(client):
    client.send()
    time.sleep(0.5)  # hit
    assert client.retries == 1


async def test_queue_drains(queue):
    queue.close()
    await asyncio.sleep(1)  # hit
    assert queue.empty()
