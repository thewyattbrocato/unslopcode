import asyncio

background = set()


async def work():
    return 1


async def main(jobs):
    task = asyncio.create_task(work())
    background.add(task)
    task.add_done_callback(background.discard)
    jobs.add(asyncio.create_task(work()))
    async with asyncio.TaskGroup() as group:
        group.create_task(work())
    return task
