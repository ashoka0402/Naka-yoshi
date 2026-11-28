"""Async effects runner for the tagged-PCM diagnostic transport.

The serial controller owns truth. Every producer and the final socket writer
check the grant, including after awaits. Media in flight is stopped by the
browser's independent gate. Queues are bounded; slow consumers fail closed.
"""

import asyncio
import json
import struct
import time
from collections import deque
from dataclasses import dataclass
from typing import Any

from fastapi import WebSocket

from .adapters.fixture import load_fixture
from .audio_input import InputBuffer
from .controller import SAMPLE_RATE, Clause, Effect, RoomController
from .protocol import ClientEvent


@dataclass(frozen=True)
class Outbound:
    body: dict[str, Any] | bytes
    grant: str | None = None
    media_end: int | None = None
    guarded: bool = False


class SlowConsumer(RuntimeError):
    pass


class RoomRuntime:
    def __init__(self, controller: RoomController, websocket: WebSocket):
        self.controller = controller
        self.websocket = websocket
        self.input = InputBuffer()
        self.outbox: asyncio.Queue[Outbound] = asyncio.Queue(maxsize=12)
        self.producers: dict[str, asyncio.Task] = {}
        self.all_producers: set[asyncio.Task] = set()
        self.readiness: dict[str, asyncio.Event] = {}
        self.closed = False
        self.server_seq = 0
        self.floor_open = asyncio.Event()
        self.floor_open.set()
        # Codes and durations only. No audio or spoken/typed content in diagnostics.
        self.timings: deque[dict] = deque(maxlen=100)
        self.background: list[asyncio.Task] = []

    def event(self, kind: str, payload: dict, grant: str | None = None) -> None:
        self.server_seq += 1
        guarded = kind in {"output.grant", "output.bind", "output.caption", "output.complete"}
        envelope = {
            "v": 1,
            "room": self.controller.room,
            "incarnation": self.controller.incarnation,
            "seq": self.server_seq,
            "type": kind,
            "grant": grant,
            "payload": payload,
        }
        try:
            self.outbox.put_nowait(Outbound(envelope, grant, guarded=guarded))
        except asyncio.QueueFull as error:
            raise SlowConsumer("bounded_output_queue_full") from error

    def apply(self, effects: list[Effect]) -> None:
        for effect in effects:
            grant = effect.grant
            if effect.kind == "cancel" and grant:
                self.retire_media(grant)
                task = self.producers.pop(grant, None)
                if task and task is not asyncio.current_task():
                    task.cancel()
                self.readiness.pop(grant, None)
            elif effect.kind == "start" and grant:
                ready = asyncio.Event()
                self.readiness[grant] = ready
                task = asyncio.create_task(
                    self.produce(grant, effect.data["speaker"], ready), name=f"reply:{grant}"
                )
                task.add_done_callback(self._observe_producer)
                self.producers[grant] = task
                self.all_producers.add(task)
            elif effect.kind == "ready" and grant in self.readiness:
                self.readiness[grant].set()
            elif effect.kind == "event":
                self.event(effect.data["type"], effect.data["payload"], grant)
            elif effect.kind == "input_mute" and effect.data["muted"]:
                self.input.clear()
            elif effect.kind == "end":
                self.closed = True

    def _observe_producer(self, task: asyncio.Task) -> None:
        # Consume failures even if a producer removed itself before cleanup.
        self.all_producers.discard(task)
        if not task.cancelled() and task.exception() is not None:
            self.closed = True

    def dispatch(self, event: ClientEvent) -> None:
        previous = self.controller.candidate
        effects = self.controller.handle(event, time.monotonic())
        if self.controller.candidate:
            self.floor_open.clear()
        else:
            self.floor_open.set()
        if event.type == "interrupt.candidate" and self.controller.candidate is not previous:
            self.input.onset()
        if event.type == "input.commit":
            self.input.clear_turn()
        self.apply(effects)

    async def produce(self, grant: str, speaker: str, ready: asyncio.Event) -> None:
        started = time.monotonic()
        try:
            # Loading is bounded, local, and cached. Keep even first disk I/O off the loop.
            clauses = await asyncio.to_thread(load_fixture, speaker)
            if not self.controller.current(grant):
                return
            binding = await asyncio.wait_for(self.prepare_media(grant), timeout=5)
            if not self.controller.current(grant):
                self.retire_media(grant)
                return
            self.apply(self.controller.bind(grant, binding))
            await asyncio.wait_for(ready.wait(), timeout=5)
            if not self.controller.current(grant):
                return
            await self.floor_open.wait()
            if not self.controller.current(grant):
                return
            offset = 0
            deadline = time.monotonic()
            for clause in clauses:
                if not self.controller.current(grant):
                    return
                total = len(clause.pcm16) // 2
                self.apply(
                    self.controller.declare(grant, Clause(clause.text, offset, offset + total))
                )
                for index in range(0, total, 480):
                    if not self.controller.current(grant):
                        return
                    frame = clause.pcm16[index * 2 : (index + 480) * 2]
                    end = offset + index + len(frame) // 2
                    await self.queue_frame(grant, binding, frame, offset + index, end)
                    if not self.controller.current(grant):
                        return
                    deadline += len(frame) / 2 / SAMPLE_RATE
                    await asyncio.sleep(max(0, deadline - time.monotonic()))
                offset += total
            if self.controller.current(grant):
                await asyncio.wait_for(self.outbox.join(), timeout=1)
                await self.finish_media(grant)
            if self.controller.current(grant):
                self.apply(self.controller.done(grant, time.monotonic()))
                self.timings.append(
                    {
                        "code": "fixture_production_done",
                        "duration_ms": round((time.monotonic() - started) * 1000),
                    }
                )
                # Generation done is not drain. A lost receipt expires to uncertain silence.
                await asyncio.sleep(5)
                self.apply(self.controller.fail(grant, "drain_timeout"))
        except asyncio.CancelledError:
            raise
        except Exception:
            # Do not copy exception strings: provider failures may contain private input.
            self.apply(self.controller.fail(grant, "producer_failed"))
        finally:
            if self.producers.get(grant) is asyncio.current_task():
                self.producers.pop(grant, None)
            self.readiness.pop(grant, None)

    async def writer(self) -> None:
        while not self.closed:
            item = await self.outbox.get()
            try:
                if item.guarded and not self.controller.current(item.grant or ""):
                    continue
                if isinstance(item.body, bytes):
                    if not self.controller.active or not self.controller.active.ready:
                        continue
                    await asyncio.wait_for(self.write_frame(item), timeout=0.5)
                else:
                    await asyncio.wait_for(self.websocket.send_json(item.body), timeout=0.5)
            finally:
                self.outbox.task_done()

    async def prepare_media(self, grant: str) -> str:
        return f"pcm:{grant}"

    async def queue_frame(
        self, grant: str, binding: str, frame: bytes, offset: int, end: int
    ) -> None:
        header = json.dumps(
            {"v": 1, "grant": grant, "binding": binding, "offset": offset, "rate": SAMPLE_RATE},
            separators=(",", ":"),
        ).encode()
        packet = struct.pack("<I", len(header)) + header + frame
        await asyncio.wait_for(self.outbox.put(Outbound(packet, grant, end, True)), timeout=0.25)

    async def write_frame(self, item: Outbound) -> None:
        self.controller.sent(item.grant or "", item.media_end or 0)
        await self.websocket.send_bytes(item.body)

    async def finish_media(self, grant: str) -> None:
        pass

    def retire_media(self, grant: str) -> None:
        pass

    async def ticker(self) -> None:
        while not self.closed:
            self.apply(self.controller.tick(time.monotonic()))
            await asyncio.sleep(0.02)

    async def start(self) -> None:
        self.event("room.snapshot", self.controller.snapshot())
        self.background = [asyncio.create_task(self.writer()), asyncio.create_task(self.ticker())]

    async def close(self) -> None:
        self.closed = True
        self.controller._invalidate("disconnect")
        self.controller.ended = True
        self.controller.ledger.clear()
        tasks = list(self.all_producers) + self.background
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.producers.clear()
        self.all_producers.clear()
        self.readiness.clear()
        self.input.clear()
        while not self.outbox.empty():
            self.outbox.get_nowait()
            self.outbox.task_done()
