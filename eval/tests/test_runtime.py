import asyncio
import socket

import pytest

from services.room.adapters.contracts import ProcessingPolicy
from services.room.adapters.fixture import load_fixture
from services.room.controller import RoomController
from services.room.runtime import Outbound, RoomRuntime, SlowConsumer


class Socket:
    def __init__(self):
        self.messages = []
        self.received = asyncio.Event()

    async def send_json(self, value):
        self.messages.append(value)
        self.received.set()

    async def send_bytes(self, value):
        self.messages.append(value)
        self.received.set()


async def test_final_writer_discards_old_media_after_cancel(d):
    grant = d.start()
    socket = Socket()
    runtime = RoomRuntime(d.room, socket)
    runtime.outbox.put_nowait(Outbound(b"old pcm", grant, 100, True))
    d.send("control.stop", grant=grant)
    runtime.event("diagnostic", {"code": "sentinel"})
    task = asyncio.create_task(runtime.writer())
    await asyncio.wait_for(socket.received.wait(), 1)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert all(not isinstance(item, bytes) for item in socket.messages)


async def test_close_cancels_tasks_and_erases_audio_and_context(d):
    runtime = RoomRuntime(d.room, Socket())
    await runtime.start()
    runtime.input.push(b"\x01\x00" * 480)
    runtime.dispatch(d.event("input.commit", {"text": "Hi", "friend": None, "mode": "direct"}))
    assert len(runtime.producers) == 1  # Four personas do not start four listeners/jobs.
    await runtime.close()
    assert not runtime.producers and not runtime.readiness
    assert runtime.input.prefix_bytes == 0
    assert all(task.done() for task in runtime.background)
    assert not d.room.context()


async def test_cancel_before_fixture_load_returns_cannot_bind(d, monkeypatch):
    # Simulate a blocking native call that returns after the asyncio task was canceled.
    import threading

    entered, release = threading.Event(), threading.Event()

    def slow(speaker):
        entered.set()
        release.wait(timeout=2)
        return load_fixture(speaker)

    monkeypatch.setattr("services.room.runtime.load_fixture", slow)
    runtime = RoomRuntime(d.room, Socket())
    runtime.dispatch(d.event("input.commit", {"text": "Hi", "friend": None, "mode": "direct"}))
    await asyncio.to_thread(entered.wait, 1)
    old = d.room.active.id
    runtime.dispatch(d.event("control.stop", grant=old))
    release.set()
    await asyncio.sleep(0)
    assert not d.room.current(old)
    assert d.room.active is None
    await runtime.close()


def test_queue_has_a_hard_limit():
    runtime = RoomRuntime(RoomController("r", "i"), Socket())
    for _ in range(12):
        runtime.event("diagnostic", {"code": "x"})
    with pytest.raises(SlowConsumer):
        runtime.event("diagnostic", {"code": "x"})
    assert runtime.outbox.qsize() == 12


def test_default_policy_denies_paid_and_external_fallbacks():
    policy = ProcessingPolicy()
    policy.authorize("local_fixture")
    for kwargs in ({"audio": True}, {"text": True}, {"billable": True}):
        with pytest.raises(PermissionError):
            policy.authorize("local_pipeline", **kwargs)
    with pytest.raises(PermissionError):
        policy.authorize("hosted_native")


def test_fixture_inference_works_with_network_denied(monkeypatch):
    def denied(*args, **kwargs):
        raise AssertionError("unexpected inference egress")

    monkeypatch.setattr(socket.socket, "connect", denied)
    load_fixture.cache_clear()
    for friend in ("mira", "kabir", "anya", "rohan"):
        assert len(load_fixture(friend)) == 2
