import asyncio


async def main(coro):
    task = asyncio.create_task(coro)
    return await task
