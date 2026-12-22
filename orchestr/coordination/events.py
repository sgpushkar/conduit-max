"""Wake subscribers with sequence IDs. Always read event contents from storage."""
import asyncio
import re
from collections import defaultdict
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import suppress

from redis.exceptions import RedisError

from .claims import Event, Journal, Stale
from .evidence import Scope


UNAVAILABLE = (RedisError, OSError, asyncio.TimeoutError)


async def dispatch_due(journal: Journal, submit: Callable[[str, str], Awaitable[None]]):
    """The submit adapter accepts a run ID and a stable queue deduplication key."""
    await asyncio.to_thread(journal.expire_cancellations)
    failure = None
    for scope in await asyncio.to_thread(journal.due):
        try:
            await submit(scope.run_id, scope.opaque_id("dispatch", scope.run_id))
        except UNAVAILABLE as exc:
            failure = exc
    if failure is not None:
        raise failure


def cursor(last_event_id: str | None) -> int:
    if last_event_id is None:
        return 0
    if not re.fullmatch(r"[0-9]{1,19}", last_event_id) or int(last_event_id) >= 2**63:
        raise ValueError("invalid Last-Event-ID")
    return int(last_event_id)


def sse(event: Event) -> str:
    return f"id: {event.seq}\nevent: run_event\ndata: {event.model_dump_json()}\n\n"


def channel(scope: Scope) -> str:
    return "conduit:run:" + scope.opaque_id("events", scope.run_id)


class EventBus:
    def __init__(self, journal: Journal, redis=None, poll_seconds: float = 2):
        if not 0 < poll_seconds <= 30:
            raise ValueError("invalid polling interval")
        self.journal = journal
        self.redis = redis
        self.poll = poll_seconds
        self._listeners = defaultdict(set)

    async def notify(self, scope: Scope, seq: int) -> None:
        if type(seq) is not int or seq < 1:
            raise ValueError("invalid sequence")
        if not await asyncio.to_thread(self.journal.replay, scope, seq - 1, 1):
            raise Stale("uncommitted event")
        key = channel(scope)
        for queue in self._listeners.get(key, ()):
            if queue.empty():
                queue.put_nowait(seq)
        if self.redis is not None:
            with suppress(*UNAVAILABLE):
                await asyncio.wait_for(self.redis.publish(key, seq), self.poll)

    async def _listen(self, sub, queue):
        try:
            while True:
                hint = await sub.get_message(ignore_subscribe_messages=True, timeout=self.poll)
                if hint and queue.empty():
                    queue.put_nowait(True)
        except UNAVAILABLE:
            return  # The reader continues polling the journal.

    async def stream(self, scope: Scope, authorized: Callable[[Scope], Awaitable[bool]],
                     last_event_id: str | None = None) -> AsyncIterator[Event]:
        after = cursor(last_event_id)
        if not await authorized(scope):
            raise PermissionError("access denied")
        key = channel(scope)
        queue = asyncio.Queue(maxsize=1)
        self._listeners[key].add(queue)
        sub = listener = None
        try:
            if self.redis is not None:
                with suppress(*UNAVAILABLE):
                    sub = self.redis.pubsub()
                    await asyncio.wait_for(sub.subscribe(key), self.poll)
                    listener = asyncio.create_task(self._listen(sub, queue))
            while await authorized(scope):
                page = await asyncio.to_thread(self.journal.replay, scope, after)
                for event in page:
                    if not await authorized(scope):
                        return
                    after = event.seq
                    yield event
                if len(page) < 100:
                    with suppress(asyncio.TimeoutError):
                        await asyncio.wait_for(queue.get(), self.poll)
        finally:
            self._listeners[key].remove(queue)
            if not self._listeners[key]:
                del self._listeners[key]
            if listener is not None:
                listener.cancel()
                with suppress(asyncio.CancelledError):
                    await listener
            if sub is not None:
                with suppress(*UNAVAILABLE):
                    await asyncio.wait_for(sub.aclose(), self.poll)
