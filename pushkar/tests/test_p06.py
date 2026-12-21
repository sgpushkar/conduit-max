import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import AsyncMock

import pytest

from coordination.claims import Journal, Stale
from coordination.events import EventBus, channel, cursor, dispatch_due, sse
from coordination.evidence import Scope


RUN = Scope(run_id="run1", owner_id="owner")
OTHER = Scope(run_id="run1", owner_id="other")


@pytest.fixture
def journal():
    db = Journal()
    try:
        db.enqueue(RUN)
        yield db
    finally:
        db.close()


def test_dispatch_and_history_rollback_together(journal, monkeypatch):
    def fail(*args):
        raise RuntimeError
    monkeypatch.setattr(journal, "_append", fail)
    with pytest.raises(RuntimeError):
        journal.enqueue(Scope(run_id="run2", owner_id="owner"))
    with pytest.raises(RuntimeError):
        journal.claim(RUN, "a", 5)
    assert journal.due() == [RUN]
    assert len(journal.replay(RUN)) == 1


def test_competing_connections(tmp_path):
    path = tmp_path / "jobs.db"
    dbs = [Journal(path), Journal(path)]
    barrier = Barrier(2)

    def compete(i):
        barrier.wait(timeout=5)
        try:
            return dbs[i].claim(RUN, str(i), 10)
        except Stale:
            return None

    try:
        dbs[0].enqueue(RUN)
        with ThreadPoolExecutor(2) as pool:
            winners = list(filter(None, pool.map(compete, range(2))))
        assert len(winners) == 1
        assert dbs[1].due() == []
        assert dbs[0].save(winners[0], "completed") is None
        with pytest.raises(Stale):
            dbs[1].claim(RUN, "third", 10)
    finally:
        for db in dbs:
            db.close()


def test_recovery_and_heartbeat(tmp_path):
    path = tmp_path / "jobs.db"
    db = Journal(path, lambda: 0)
    db.enqueue(RUN)
    old = db.save(db.claim(RUN, "a", 2), "cloning")
    db.renew(old, 10)
    db.close()
    now = 3
    db = Journal(path, lambda: now)
    try:
        assert not db.due()
        now = 10
        assert db.due() == [RUN]
        new = db.claim(RUN, "a", 5)
        assert new.recovery and new.epoch > old.epoch
        with pytest.raises(Stale):
            db.save(old, "failed")
        assert db.replay(RUN, 3)[0].summary_redacted == "reclaimed"
    finally:
        db.close()


def test_revocation_and_revision(journal):
    first = journal.claim(RUN, "a", 5)
    current = journal.save(first, "cloning")
    with pytest.raises(Stale):
        journal.save(first, "failed")
    journal.revoke(RUN)
    journal.revoke(RUN)
    with pytest.raises(Stale):
        journal.save(current, "completed")
    assert journal.policy(RUN) == (False, True)
    assert len(journal.replay(RUN)) == 4


@pytest.mark.parametrize("ack", [True, False])
def test_cancellation_survives_save_and_expiry(journal, ack):
    journal.clock = lambda: 0
    lease = journal.claim(RUN, "a", 1)
    journal.cancel(RUN)
    assert journal.replay(RUN)[-1].summary_redacted == "cancel_requested"
    with pytest.raises(Stale):
        journal.save(lease, "completed")
    with pytest.raises(Stale):
        journal.renew(lease, 3)
    if ack:
        journal.cancel(RUN, acknowledged=lease)
    journal.clock = lambda: 2
    assert journal.due() == []
    journal.expire_cancellations()
    journal.cancel(RUN)
    assert journal.policy(RUN) == (True, False)
    assert journal.replay(RUN)[-1].state == "cancelled"
    assert len(journal.replay(RUN)) == 4


@pytest.mark.parametrize("waiting", [True, False])
def test_unclaimed_cancellation(journal, waiting):
    if waiting:
        journal.save(journal.claim(RUN, "a", 2), "awaiting_approval")
    journal.cancel(RUN)
    assert journal.replay(RUN)[-1].state == "cancelled"
    with pytest.raises(Stale):
        journal.claim(RUN, "a", 2)


