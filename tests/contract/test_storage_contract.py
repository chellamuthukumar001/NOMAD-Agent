"""Contract tests shared across SQLite (Phase 1-3) and PostgreSQL (Phase 4) backends."""

from __future__ import annotations

import pytest

from aegis.core.errors import StorageError
from aegis.core.models import (
    BudgetUsage,
    Message,
    Task,
    TaskBudget,
    TaskCheckpoint,
    TaskStatus,
    TraceEvent,
    TraceKind,
)
from aegis.storage.sqlite import SQLiteStorage


@pytest.fixture
async def storage(tmp_path):
    store = SQLiteStorage(tmp_path / "contract.db")
    await store.init()
    try:
        yield store
    finally:
        await store.close()


async def test_task_crud_and_filtering(storage: SQLiteStorage) -> None:
    t1 = Task(user_id="u1", goal="first task", budget=TaskBudget(max_steps=5))
    t2 = Task(user_id="u2", goal="second task", budget=TaskBudget(max_steps=5))
    await storage.create_task(t1)
    await storage.create_task(t2)

    loaded = await storage.get_task(t1.id)
    assert loaded is not None
    assert loaded.goal == "first task"
    assert loaded.status == TaskStatus.QUEUED

    t1.status = TaskStatus.DONE
    t1.result_summary = "finished"
    await storage.update_task(t1)
    updated = await storage.get_task(t1.id)
    assert updated is not None
    assert updated.status == TaskStatus.DONE
    assert updated.result_summary == "finished"

    u1_tasks = await storage.list_tasks(user_id="u1")
    assert [t.id for t in u1_tasks] == [t1.id]

    done_tasks = await storage.list_tasks(status=TaskStatus.DONE)
    assert [t.id for t in done_tasks] == [t1.id]


async def test_duplicate_task_rejected(storage: SQLiteStorage) -> None:
    t = Task(user_id="u1", goal="dup")
    await storage.create_task(t)
    with pytest.raises(StorageError):
        await storage.create_task(t)


async def test_checkpoints_ordered_and_latest(storage: SQLiteStorage) -> None:
    t = Task(user_id="u1", goal="ckpt")
    await storage.create_task(t)

    c0 = TaskCheckpoint(
        task_id=t.id,
        seq=0,
        status=TaskStatus.PLANNING,
        messages=[Message(role="user", content="hi")],
        usage=BudgetUsage(steps=0),
    )
    c1 = TaskCheckpoint(
        task_id=t.id,
        seq=1,
        status=TaskStatus.RUNNING,
        messages=[Message(role="user", content="hi"), Message(role="assistant", content="working")],
        usage=BudgetUsage(steps=1, input_tokens=10, output_tokens=5),
        idempotency_keys=["abc"],
    )
    await storage.save_checkpoint(c0)
    await storage.save_checkpoint(c1)

    latest = await storage.get_latest_checkpoint(t.id)
    assert latest is not None
    assert latest.seq == 1
    assert latest.idempotency_keys == ["abc"]
    all_ckpts = await storage.list_checkpoints(t.id)
    assert [c.seq for c in all_ckpts] == [0, 1]


async def test_traces_append_and_monotonic_seq(storage: SQLiteStorage) -> None:
    t = Task(user_id="u1", goal="trace")
    await storage.create_task(t)

    assert await storage.next_trace_seq(t.id) == 0
    await storage.append_trace(
        TraceEvent(
            task_id=t.id,
            span_id="s1",
            seq=0,
            kind=TraceKind.TASK_STATE,
            data={"to": "planning"},
        )
    )
    assert await storage.next_trace_seq(t.id) == 1
    await storage.append_trace(
        TraceEvent(
            task_id=t.id,
            span_id="s2",
            seq=1,
            kind=TraceKind.MODEL_CALL,
            data={"model": "mock"},
            input_tokens=50,
            output_tokens=20,
        )
    )
    traces = await storage.list_traces(t.id)
    assert len(traces) == 2
    assert traces[1].kind == TraceKind.MODEL_CALL
    assert traces[1].input_tokens == 50
