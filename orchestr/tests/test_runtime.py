import json
import time
from unittest.mock import AsyncMock

import pytest

from app.services.runtime import capabilities


@pytest.mark.parametrize("age,status", [(0, "online"), (55, "stale"), (-60, "stale")])
async def test_worker_observation_expiry(age, status):
    pool = AsyncMock()
    pool.get.return_value = json.dumps({"at": time.time() - age, "sandbox": "engine reachable"})
    snapshot = await capabilities(pool)
    assert snapshot["worker"] == status
    assert snapshot["sandbox"] == ("engine reachable" if status == "online" else "unknown")


async def test_queue_unavailable():
    pool = AsyncMock()
    pool.get.side_effect = ConnectionError()
    assert await capabilities(pool) == {"worker": "unknown", "sandbox": "unknown", "queue": "unavailable"}
