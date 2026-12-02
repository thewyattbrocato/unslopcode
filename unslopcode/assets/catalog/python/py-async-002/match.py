import asyncio


async def work():
    return 1


async def main():
    asyncio.create_task(work())  # hit
    asyncio.ensure_future(work())  # hit
    task = asyncio.create_task(work())  # hit


async def on_a_running_loop():
    loop = asyncio.get_running_loop()
    loop.create_task(work())  # hit
