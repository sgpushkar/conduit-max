from unittest.mock import AsyncMock, Mock, patch

import pytest
from pydantic import ValidationError

from coordination.checkpoints import Database, Pinned, Recovery, memory, postgres, provision
from coordination.evidence import Scope
from coordination.nodes import Patch
from test_p05 import Harness, PATCH
from test_p07 import BASE, START, scripted


OWNER = Scope(run_id="run-a", owner_id="42")
THREAD = OWNER.opaque_id("graph", "1.0.0")
FRAME = START.model_copy(update={"binding": OWNER.opaque_id(THREAD, "7")})


def worker(h):
    port = scripted()
    port.credential = "worker-token"
    port.patch.return_value = Patch(digest=h.reviewed.digest)
    port.resolve.return_value = Pinned(ref=h.sealed.ref, sealed=h.sealed, proposals=(), tree="edited")
    port.decrypt = Mock(side_effect=lambda s: h.cipher.decrypt(s.encode()).decode())
    port.base_tree.return_value = "clean"
    port.rebuild.side_effect = lambda scope, base, patch: (BASE, "edited" if patch else "clean")
    return port


def job(port, saver, pause=None):
    return Recovery(OWNER, 7, FRAME, port, saver, clock=lambda: 1,
                    pause_after=[pause] if pause else None)


@pytest.mark.asyncio
@pytest.mark.parametrize("boundary,next_node", [
    ("clone", "scan"), ("scan", "patch"), ("patch", "review"), ("review", "test"),
    ("test", "approval"), ("restore", "patch"), (None, "approval")
])
async def test_fresh_worker(harness, boundary, next_node):
    saver = memory()
    first = worker(harness)
    if boundary == "restore":
        first.review.return_value = "changes_requested"
    before = job(first, saver, boundary)
    await before.begin()
    assert (await before.graph.aget_state(before.config)).next == (next_node,)
    second = worker(harness)
    second.receipt.return_value = "completed"
    after = job(second, saver)
    out = await after.resume()
    assert second.clone.await_count == 0
    assert second.rebuild.await_args.args == (OWNER, BASE, PATCH if next_node in ("review", "test", "approval") else None)
    if next_node != "approval":
        assert out["frame"]["state"] == "awaiting_approval"
        out = await after.resume()
    else:
        second.test.assert_not_awaited()
    assert out["frame"]["state"] == "completed"
    second.receipt.assert_awaited_once()
    with pytest.raises(PermissionError):
        await after.resume()
    with pytest.raises(PermissionError):
        await after.begin()
    for snapshot in [s async for s in saver.alist(after.config)]:
        raw = repr(snapshot)
        assert harness.sealed.ciphertext not in raw and "--- a/file" not in raw
        assert "worker-token" not in raw


@pytest.fixture
def harness():
    h = Harness()
    # Use a separate ephemeral key to seal the exact test bundle.
    from cryptography.fernet import Fernet
    from coordination.evidence import seal_patch
    h.cipher = Fernet(Fernet.generate_key())
    h.sealed = seal_patch(OWNER, PATCH, h.sealed.ref.expires_at,
                          lambda value: h.cipher.encrypt(value.encode()).decode())
    return h


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["owner", "policy", "version", "lease", "tree", "base", "artifact", "expired"])
async def test_fail_closed(harness, case):
    saver = memory()
    before = job(worker(harness), saver)
    await before.begin()
    port = worker(harness)
    if case in ("owner", "policy"):
        owner = Scope(run_id=OWNER.run_id, owner_id="someone") if case == "owner" else OWNER
        with pytest.raises(PermissionError):
            Recovery(owner, 8 if case == "policy" else 7, FRAME, port, saver)
        return
    if case == "version":
        stored = await saver.aget_tuple(before.config)
        stored.checkpoint["channel_values"]["frame"]["version"] = "2.0.0"
        saver.aget_tuple = AsyncMock(return_value=stored)
    if case == "lease":
        port.guard.return_value = False
    if case in ("tree", "base"):
        port.rebuild.side_effect = None
        port.rebuild.return_value = ("wrong" if case == "base" else BASE, "wrong" if case == "tree" else "edited")
    if case == "artifact":
        port.decrypt.side_effect = ValueError("worker-token")
    after = job(port, saver)
    if case == "expired":
        after.clock = lambda: 101
    with pytest.raises((PermissionError, ValueError, ValidationError)) as error:
        await after.resume()
    assert "worker-token" not in str(error.value)
    port.receipt.assert_not_awaited()


@pytest.mark.asyncio
async def test_lookup_is_scoped_even_with_valid_other_binding(harness):
    saver = memory()
    await job(worker(harness), saver).begin()
    port = worker(harness)
    other = Scope(run_id=OWNER.run_id, owner_id="another")
    thread = other.opaque_id("graph", FRAME.version)
    frame = FRAME.model_copy(update={"binding": other.opaque_id(thread, "7")})
    with pytest.raises(PermissionError):
        await Recovery(other, 7, frame, port, saver, clock=lambda: 1).resume()
    changed = FRAME.model_copy(update={"binding": OWNER.opaque_id(THREAD, "8")})
    with pytest.raises(PermissionError):
        await Recovery(OWNER, 8, changed, port, saver, clock=lambda: 1).resume()
    port.resolve.assert_not_awaited()


@pytest.mark.asyncio
async def test_lease_loss_during_lookup_blocks_decryption(harness):
    saver = memory()
    await job(worker(harness), saver).begin()
    port = worker(harness)
    port.guard.side_effect = [True, True, False]
    with pytest.raises(PermissionError):
        await job(port, saver).resume()
    port.decrypt.assert_not_called()
    port.rebuild.assert_not_awaited()


@pytest.mark.asyncio
async def test_provider_failure_text_never_checkpointed(harness):
    saver = memory()
    port = worker(harness)
    port.clone.side_effect = RuntimeError(port.credential)
    run = job(port, saver)
    out = await run.begin()
    assert out["frame"]["state"] == "failed"
    async for item in saver.alist(run.config):
        assert port.credential not in repr(item)


@pytest.mark.asyncio
async def test_postgres_roles_and_lifecycle():
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    db = Database(host="db.example.invalid", database="graph", runtime="worker",
                  migrator="installer", ca_file="trusted.pem")
    with patch("psycopg.AsyncConnection.connect", new_callable=AsyncMock) as connect, \
            patch.object(AsyncPostgresSaver, "setup", new_callable=AsyncMock) as setup:
        async with postgres(db, "runtime-fixture") as saver:
            assert isinstance(saver, AsyncPostgresSaver)
            assert connect.await_args.kwargs["user"] == "worker"
            assert connect.await_args.kwargs["sslmode"] == "verify-full"
            setup.assert_not_awaited()
        await provision(db, "migration-fixture")
        setup.assert_awaited_once()
        assert connect.await_args.kwargs["user"] == "installer"
        assert connect.return_value.__aexit__.await_count == 2
        with pytest.raises(PermissionError):
            async with postgres(db.model_copy(update={"runtime": "installer"}), "fixture"):
                pytest.fail("shared role")
