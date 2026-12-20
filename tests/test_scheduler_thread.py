import asyncio
import threading
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any

from aios.application.workers.scheduler import WorkerCancelledError, WorkerScheduler
from aios.core.autonomy import UNGOVERNED_FIXTURE
from aios.domain.workers.worker_contract import WorkerSpec, WorkerStrategyName


def _serve(
    main: Callable[[], Coroutine[Any, Any, None]],
) -> tuple[asyncio.AbstractEventLoop, threading.Thread]:
    loop = asyncio.new_event_loop()
    loop.set_debug(True)
    thread = threading.Thread(
        target=loop.run_until_complete, args=(main(),), daemon=True
    )
    thread.start()
    return loop, thread


def _scheduler() -> WorkerScheduler:
    return WorkerScheduler(
        max_active=1,
        max_per_mission=1,
        emergency_stop=UNGOVERNED_FIXTURE,
    )


def _spec(worker_id: str, mission_id: str) -> WorkerSpec:
    return WorkerSpec(
        worker_id=worker_id,
        mission_id=mission_id,
        contract_digest="digest",
        strategy=WorkerStrategyName.DETERMINISTIC,
    )


def _runner(started: threading.Event) -> Callable[[], Awaitable[Any]]:
    async def run() -> None:
        asyncio.get_running_loop().call_soon(started.set)
        await asyncio.Event().wait()

    return run


def test_kill_thread() -> None:
    scheduler = _scheduler()
    started = threading.Event()
    seen: list[str] = []

    async def main() -> None:
        try:
            await scheduler.submit(_spec("w1", "m1"), _runner(started))
        except WorkerCancelledError:
            seen.append("cancelled")

    loop, thread = _serve(main)
    assert started.wait(5)
    assert WorkerScheduler.cancel_active_registered() == 1
    thread.join(5)
    assert not thread.is_alive()
    assert seen == ["cancelled"]
    assert scheduler.snapshot().active_worker_ids == ()
    loop.close()


def test_queued_thread() -> None:
    scheduler = _scheduler()
    started = threading.Event()
    queued = threading.Event()
    seen: list[str] = []

    async def second() -> None:
        try:
            await scheduler.submit(_spec("w2", "m2"), _runner(started))
        except WorkerCancelledError:
            seen.append("two")

    async def main() -> None:
        first = asyncio.ensure_future(
            scheduler.submit(_spec("w1", "m1"), _runner(started))
        )
        await asyncio.sleep(0)
        other = asyncio.ensure_future(second())
        await asyncio.sleep(0)
        queued.set()
        await other
        try:
            await first
        except WorkerCancelledError:
            seen.append("one")

    loop, thread = _serve(main)
    assert started.wait(5)
    assert queued.wait(5)
    assert WorkerScheduler.cancel_queued_registered() == 1
    assert WorkerScheduler.cancel_active_registered() == 1
    thread.join(5)
    assert not thread.is_alive()
    assert seen == ["two", "one"]
    loop.close()