def test_scope_and_history_checks(journal):
    for method in (journal.cancel, journal.replay, journal.revoke):
        with pytest.raises(PermissionError):
            method(OTHER)
    with pytest.raises(Stale):
        journal.replay(RUN, 2)
    journal._db.execute("DELETE FROM history")
    with pytest.raises(Stale):
        journal.replay(RUN)


@pytest.mark.parametrize("value", ["", "-1", "1.1", " 1", str(2**63)])
def test_invalid_cursor(value):
    with pytest.raises(ValueError):
        cursor(value)


@pytest.mark.asyncio
async def test_dispatch_failure_does_not_starve_other_runs(journal):
    journal.enqueue(Scope(run_id="run2", owner_id="owner"))
    submit = AsyncMock(side_effect=[OSError(), None])
    with pytest.raises(OSError):
        await dispatch_due(journal, submit)
    assert {call.args[0] for call in submit.await_args_list} == {"run1", "run2"}


@pytest.mark.asyncio
async def test_dispatch_retry(journal):
    submit = AsyncMock(side_effect=[OSError(), None])
    with pytest.raises(OSError):
        await dispatch_due(journal, submit)
    await dispatch_due(journal, submit)
    journal.claim(RUN, "a", 10)
    await dispatch_due(journal, submit)
    assert submit.await_count == 2
    assert submit.await_args_list[0] == submit.await_args_list[1]


async def allowed(scope):
    return scope == RUN


class Broker:
    def __init__(self):
        self.queue = asyncio.Queue()
        self.messages = []
        self.closed = False

    def pubsub(self):
        return self

    async def subscribe(self, key):
        self.key = key

    async def publish(self, key, seq):
        self.messages.append((key, seq))
        if key == self.key:
            self.queue.put_nowait({"data": seq})

    async def get_message(self, **kwargs):
        return await self.queue.get()

    async def aclose(self):
        self.closed = True


@pytest.mark.asyncio
async def test_remote_gap_duplicates_and_resume(journal):
    broker = Broker()
    stream = EventBus(journal, broker, 5).stream(RUN, allowed)
    first = await anext(stream)
    assert broker.key == channel(RUN) != channel(OTHER)
    assert sse(first).startswith("id: 1\nevent: run_event\n")
    sender = EventBus(journal, broker)
    with pytest.raises(Stale):
        await sender.notify(RUN, 2)
    lease = journal.claim(RUN, "worker-secret", 10)
    journal.save(lease, "cloning")
    for seq in (3, 3, 2):
        await sender.notify(RUN, seq)
    assert broker.messages == [(channel(RUN), n) for n in (3, 3, 2)]
    assert [e.seq for e in [await asyncio.wait_for(anext(stream), 1), await anext(stream)]] == [2, 3]
    await stream.aclose()
    assert broker.closed
    resumed = EventBus(journal).stream(RUN, allowed, "2")
    event = await anext(resumed)
    assert event.seq == 3 and "worker-secret" not in sse(event)
    await resumed.aclose()


@pytest.mark.asyncio
async def test_broker_outage_and_silent_refresh(journal):
    broker = Broker()
    broker.subscribe = broker.publish = AsyncMock(side_effect=OSError())
    bus = EventBus(journal, broker, 0.02)
    stream = bus.stream(RUN, allowed)
    await anext(stream)
    journal.claim(RUN, "a", 10)
    assert (await asyncio.wait_for(anext(stream), 1)).seq == 2
    await bus.notify(RUN, 2)
    await stream.aclose()
    assert broker.closed and not bus._listeners


@pytest.mark.asyncio
async def test_local_fanout_and_logout(journal):
    bus = EventBus(journal, poll_seconds=5)
    auth = AsyncMock(return_value=True)
    streams = [bus.stream(RUN, auth) for _ in range(2)]
    for stream in streams:
        await anext(stream)
    lease = journal.claim(RUN, "a", 10)
    journal.save(lease, "cloning")
    await bus.notify(RUN, 3)
    for stream in streams:
        assert (await asyncio.wait_for(anext(stream), 1)).seq == 2
    auth.return_value = False
    for stream in streams:
        with pytest.raises(StopAsyncIteration):
            await anext(stream)
    assert not bus._listeners
    with pytest.raises(PermissionError):
        await anext(bus.stream(OTHER, allowed))
