import asyncio

import pytest

from aios.application.workers.scheduler import WorkerCancelledError, WorkerScheduler
from aios.core.autonomy import UNGOVERNED_FIXTURE
from aios.domain.workers.worker_contract import WorkerSpec, WorkerStrategyName


def test_kill_running() -> None:
    async def scenario() -> None:
        scheduler = WorkerScheduler(
            max_active=1,
            max_per_mission=1,
            emergency_stop=UNGOVERNED_FIXTURE,
        )
        seen: list[str] = []

        async def runner() -> None:
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                seen.append("cancelled")
                raise

        spec = WorkerSpec(
            worker_id="w1",
            mission_id="m1",
            contract_digest="d1",
            strategy=WorkerStrategyName.DETERMINISTIC,
        )
        task = asyncio.create_task(scheduler.submit(spec, runner))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert scheduler.cancel_active() == 1
        with pytest.raises(WorkerCancelledError):
            await task
        await asyncio.sleep(0)
        assert seen == ["cancelled"]
        assert scheduler.snapshot().active == 0

    asyncio.run(scenario())


def test_queued_only() -> None:
    async def scenario() -> None:
        scheduler = WorkerScheduler(
            max_active=1,
            max_per_mission=1,
            emergency_stop=UNGOVERNED_FIXTURE,
        )
        release = asyncio.Event()

        async def runner_one() -> str:
            await release.wait()
            return "one"

        async def runner_two() -> str:
            return "two"

        spec_one = WorkerSpec(
            worker_id="w1",
            mission_id="m1",
            contract_digest="d1",
            strategy=WorkerStrategyName.DETERMINISTIC,
        )
        spec_two = WorkerSpec(
            worker_id="w2",
            mission_id="m2",
            contract_digest="d2",
            strategy=WorkerStrategyName.DETERMINISTIC,
        )
        task_one = asyncio.create_task(scheduler.submit(spec_one, runner_one))
        await asyncio.sleep(0)
        task_two = asyncio.create_task(scheduler.submit(spec_two, runner_two))
        await asyncio.sleep(0)
        assert scheduler.cancel_queued() == 1
        with pytest.raises(WorkerCancelledError):
            await task_two
        assert not task_one.done()
        assert scheduler.snapshot().active == 1
        release.set()
        assert await task_one == "one"

    asyncio.run(scenario())
