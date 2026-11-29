"""Test real retry/circuit logic using controlled failure injection, not model accuracy."""

import asyncio

import pytest

from services.room.adapters.fixture import load_fixture
from services.room.adapters.resilient import ProviderUnavailable, ResilientPipeline


async def test_recognition_retries_and_opens_circuit_then_recovers():
    now = [0.0]

    class Provider:
        calls = 0
        broken = True

        async def recognize(self, audio):
            self.calls += 1
            if self.broken:
                raise RuntimeError("injected")
            return "recovered"

    provider = Provider()
    pipeline = ResilientPipeline(provider, clock=lambda: now[0])
    with pytest.raises(ProviderUnavailable):
        await pipeline.recognize(b"pcm")
    assert provider.calls == 2
    with pytest.raises(ProviderUnavailable):
        await pipeline.recognize(b"pcm")
    assert provider.calls == 3
    with pytest.raises(ProviderUnavailable):
        await pipeline.recognize(b"pcm")
    assert provider.calls == 3
    now[0] += 16
    provider.broken = False
    assert await pipeline.recognize(b"pcm") == "recovered"
    assert pipeline.stt.failures == 0


async def test_reply_retries_before_first_clause_but_never_replays_after_output():
    class Provider:
        calls = 0

        async def stream_reply(self, context, speaker):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("injected_before_audio")
            yield load_fixture(speaker)[0]
            raise RuntimeError("injected_after_audio")

    provider = Provider()
    pipeline = ResilientPipeline(provider)
    stream = pipeline.stream_reply((), "mira")
    assert await anext(stream) == load_fixture("mira")[0]
    with pytest.raises(ProviderUnavailable):
        await anext(stream)
    assert provider.calls == 2


async def test_cancel_is_not_retried_or_counted_as_provider_failure():
    started = asyncio.Event()

    class Provider:
        calls = 0

        async def recognize(self, audio):
            self.calls += 1
            started.set()
            await asyncio.Event().wait()

    provider = Provider()
    pipeline = ResilientPipeline(provider)
    task = asyncio.create_task(pipeline.recognize(b"pcm"))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert provider.calls == 1
    assert pipeline.stt.failures == 0
