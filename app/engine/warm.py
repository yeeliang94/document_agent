"""A job's sandbox kept open for a while after its run ends, so a follow-up carries on in it instead of starting over.

Without this, a follow-up such as "add a column" opened a new sandbox, uploaded the packet and the saved outputs again
and re-read the scans: 33 seconds before its first step, and 7.5 minutes for a one-column change.

A run that ends parks its sandbox here, with what it uploaded. The next run of the same job within KEEP_MINUTES takes
it back: it uploads only what changed and tells the agent its files are where it left them. OpenAI deletes a sandbox
after 20 idle minutes by itself, so a parked one is given up a little before that, and one left behind when the app
stops goes away on its own.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import time
from dataclasses import dataclass, field
from pathlib import Path

from .sandbox import Sandbox

KEEP_MINUTES = 18  # OpenAI deletes an idle sandbox after 20 minutes; it is given up before then


@dataclass
class Parked:
    box: Sandbox
    memory: str
    uploads: dict[str, tuple[str, str]] = field(default_factory=dict)  # name: (fingerprint, path in the sandbox)
    outputs: str = ''  # fingerprint of the saved outputs the sandbox's outputs folder matches; '' if it may not
    until: float = 0.0
    wanted: bool = False  # set by the run once it ends well, so the sandbox is kept for the next one
    changed: list[str] = field(default_factory=list)  # inputs uploaded again that no agent has been told of yet
    worked: bool = False  # an agent has worked in it; one kept from a run paused while setting up has none to resume
    timer: asyncio.Task | None = None


_parked: dict[str, Parked] = {}


def fingerprint(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def outputs_fingerprint(folder: Path) -> str:
    """One fingerprint for a whole outputs folder: every file's path and contents."""
    digest = hashlib.sha256()
    if folder.exists():
        for path in sorted(p for p in folder.rglob('*') if p.is_file()):
            digest.update(path.relative_to(folder).as_posix().encode() + b'\0')
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def park(key: str, parked: Parked) -> None:
    """Keep a job's sandbox for its next run; one parked earlier for the same job is given up."""
    earlier = _parked.pop(key, None)
    if earlier and earlier.box.id != parked.box.id:
        _give_up_later(earlier)
    parked.until = time.monotonic() + KEEP_MINUTES * 60
    parked.timer = asyncio.get_running_loop().create_task(_expire(key, parked))
    _parked[key] = parked


async def take(key: str, memory: str) -> Parked | None:
    """The job's parked sandbox if it is still there and has the memory asked for; it is no longer parked."""
    parked = _parked.pop(key, None)
    if parked is None:
        return None
    if parked.timer:
        parked.timer.cancel()
    if parked.memory != memory or time.monotonic() >= parked.until:
        await delete(parked.box)
        return None
    try:
        alive = await parked.box.status() not in ('expired', 'deleted')
    except asyncio.CancelledError:  # the run was paused or stopped meanwhile: it stays parked for the next one
        park(key, parked)
        raise
    except Exception:
        alive = False
    if not alive:
        await delete(parked.box)
        return None
    return parked


def is_parked(key: str) -> bool:
    return key in _parked


async def delete(box: Sandbox) -> None:
    with contextlib.suppress(Exception):
        await box.client.containers.delete(box.id)


async def _expire(key: str, parked: Parked) -> None:
    await asyncio.sleep(max(0.0, parked.until - time.monotonic()))
    if _parked.get(key) is parked:
        del _parked[key]
        await delete(parked.box)


def _give_up_later(parked: Parked) -> None:
    if parked.timer:
        parked.timer.cancel()
    asyncio.get_running_loop().create_task(delete(parked.box))


def drop(key: str) -> None:
    """Give up a job's parked sandbox now: the job was deleted, and its files in the sandbox go with it."""
    parked = _parked.pop(key, None)
    if parked and parked.timer:  # called from any thread; the sandbox belongs to the loop its timer runs on
        with contextlib.suppress(RuntimeError):  # the app is stopping, which gives up every sandbox itself
            parked.timer.get_loop().call_soon_threadsafe(_give_up_later, parked)


async def close_all() -> None:
    """Delete every parked sandbox: the app is stopping."""
    parked = list(_parked.values())
    _parked.clear()
    for one in parked:
        if one.timer:
            one.timer.cancel()
    await asyncio.gather(*(delete(one.box) for one in parked))
