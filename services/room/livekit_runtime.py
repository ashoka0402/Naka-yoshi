"""WebRTC media with the same authenticated control channel and floor reducer."""

import asyncio

from .media.config import MediaConfig
from .media.livekit import LiveKitMedia
from .runtime import Outbound, RoomRuntime


class LiveKitRuntime(RoomRuntime):
    def __init__(self, controller, websocket, config: MediaConfig):
        super().__init__(controller, websocket)
        self.media = LiveKitMedia(
            config,
            controller.room,
            controller.incarnation,
            controller.current,
            self._input,
            self._media_failed,
        )

    def _input(self, pcm: bytes) -> None:
        if not self.closed and not self.controller.muted:
            before = self.input.total_samples
            self.input.push(pcm)
            if before // 24000 != self.input.total_samples // 24000:
                self.event(
                    "diagnostic",
                    {
                        "code": "rtc_input",
                        "samples": self.input.total_samples,
                        "pre_roll_samples": self.input.prefix_bytes // 2,
                    },
                )

    def _media_failed(self) -> None:
        if not self.closed:
            self.controller._invalidate("media_disconnected")
            self.apply(self.controller._take())
            self.closed = True

    def dispatch(self, event) -> None:
        # Native WebRTC has no calibrated clause/sample mapping in this release.
        # Enforce the evidence boundary on the server, including buggy/old clients.
        if event.type in {"output.progress", "output.drained"}:
            event = event.model_copy(
                update={
                    "payload": event.payload.model_copy(
                        update={
                            "played_samples": 0,
                            "confidence": "uncertain",
                        }
                    )
                }
            )
        super().dispatch(event)

    async def start(self) -> None:
        await self.media.connect()
        await super().start()

    async def prepare_media(self, grant: str) -> str:
        return await self.media.publish(grant)

    async def queue_frame(
        self, grant: str, binding: str, frame: bytes, offset: int, end: int
    ) -> None:
        await asyncio.wait_for(self.outbox.put(Outbound(frame, grant, end, True)), timeout=0.25)

    async def write_frame(self, item: Outbound) -> None:
        await self.media.capture(item.grant or "", item.body)
        if self.controller.current(item.grant or ""):
            self.controller.sent(item.grant or "", item.media_end or 0)

    async def finish_media(self, grant: str) -> None:
        await self.media.drain(grant)

    def retire_media(self, grant: str) -> None:
        self.media.retire(grant)

    async def close(self) -> None:
        await super().close()
        await self.media.close()
