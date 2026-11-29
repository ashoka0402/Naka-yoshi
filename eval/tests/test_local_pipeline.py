"""Controller/endpoint unit tests, not model-inference integration tests."""

import asyncio

from services.room.adapters.fixture import load_fixture
from services.room.runtime import RoomRuntime


class StubRecognitionWithFixturePlayback:
    async def recognize(self, audio):
        assert audio
        return "Shin, hello"

    async def stream_reply(self, context, speaker):
        for clause in load_fixture(speaker):
            yield clause


async def test_confirmed_utterance_routes_without_client_sequence(d):
    runtime = RoomRuntime(d.room, None, StubRecognitionWithFixturePlayback())
    runtime.push_input(b"\x10\x10" * 480)
    runtime.dispatch(d.event("interrupt.candidate", {
        "candidate": "speech", "input_sample": 0, "played_samples": 0,
    }))
    runtime.dispatch(d.event("interrupt.confirm", {
        "candidate": "speech", "reason": "sustained_speech",
    }))
    for _ in range(25):
        runtime.push_input(bytes(960))
    task = runtime.recognition_task
    assert task is not None
    await task
    assert d.room.context()[-1].evidence == "recognized"
    assert d.room.active.speaker == "kabir"
    await runtime.close()


async def test_stop_rejects_late_recognition(d):
    gate = asyncio.Event()

    class Delayed:
        async def recognize(self, audio):
            await gate.wait()
            return "late"

    runtime = RoomRuntime(d.room, None, Delayed())
    runtime.recognition_task = asyncio.create_task(runtime.recognize(b"audio", 0))
    await asyncio.sleep(0)
    task = runtime.recognition_task
    runtime.dispatch(d.event("control.stop"))
    gate.set()
    await asyncio.gather(task, return_exceptions=True)
    assert not d.room.context()
    await runtime.close()


def test_recognized_revision_is_fenced(d):
    d.start()
    assert not d.room.commit_recognized("stale", 0, 0)
    assert d.room.context()[-1].text == "Mira, can we talk?"


async def test_early_transcript_is_not_committed_before_final_endpoint(d):
    runtime = RoomRuntime(d.room, None, StubRecognitionWithFixturePlayback())
    runtime.push_input(b"\x10\x10" * 480)
    runtime.dispatch(d.event("interrupt.candidate", {
        "candidate": "speech", "input_sample": 0, "played_samples": 0,
    }))
    runtime.dispatch(d.event("interrupt.confirm", {
        "candidate": "speech", "reason": "sustained_speech",
    }))
    for _ in range(12):
        runtime.push_input(bytes(960))
    early = runtime.speculation
    assert early is not None
    await early
    assert not d.room.context()
    assert d.room.active is None
    for _ in range(13):
        runtime.push_input(bytes(960))
    await runtime.recognition_task
    assert d.room.context()[-1].text == "Shin, hello"
    assert any(item["code"] == "early_recognition_reused" for item in runtime.timings)
    await runtime.close()


async def test_prediction_is_private_and_adopted_only_at_final_endpoint(d):
    d.room.profile = "local_pipeline"
    runtime = RoomRuntime(d.room, None, StubRecognitionWithFixturePlayback())
    runtime.push_input(b"\x10\x10" * 480)
    runtime.dispatch(d.event("interrupt.candidate", {
        "candidate": "speech", "input_sample": 0, "played_samples": 0,
    }))
    runtime.dispatch(d.event("interrupt.confirm", {
        "candidate": "speech", "reason": "sustained_speech",
    }))
    for _ in range(12):
        runtime.push_input(bytes(960))
    await runtime.speculation
    assert runtime.prediction is not None
    assert d.room.active is None and not d.room.context()
    for _ in range(13):
        runtime.push_input(bytes(960))
    await runtime.recognition_task
    assert d.room.active.speaker == "kabir"
    assert any(item["code"] == "prediction_adopted" for item in runtime.timings)
    await runtime.close()
