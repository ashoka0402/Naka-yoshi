"""Test the actual private prediction buffer and its revision/context fence."""

import pytest

from services.room.adapters.fixture import load_fixture
from services.room.controller import LedgerEntry
from services.room.prediction import Prediction


class FixtureStream:
    async def stream_reply(self, context, speaker):
        for clause in load_fixture(speaker):
            yield clause


async def test_prediction_buffers_one_clause_and_checks_exact_context():
    context = (LedgerEntry("human", "you", "Hello", 2, evidence="recognized"),)
    prediction = Prediction.start(FixtureStream(), 2, context, "mira")
    try:
        first = await prediction.queue.get()
        assert first == load_fixture("mira")[0]
        assert prediction.queue.maxsize == 1
        assert prediction.matches(2, context, "mira")
        assert not prediction.matches(3, context, "mira")
        assert not prediction.matches(2, context, "kabir")
        assert not prediction.matches(2, (), "mira")
        remaining = [clause async for clause in prediction.clauses()]
        assert remaining == list(load_fixture("mira")[1:])
        await prediction.task
    finally:
        prediction.cancel()


@pytest.mark.asyncio
async def test_cancel_prediction_closes_stream():
    import asyncio

    entered = asyncio.Event()
    closed = asyncio.Event()

    class PausedStream:
        async def stream_reply(self, context, speaker):
            try:
                entered.set()
                yield load_fixture(speaker)[0]
                await asyncio.Event().wait()
            finally:
                closed.set()

    prediction = Prediction.start(PausedStream(), 1, (), "mira")
    await entered.wait()
    prediction.cancel()
    with pytest.raises(asyncio.CancelledError):
        await prediction.task
    assert closed.is_set()
