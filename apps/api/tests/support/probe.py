"""TEMPORARY: says which tasks are left when a test's event loop is torn down, and where they wait when that hangs."""

import asyncio
import asyncio.runners
import os
from pathlib import Path
from typing import Any

SECONDS = 10.0
OUT = Path(os.environ.get("PROBE_OUT", "probe"))
_real: Any = asyncio.runners._cancel_all_tasks  # type: ignore[attr-defined]
about = {"test": ""}


def write(kind: str, *lines: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / f"{kind}-{os.getpid()}.log").open("a", encoding="utf-8") as file:
        file.write("\n".join(lines) + "\n")


def where(task: asyncio.Task[Any]) -> list[str]:
    said = [f"  task {task.get_name()} cancelling={task.cancelling()}"]
    each: Any = task.get_coro()
    while each is not None:
        frame = getattr(each, "cr_frame", None) or getattr(each, "gi_frame", None)
        if frame is not None:
            file = "/".join(frame.f_code.co_filename.split("/")[-3:])
            said.append(f"    {file}:{frame.f_lineno} {frame.f_code.co_name}")
        following = getattr(each, "cr_await", None) or getattr(each, "gi_yieldfrom", None)
        if following is None or not hasattr(following, "cr_frame"):
            said.append(f"    waits for {type(following).__name__}")
        if following is None:
            break
        each = following
    return said


def _watched(loop: asyncio.AbstractEventLoop) -> None:
    left = asyncio.all_tasks(loop)
    if not left:
        write("clean", about["test"])
        return
    before = [line for task in left for line in where(task)]
    write("left", f"LEFT {len(left)} {about['test']}", *before)
    hung: list[str] = []

    def look() -> None:
        going = [task for task in asyncio.all_tasks(loop) if not task.done()]
        now = [line for task in going for line in where(task)]
        write("hung", f"HUNG {about['test']}", " when the teardown began:", *before, " ten seconds later:", *now, "")
        hung.append(about["test"])
        for task in going:
            task.cancel()

    timer = loop.call_later(SECONDS, look)
    try:
        _real(loop)
    finally:
        timer.cancel()
    if hung:
        raise AssertionError(f"The teardown hung: {hung}")


def watch() -> None:
    asyncio.runners._cancel_all_tasks = _watched  # type: ignore[attr-defined]
