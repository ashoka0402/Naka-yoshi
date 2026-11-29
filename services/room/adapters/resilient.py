"""Bounded local-only retry and circuit breaking, never prerecorded or paid fallback."""

import asyncio
import time
from contextlib import aclosing
from dataclasses import dataclass


class ProviderUnavailable(RuntimeError):
    pass


@dataclass
class Circuit:
    failures: int = 0
    opened_until: float = 0.0

    def check(self, now):
        if now < self.opened_until:
            raise ProviderUnavailable("local_provider_circuit_open")
        if self.opened_until:
            self.opened_until = 0.0
            self.failures = 0

    def failed(self, now):
        self.failures += 1
        if self.failures >= 3:
            self.opened_until = now + 15

    def succeeded(self):
        self.failures = 0
        self.opened_until = 0.0


class ResilientPipeline:
    """One retry before any speech is exposed, with separate STT/reply circuits."""

    def __init__(self, primary, *, timeout=20.0, clock=time.monotonic):
        self.primary = primary
        self.timeout = timeout
        self.clock = clock
        self.stt = Circuit()
        self.dialogue = Circuit()

    async def recognize(self, pcm):
        for attempt in range(2):
            self.stt.check(self.clock())
            try:
                result = await asyncio.wait_for(self.primary.recognize(pcm), self.timeout)
            except asyncio.CancelledError:
                raise
            except Exception:
                self.stt.failed(self.clock())
                if attempt:
                    raise ProviderUnavailable("local_recognition_unavailable") from None
            else:
                self.stt.succeeded()
                return result

    async def stream_reply(self, context, speaker):
        for attempt in range(2):
            self.dialogue.check(self.clock())
            exposed = False
            try:
                async with aclosing(self.primary.stream_reply(context, speaker)) as stream:
                    while True:
                        try:
                            clause = await asyncio.wait_for(anext(stream), self.timeout)
                        except StopAsyncIteration:
                            break
                        if not clause.pcm16 or not clause.text.strip():
                            raise ValueError("empty_speech")
                        exposed = True
                        yield clause
                if not exposed:
                    raise ValueError("empty_reply")
            except asyncio.CancelledError:
                raise
            except Exception:
                self.dialogue.failed(self.clock())
                if exposed or attempt:
                    raise ProviderUnavailable("local_dialogue_unavailable") from None
            else:
                self.dialogue.succeeded()
                return
