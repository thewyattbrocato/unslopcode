import asyncio
import time


def slow():
    time.sleep(1)


async def main():
    await asyncio.to_thread(slow)
