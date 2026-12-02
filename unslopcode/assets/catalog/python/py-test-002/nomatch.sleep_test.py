# Agent-written fixture. Named *_test.py so the rule's test-file glob applies.
import asyncio
import time


def test_worker_finishes(worker):
    worker.start()
    assert worker.wait_done(timeout=5)


def test_yields_once(scheduler):
    time.sleep(0)
    assert scheduler.ticks == 1


async def test_yields_to_loop(loop_counter):
    await asyncio.sleep(0)
    assert loop_counter.turns == 1


def test_retry_backoff(fake_clock, client):
    client.send()
    fake_clock.advance(0.5)
    assert client.retries == 1
