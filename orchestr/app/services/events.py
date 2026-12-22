import asyncio
import hashlib
from collections import defaultdict
from typing import AsyncIterator
from app.models.schemas import Run
from app.security.disclosure import stream_snapshot


class RunEventBus:
    """In-process pub/sub event bus for SSE run telemetry streaming."""

    def __init__(self):
        self._subscribers: dict[str, set[asyncio.Queue[str]]] = defaultdict(set)

    def publish(self, run: Run) -> None:
        queues = self._subscribers.get(run.id)
        if not queues:
            return
        payload = stream_snapshot(run)
        for q in list(queues):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                pass

    async def subscribe(self, run_id: str, initial: Run | None = None) -> AsyncIterator[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=32)
        self._subscribers[run_id].add(q)
        try:
            if initial is not None:
                yield stream_snapshot(initial)
            while True:
                try:
                    data = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield data
                except asyncio.TimeoutError:
                    yield ""  # keepalive heartbeat
        finally:
            subs = self._subscribers.get(run_id)
            if subs is not None:
                subs.discard(q)
                if not subs:
                    self._subscribers.pop(run_id, None)


async def durable_events(store, run_id, authorize, last_id="", interval=1.0):
    """A reconnect always reads current committed state, including transition history."""
    while True:
        run = await store.get(run_id)
        if run is None or not await authorize(run):
            return
        payload = stream_snapshot(run)
        cursor = hashlib.sha256(payload.encode()).hexdigest()
        if cursor != last_id:
            yield f"id: {cursor}\nevent: run\ndata: {payload}\n\n"
            last_id = cursor
        else:
            yield ": keepalive\n\n"
        await asyncio.sleep(interval)


event_bus = RunEventBus()
