import asyncio
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("livekit.rtc")

from services.room.media.config import MediaConfig
from services.room.media.livekit import LiveKitMedia


class Source:
    def __init__(self, *args, **kwargs):
        self.clears = 0
        self.closed = False
        self.frames = []
        self.block = None

    def clear_queue(self):
        self.clears += 1
        self.frames.clear()

    async def capture_frame(self, frame):
        if self.block:
            await self.block
        self.frames.append(frame)

    async def wait_for_playout(self):
        pass

    async def aclose(self):
        self.closed = True


class Room:
    def __init__(self):
        self.handlers = {}
        self.releases = []
        self.published = []
        self.publish_wait = None
        self.local_participant = self
        self.disconnected = False

    def on(self, event):
        def register(fn):
            self.handlers[event] = fn
            return fn

        return register

    async def publish_track(self, track, options):
        if self.publish_wait:
            await self.publish_wait
        sid = f"track-{len(self.published) + 1}"
        self.published.append(sid)
        return NS(sid=sid)

    async def unpublish_track(self, sid):
        self.releases.append(sid)

    async def disconnect(self):
        self.disconnected = True


SDK = NS(
    Room=Room,
    AudioSource=Source,
    LocalAudioTrack=NS(create_audio_track=lambda name, source: NS(name=name, source=source)),
    TrackPublishOptions=lambda **kwargs: NS(**kwargs),
    AudioFrame=lambda *args: args,
    TrackKind=NS(KIND_AUDIO=1),
    TrackSource=NS(SOURCE_MICROPHONE=1),
)


def setup():
    active = ["i:1"]
    failed = []
    media = LiveKitMedia(
        MediaConfig("ws://127.0.0.1:7880", "key", "x" * 32),
        "room",
        "i",
        lambda grant: active[0] == grant,
        lambda pcm: None,
        lambda: failed.append(True),
        sdk=SDK,
    )
    return media, active, failed


async def test_cancel_before_native_publication_completes_retires_late_sid():
    media, active, failed = setup()
    gate = asyncio.get_running_loop().create_future()
    media.room.publish_wait = gate
    producing = asyncio.create_task(media.publish("i:1"))
    await asyncio.sleep(0)
    resource = media.publications["i:1"]
    active[0] = "i:2"
    media.retire("i:1")
    assert resource.retired and resource.source.clears == 1
    gate.set_result(None)
    result = await asyncio.gather(producing, return_exceptions=True)
    assert isinstance(result[0], RuntimeError)
    await asyncio.gather(*list(media.cleanup_tasks))
    assert media.room.releases == ["track-1"]
    assert resource.source.closed
    assert not media.publications
    assert not failed
    await media.close()


async def test_canceled_python_task_does_not_cancel_or_leak_native_publish():
    media, _, failed = setup()
    gate = asyncio.get_running_loop().create_future()
    media.room.publish_wait = gate
    producing = asyncio.create_task(media.publish("i:1"))
    await asyncio.sleep(0)
    producing.cancel()
    await asyncio.gather(producing, return_exceptions=True)
    assert not gate.cancelled()
    gate.set_result(None)
    await asyncio.gather(*list(media.cleanup_tasks))
    assert media.room.releases == ["track-1"] and not failed
    await media.close()


async def test_new_grant_has_distinct_source_and_only_its_pcm_is_published():
    media, active, _ = setup()
    a = await media.publish("i:1")
    old = media.publications["i:1"]
    active[0] = "i:2"
    media.retire("i:1")
    b = await media.publish("i:2")
    new = media.publications["i:2"]
    await media.capture("i:1", b"\x01\x00" * 480)
    await media.capture("i:2", b"\x02\x00" * 480)
    assert a != b and old.source is not new.source
    assert old.source.frames == [] and len(new.source.frames) == 1
    await media.close()
    assert sorted(media.room.releases) == ["track-1", "track-2"]
    assert not media.publications and not media.publishing_tasks


async def test_inflight_capture_is_cleared_again_after_native_call_returns():
    media, active, _ = setup()
    await media.publish("i:1")
    resource = media.publications["i:1"]
    gate = asyncio.get_running_loop().create_future()
    resource.source.block = gate
    capturing = asyncio.create_task(media.capture("i:1", b"\x01\x00" * 480))
    await asyncio.sleep(0)
    active[0] = "i:2"
    media.retire("i:1")
    gate.set_result(None)
    await capturing
    assert resource.source.frames == [] and resource.source.clears >= 2
    await media.close()


async def test_only_the_authorized_microphone_is_ever_subscribed():
    media, _, _ = setup()
    calls = []
    publication = NS(kind=1, source=1, set_subscribed=lambda value: calls.append(value))
    media.room.handlers["track_published"](publication, NS(identity="stranger"))
    assert not calls
    media.room.handlers["track_published"](publication, NS(identity="human:i"))
    assert calls == [True]
    media.room.handlers["track_subscribed"](NS(kind=1), publication, NS(identity="stranger"))
    assert calls == [True, False] and media.input_task is None
    await media.close()


def test_media_configuration_rejects_implicit_external_processing(monkeypatch):
    monkeypatch.setenv("LIVEKIT_API_KEY", "key")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "x" * 32)
    for url in ("wss://example.livekit.cloud", "ws://localhost.evil", "ws://user:pass@localhost"):
        monkeypatch.setenv("LIVEKIT_URL", url)
        with pytest.raises(ValueError):
            MediaConfig.from_environment()


def test_scoped_browser_token_never_grants_admin_or_data_publish():
    import jwt

    config = MediaConfig("ws://127.0.0.1:7880", "devkey", "x" * 32)
    joined = config.browser_join("room", "i")
    claims = jwt.decode(joined["token"], "x" * 32, algorithms=["HS256"])
    assert claims["sub"] == "human:i" and claims["video"]["room"] == "room"
    assert claims["video"]["canPublishSources"] == ["microphone"]
    assert claims["video"]["canPublishData"] is False
    assert not claims["video"].get("roomAdmin")
    assert claims["exp"] - claims["nbf"] <= 300
    assert "api_secret" not in joined


async def test_native_sdk_source_queue_capture_clear_and_dispose():
    from livekit import rtc

    source = rtc.AudioSource(24000, 1, queue_size_ms=60)
    try:
        await source.capture_frame(rtc.AudioFrame(b"\x00\x00" * 480, 24000, 1, 480))
        source.clear_queue()
        assert source.queued_duration == 0
        await source.wait_for_playout()
    finally:
        await source.aclose()


async def test_rtc_runtime_rejects_even_client_claimed_precise_history(d, monkeypatch):
    from services.room.controller import Clause
    from services.room.livekit_runtime import LiveKitRuntime

    class Media:
        def __init__(self, *args):
            pass

        def retire(self, grant):
            pass

        async def close(self):
            pass

    monkeypatch.setattr("services.room.livekit_runtime.LiveKitMedia", Media)
    runtime = LiveKitRuntime(d.room, None, MediaConfig("ws://127.0.0.1:7880", "key", "x" * 32))
    grant = d.start()
    binding = d.ready(grant)
    d.room.declare(grant, Clause("Try calling Neha tomorrow.", 0, 24000))
    d.room.sent(grant, 24000)
    d.room.done(grant, d.now)
    runtime.dispatch(
        d.event(
            "output.drained",
            {"binding": binding, "played_samples": 24000, "confidence": "render_estimate"},
            grant,
        )
    )
    assert not any(e.role == "assistant" for e in d.room.context())
    await runtime.close()
