"""Async effects runner for the tagged-PCM diagnostic transport.

The serial controller owns truth. Every producer and the final socket writer
check the grant, including after awaits. Media in flight is stopped by the
browser's independent gate. Queues are bounded; slow consumers fail closed.
"""

import asyncio
import json
import os
import struct
import time
from collections import deque
from contextlib import aclosing
from dataclasses import dataclass
from typing import Any

from fastapi import WebSocket

from .adapters.fixture import load_fixture
from .audio_input import InputBuffer
from .controller import SAMPLE_RATE, Clause, Effect, LedgerEntry, RoomController
from .endpoint import AdaptiveEndpoint
from .prediction import Prediction
from .protocol import ClientEvent
from .routing import select_speakers


@dataclass(frozen=True)
class Outbound:
    body: dict[str, Any] | bytes
    grant: str | None = None
    media_end: int | None = None
    guarded: bool = False


class SlowConsumer(RuntimeError):
    pass


class RoomRuntime:
    def __init__(self, controller: RoomController, websocket: WebSocket, pipeline=None):
        self.controller = controller
        self.websocket = websocket
        self.input = InputBuffer()
        self.pipeline = pipeline
        self.prediction_enabled = os.getenv("NAKAYOSHI_DISABLE_PREDICTION") != "1"
        self.recognition_task: asyncio.Task | None = None
        self.confirmed_input = False
        self.endpoint = AdaptiveEndpoint()
        self.speculation: asyncio.Task | None = None
        self.prediction: Prediction | None = None
        self.early_tasks: set[asyncio.Task] = set()
        self.continuation_candidate = False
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

    def apply(self, effects: list[Effect], prediction: Prediction | None = None) -> None:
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
                candidate = prediction
                prediction = None
                task = asyncio.create_task(
                    self.produce(grant, effect.data["speaker"], ready, candidate),
                    name=f"reply:{grant}",
                )
                if candidate:
                    task.add_done_callback(lambda _, p=candidate: p.cancel())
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
        # Rejected/duplicate client events must not cancel an accepted speech turn.
        before_seq = self.controller._last_seq
        previous_grant = self.controller.active.id if self.controller.active else None
        effects = self.controller.handle(event, time.monotonic())
        accepted = self.controller._last_seq != before_seq
        if self.controller.candidate:
            self.floor_open.clear()
        else:
            self.floor_open.set()
        if event.type == "interrupt.candidate" and self.controller.candidate is not previous:
            if self.pipeline:
                # Browser VAD can re-arm during a hesitation in the same turn.
                self.continuation_candidate = self.confirmed_input
                if self.continuation_candidate:
                    self.cancel_speculation()
                else:
                    self.reset_recognition()
            self.input.onset()
        if self.pipeline and event.type == "interrupt.confirm" and previous is not None:
            if self.controller.revision == previous.revision + 1:
                self.confirmed_input = True
                self.continuation_candidate = False
        if self.pipeline and event.type == "interrupt.clear" and previous is not None:
            if self.controller.candidate is None:
                if not self.continuation_candidate:
                    self.reset_recognition()
                self.continuation_candidate = False
        stop_current = event.type == "control.stop" and (
            event.grant is None or event.grant == previous_grant
        )
        if accepted and (
            event.type in {"input.commit", "control.end", "control.clear_memory"} or stop_current
        ):
            if self.pipeline:
                self.reset_recognition()
            elif event.type == "input.commit":
                self.input.clear_turn()
        if accepted and event.type == "control.mute" and self.controller.muted and self.pipeline:
            self.reset_recognition()
        self.apply(effects)

    def cancel_speculation(self):
        if self.speculation:
            self.speculation.cancel()
            self.speculation = None
            self.timings.append({"code": "early_recognition_discarded"})
        if self.prediction:
            self.prediction.cancel()
            self.prediction = None
            self.timings.append({"code": "prediction_discarded"})

    def reset_recognition(self, *, preserve=None, preserve_prediction=None):
        if self.recognition_task:
            self.recognition_task.cancel()
            self.recognition_task = None
        self.cancel_speculation()
        for task in self.early_tasks:
            if task is not preserve and task is not preserve_prediction:
                task.cancel()
        self.confirmed_input = False
        self.continuation_candidate = False
        self.endpoint.reset()
        self.input.clear_turn()

    def push_input(self, pcm: bytes):
        self.input.push(pcm)
        if not self.pipeline:
            return
        if not self.confirmed_input:
            if not self.controller.active and not self.controller.candidate:
                self.endpoint.observe_idle(pcm)
            return
        if self.input.overflowed:
            self.reset_recognition()
            self.event("diagnostic", {"code": "utterance_too_long"})
            return
        decision = self.endpoint.push(pcm)
        if decision.action == "resume":
            self.cancel_speculation()
        if not self.input.utterance or self.controller.candidate:
            return
        if decision.action == "early" and self.prediction_enabled:
            # Snapshot includes the last voiced sample and a short silence tail.
            self.speculation = asyncio.create_task(
                self.early_recognize(bytes(self.input.utterance))
            )
            self.early_tasks.add(self.speculation)
            self.speculation.add_done_callback(self.early_tasks.discard)
        elif decision.action == "final":
            audio = bytes(self.input.utterance)
            early, self.speculation = self.speculation, None
            prediction, self.prediction = self.prediction, None
            self.reset_recognition(
                preserve=early, preserve_prediction=prediction.task if prediction else None
            )
            self.recognition_task = asyncio.create_task(
                self.recognize(audio, self.controller.revision, early, prediction)
            )

    async def early_recognize(self, audio):
        started = time.monotonic()
        try:
            text = await self.pipeline.recognize(audio)
            controller = self.controller
            # Only an early transcript still owned by this confirmed utterance
            # may begin generation. No media grant or ledger mutation happens here.
            if (
                text.strip() and self.speculation is asyncio.current_task()
                and self.confirmed_input and not self.closed and not controller.ended
                and not controller.muted and not controller.active and not controller.candidate
                and controller.profile == "local_pipeline"
            ):
                speakers, _ = select_speakers(
                    text[:2000], last_speaker=controller.last_speaker,
                    last_spoken=controller.last_spoken, participants=controller.participants,
                )
                revision = controller.revision + 1
                pending = LedgerEntry(
                    "human", "you", text[:2000].strip(), revision, evidence="recognized"
                )
                context = controller.context_for(speakers[0], pending)
                self.prediction = Prediction.start(
                    self.pipeline, revision, context, speakers[0]
                )
                self.early_tasks.add(self.prediction.task)
                self.prediction.task.add_done_callback(self.early_tasks.discard)
                self.timings.append({"code": "prediction_started"})
            return text
        except asyncio.CancelledError:
            raise
        except Exception:
            return ""
        finally:
            self.timings.append({
                "code": "early_recognition_finished",
                "duration_ms": round((time.monotonic() - started) * 1000),
            })

    async def recognize(self, audio, revision, early=None, prediction=None):
        adopted = False
        try:
            # No transcript is visible or committed until the endpoint is final.
            text = await early if early is not None else ""
            if text.strip():
                self.timings.append({"code": "early_recognition_reused"})
            else:
                text = await self.pipeline.recognize(audio)
            if not self.closed and self.recognition_task is asyncio.current_task():
                effects = self.controller.commit_recognized(text, revision, time.monotonic())
                active = self.controller.active
                if (
                    prediction and effects and active and prediction.matches(
                        self.controller.revision,
                        self.controller.context_for(active.speaker), active.speaker,
                    )
                ):
                    self.apply(effects, prediction)
                    adopted = True
                    self.timings.append({"code": "prediction_adopted"})
                else:
                    self.apply(effects)
        except asyncio.CancelledError:
            raise
        except Exception:
            if not self.closed:
                self.event("diagnostic", {"code": "recognition_failed"})
        finally:
            if prediction and not adopted:
                prediction.cancel()
            if early is not None and not early.done():
                early.cancel()
            if self.recognition_task is asyncio.current_task():
                self.recognition_task = None

    async def produce(
        self, grant: str, speaker: str, ready: asyncio.Event, prediction=None
    ) -> None:
        started = time.monotonic()
        try:
            # Loading is bounded, local, and cached. Keep even first disk I/O off the loop.
            fixtures = (
                () if self.pipeline else await asyncio.to_thread(load_fixture, speaker)
            )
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
            async with aclosing(self.reply_clauses(speaker, fixtures, prediction)) as clauses:
                async for clause in clauses:
                    if not self.controller.current(grant):
                        return
                    await self.floor_open.wait()
                    if not self.controller.current(grant):
                        return
                    if clause.sample_rate != SAMPLE_RATE or len(clause.pcm16) % 2:
                        raise ValueError("invalid_speech_clause")
                    total = len(clause.pcm16) // 2
                    if not offset:
                        self.timings.append({
                            "code": "first_clause_ready",
                            "duration_ms": round((time.monotonic() - started) * 1000),
                        })
                    # A slow synthesis must not cause a catch-up burst of queued PCM.
                    deadline = max(deadline, time.monotonic())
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
                        "code": (
                            "pipeline_production_done"
                            if self.pipeline else "fixture_production_done"
                        ),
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
            if prediction:
                prediction.cancel()
            if self.producers.get(grant) is asyncio.current_task():
                self.producers.pop(grant, None)
            self.readiness.pop(grant, None)

    async def reply_clauses(self, speaker, fixtures, prediction=None):
        if prediction:
            emitted = False
            try:
                async for clause in prediction.clauses():
                    emitted = True
                    yield clause
                if emitted:
                    return
            except RuntimeError:
                if emitted:
                    raise
            # A failed prediction before any audio was exposed can retry normally.
            prediction.cancel()
        if self.pipeline:
            stream = self.pipeline.stream_reply(self.controller.context_for(speaker), speaker)
            async with aclosing(stream):
                async for clause in stream:
                    yield clause
        else:
            for clause in fixtures:
                yield clause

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
            previous = self.controller.candidate
            self.apply(self.controller.tick(time.monotonic()))
            if self.controller.candidate is None:
                self.floor_open.set()
                if previous is not None and self.pipeline:
                    self.reset_recognition()
            await asyncio.sleep(0.02)

    async def start(self) -> None:
        self.event("room.snapshot", self.controller.snapshot())
        self.background = [asyncio.create_task(self.writer()), asyncio.create_task(self.ticker())]

    async def close(self) -> None:
        self.closed = True
        self.controller._invalidate("disconnect")
        self.controller.ended = True
        self.controller.clear_memory()
        tasks = list(self.all_producers) + self.background + list(self.early_tasks)
        if self.recognition_task:
            tasks.append(self.recognition_task)
        self.reset_recognition()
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
