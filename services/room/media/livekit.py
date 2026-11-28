"""One authorized microphone and one irreversible publication per reply grant."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from livekit import rtc

from ..controller import SAMPLE_RATE
from .config import MediaConfig


@dataclass
class Publication:
    grant: str
    source: Any
    track: Any
    publishing: asyncio.Task
    sid: str | None = None
    retired: bool = False
    cleanup: asyncio.Task | None = None


class LiveKitMedia:
    def __init__(
        self,
        config: MediaConfig,
        room: str,
        incarnation: str,
        current: Callable[[str], bool],
        on_input: Callable[[bytes], None],
        on_failure: Callable[[], None],
        *,
        sdk=rtc,
    ):
        self.config, self.name, self.incarnation = config, room, incarnation
        self.current, self.on_input, self.on_failure = current, on_input, on_failure
        self.sdk = sdk
        self.room = sdk.Room()
        self.human = f"human:{incarnation}"
        self.publications: dict[str, Publication] = {}
        self.cleanup_tasks: set[asyncio.Task] = set()
        self.publishing_tasks: set[asyncio.Task] = set()
        self.input_task: asyncio.Task | None = None
        self.input_sid: str | None = None
        self.input_stream = None
        self.closed = False
        self._install_handlers()

    def _install_handlers(self) -> None:
        @self.room.on("track_published")
        def published(publication, participant):
            if (
                participant.identity == self.human
                and publication.kind == self.sdk.TrackKind.KIND_AUDIO
                and publication.source == self.sdk.TrackSource.SOURCE_MICROPHONE
            ):
                publication.set_subscribed(True)

        @self.room.on("track_subscribed")
        def subscribed(track, publication, participant):
            if (
                self.closed
                or participant.identity != self.human
                or publication.source != self.sdk.TrackSource.SOURCE_MICROPHONE
                or track.kind != self.sdk.TrackKind.KIND_AUDIO
                or self.input_sid is not None
            ):
                publication.set_subscribed(False)
                return
            self.input_sid = publication.sid
            self.input_task = asyncio.create_task(self._read_input(track))

        @self.room.on("track_unsubscribed")
        def unsubscribed(track, publication, participant):
            if publication.sid == self.input_sid and not self.closed:
                self.on_failure()  # Fresh room required; no restart/replay of old input.

        @self.room.on("reconnecting")
        def reconnecting(*args):
            if not self.closed:
                self.on_failure()

        @self.room.on("disconnected")
        def disconnected(*args):
            if not self.closed:
                self.on_failure()

        @self.room.on("participant_disconnected")
        def left(participant):
            if participant.identity == self.human and not self.closed:
                self.on_failure()

    async def connect(self) -> None:
        token = self.config.token(self.name, f"worker:{self.incarnation}")
        await asyncio.wait_for(
            self.room.connect(
                self.config.url,
                token,
                options=self.sdk.RoomOptions(auto_subscribe=False),
            ),
            timeout=8,
        )

    async def _read_input(self, track) -> None:
        try:
            self.input_stream = self.sdk.AudioStream(
                track,
                sample_rate=SAMPLE_RATE,
                num_channels=1,
                frame_size_ms=20,
                capacity=10,
            )
            async for item in self.input_stream:
                if self.closed:
                    break
                self.on_input(bytes(item.frame.data))
        except asyncio.CancelledError:
            raise
        except Exception:
            if not self.closed:
                self.on_failure()

    async def publish(self, grant: str) -> str:
        if self.closed or not self.current(grant):
            raise RuntimeError("stale_grant")
        if grant in self.publications or len(self.publications) >= 4:
            raise RuntimeError("publication_limit")
        source = self.sdk.AudioSource(SAMPLE_RATE, 1, queue_size_ms=60)
        track = self.sdk.LocalAudioTrack.create_audio_track(f"reply:{grant}", source)
        options = self.sdk.TrackPublishOptions(source=self.sdk.TrackSource.SOURCE_MICROPHONE)
        publishing = asyncio.create_task(self.room.local_participant.publish_track(track, options))
        self.publishing_tasks.add(publishing)
        publishing.add_done_callback(self._observe_publish)
        resource = Publication(grant, source, track, publishing)
        self.publications[grant] = resource
        try:
            # Native publication can finish after caller cancellation. Retire that result too.
            publication = await asyncio.shield(publishing)
            resource.sid = publication.sid
            if resource.retired or self.closed or not self.current(grant):
                self.retire(grant)
                raise RuntimeError("retired_publication")
            return publication.sid
        except BaseException:
            self.retire(grant)
            raise

    def _observe_publish(self, task: asyncio.Task) -> None:
        self.publishing_tasks.discard(task)
        if not task.cancelled():
            task.exception()  # Consume native failures even when the producer was canceled.

    async def capture(self, grant: str, pcm: bytes) -> None:
        resource = self.publications.get(grant)
        if not resource or resource.retired or self.closed or not self.current(grant):
            return
        frame = self.sdk.AudioFrame(pcm, SAMPLE_RATE, 1, len(pcm) // 2)
        await resource.source.capture_frame(frame)
        if resource.retired or not self.current(grant):
            resource.source.clear_queue()

    async def drain(self, grant: str) -> None:
        resource = self.publications.get(grant)
        if resource and not resource.retired and self.current(grant):
            await asyncio.wait_for(resource.source.wait_for_playout(), timeout=1)

    def retire(self, grant: str) -> None:
        resource = self.publications.get(grant)
        if not resource:
            return
        resource.retired = True
        resource.source.clear_queue()  # Synchronous and before awaiting any native cleanup.
        if resource.cleanup is None:
            resource.cleanup = asyncio.create_task(self._cleanup(resource))
            self.cleanup_tasks.add(resource.cleanup)
            resource.cleanup.add_done_callback(self._observe_cleanup)

    def _observe_cleanup(self, task: asyncio.Task) -> None:
        self.cleanup_tasks.discard(task)
        if not task.cancelled() and task.exception() is not None and not self.closed:
            self.on_failure()

    async def _cleanup(self, resource: Publication) -> None:
        try:
            publication = await asyncio.wait_for(asyncio.shield(resource.publishing), timeout=5)
            resource.sid = publication.sid
            resource.source.clear_queue()
            await asyncio.wait_for(
                self.room.local_participant.unpublish_track(publication.sid),
                timeout=2,
            )
        finally:
            await resource.source.aclose()
            self.publications.pop(resource.grant, None)

    async def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        for grant in list(self.publications):
            self.retire(grant)
        if self.input_task:
            self.input_task.cancel()
            await asyncio.gather(self.input_task, return_exceptions=True)
        if self.input_stream:
            await self.input_stream.aclose()
        await asyncio.gather(*list(self.cleanup_tasks), return_exceptions=True)
        await asyncio.wait_for(self.room.disconnect(), timeout=3)
        # Disconnect fences a publication whose native callback exceeded the cleanup deadline.
        pending = list(self.publishing_tasks)
        if pending:
            _, unfinished = await asyncio.wait(pending, timeout=2)
            for task in unfinished:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        self.publishing_tasks.clear()
        self.publications.clear()
