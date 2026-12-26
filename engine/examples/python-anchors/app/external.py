# Values handed to code outside the program: named as external code, never an
# untraced end. A call the checker cannot resolve is not named external.
import asyncio
import json
import time


def save(payload: dict[str, str]) -> None:
    json.dumps(payload)


def remember(items: list[str], item: str) -> None:
    items.append(item)


def poke(thing, value: str) -> None:
    thing.anything(value)


def stamp() -> float:
    started = time.time()
    return started


def connect(url: str):
    # `notinstalled` is not installed: mypy names `Engine` after this module, its import names it outside.
    from notinstalled import Engine

    return Engine(url)


async def pause(delay: float) -> None:
    await asyncio.sleep(delay)


async def waited(job, limit: float) -> object:
    done = await asyncio.wait_for(job, limit)
    return done


async def later(first: float) -> None:
    task = asyncio.create_task(asyncio.sleep(first))
    await task


async def rebound(second: float) -> None:
    task = asyncio.create_task(asyncio.sleep(second))
    task = task or None
    await task


async def given(fourth) -> None:
    if fourth is None:
        fourth = asyncio.create_task(asyncio.sleep(1))
    await fourth


async def found(tasks: dict[str, asyncio.Task[None]], fifth: str) -> None:
    task = tasks.get(fifth)
    if task:
        await task


async def later_used(third: float) -> object:
    task = asyncio.create_task(asyncio.sleep(third))
    slept = await task
    return slept


async def named(waiting, bound: float) -> object:
    got = await asyncio.wait_for(fut=waiting, timeout=bound)
    return got


async def timed(waiting, bound: float) -> object:
    got = await asyncio.wait_for(waiting, timeout=bound)
    return got


async def fixed(waiting) -> object:
    got = await asyncio.wait_for(waiting, timeout=2.5)
    return got.get("label")
