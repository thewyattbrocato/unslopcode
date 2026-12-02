import asyncio
import time


def read_file(path):
    time.sleep(0.1)
    with open(path) as handle:
        return handle.read()


async def handler(path):
    await asyncio.sleep(1)
    data = await asyncio.to_thread(read_file, path)
    process = await asyncio.create_subprocess_exec("ls")
    await process.wait()

    def helper():
        time.sleep(1)

    return data, helper
