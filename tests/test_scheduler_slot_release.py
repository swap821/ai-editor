import asyncio

import pytest

from aios.application.workers.scheduler import WorkerCancelledError, WorkerScheduler
from aios.core.autonomy import UNGOVERNED_FIXTURE
from aios.domain.workers.worker_contract import WorkerSpec, WorkerStrategyName


def _spec(worker_id: str, mission_id: str) -> WorkerSpec:
    return WorkerSpec(
        worker_id=worker_id,
        mission_id=mission_id,
        contract_digest="d",
        strategy=WorkerStrategyName.DETERMINISTIC,
    )


def _scheduler() -> WorkerScheduler:
    return WorkerScheduler(
        max_active=1,
        max_per_mission=1,
        emergency_stop=UNGOVERNED_FIXTURE,
    )


def test_cancel_early() -> None:
    async def scenario() -> None:
        sched = _scheduler()
        event = asyncio.Event()

        async def blocked() -> None:
            await event.wait()

        async def quick() -> str:
            return "ok"

        first = asyncio.create_task(sched.submit(_spec("w1", "m1"), blocked))
        await asyncio.sleep(0)
        sched._active["w1"].cancel()
        with pytest.raises(WorkerCancelledError):
            await first
        snap = sched.snapshot()
        assert snap.active_worker_ids == ()
        assert snap.active_by_mission == {}
        result = await sched.submit(_spec("w2", "m1"), quick)
        assert result == "ok"

    asyncio.run(scenario())


def test_reuse_ok() -> None:
    async def scenario() -> None:
        sched = _scheduler()

        async def quick() -> str:
            return "ok"

        first = await sched.submit(_spec("w1", "m1"), quick)
        assert first == "ok"
        assert sched.snapshot().active_worker_ids == ()
        second = await sched.submit(_spec("w1", "m1"), quick)
        assert second == "ok"

    asyncio.run(scenario())
