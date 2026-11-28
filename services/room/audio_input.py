"""Bounded, continuously captured input. Reply cancellation never resets this."""

from collections import deque

from .controller import SAMPLE_RATE


class InputBuffer:
    def __init__(self, *, pre_roll_ms: int = 250, max_utterance_seconds: int = 20):
        self.capacity = SAMPLE_RATE * pre_roll_ms // 1000 * 2
        self.max_utterance = SAMPLE_RATE * max_utterance_seconds * 2
        self.prefix: deque[bytes] = deque()
        self.prefix_bytes = 0
        self.total_samples = 0
        self.utterance: bytearray | None = None
        self.overflowed = False

    def push(self, pcm: bytes) -> None:
        if len(pcm) % 2:
            raise ValueError("PCM16 must contain complete samples")
        self.total_samples += len(pcm) // 2
        self.prefix.append(pcm)
        self.prefix_bytes += len(pcm)
        while self.prefix_bytes > self.capacity:
            excess = self.prefix_bytes - self.capacity
            first = self.prefix.popleft()
            if len(first) > excess:
                self.prefix.appendleft(first[excess:])
                self.prefix_bytes -= excess
            else:
                self.prefix_bytes -= len(first)
        if self.utterance is not None:
            remaining = self.max_utterance - len(self.utterance)
            self.utterance.extend(pcm[:remaining])
            self.overflowed |= len(pcm) > remaining

    def onset(self) -> None:
        if self.utterance is None:
            self.utterance = bytearray(b"".join(self.prefix))
            self.overflowed = False

    def clear_turn(self) -> None:
        if self.utterance is not None:
            self.utterance.clear()
        self.utterance = None
        self.overflowed = False

    def clear(self) -> None:
        self.clear_turn()
        self.prefix.clear()
        self.prefix_bytes = 0
