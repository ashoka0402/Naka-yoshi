"""Adaptive energy endpoint with one early recognition opportunity per utterance.

This is an experimental acoustic heuristic, not a validated speech detector.
It does not commit transcripts or grant the floor.
"""

import math
import struct
from dataclasses import dataclass
from typing import Literal

from .controller import SAMPLE_RATE

EARLY_SAMPLES = SAMPLE_RATE * 240 // 1000
BASE_END_SAMPLES = SAMPLE_RATE * 500 // 1000
MAX_END_SAMPLES = SAMPLE_RATE * 800 // 1000


@dataclass(frozen=True)
class EndpointDecision:
    action: Literal["none", "early", "resume", "final"]
    quiet_samples: int


class AdaptiveEndpoint:
    def __init__(self):
        self.noise = 100.0
        self.reset()

    def reset(self):
        self.quiet_samples = 0
        self.end_samples = BASE_END_SAMPLES
        self.early_used = False

    @staticmethod
    def energy(pcm: bytes) -> tuple[float, int]:
        if not pcm or len(pcm) % 2:
            raise ValueError("invalid_endpoint_frame")
        samples = struct.unpack(f"<{len(pcm) // 2}h", pcm)
        return math.sqrt(sum(sample * sample for sample in samples) / len(samples)), len(samples)

    @property
    def threshold(self) -> float:
        return min(1200.0, max(350.0, self.noise * 3.0))

    def observe_idle(self, pcm: bytes) -> None:
        energy, _ = self.energy(pcm)
        # Never learn loud speech as background noise.
        if energy < 350:
            self.noise = 0.98 * self.noise + 0.02 * energy

    def push(self, pcm: bytes) -> EndpointDecision:
        energy, count = self.energy(pcm)
        if energy >= self.threshold:
            pause = self.quiet_samples
            self.quiet_samples = 0
            if pause >= EARLY_SAMPLES:
                # A hesitation suggests using a longer endpoint for this turn.
                self.end_samples = min(
                    MAX_END_SAMPLES, max(self.end_samples, pause + BASE_END_SAMPLES)
                )
                return EndpointDecision("resume", 0)
            return EndpointDecision("none", 0)

        self.quiet_samples += count
        if self.quiet_samples >= self.end_samples:
            return EndpointDecision("final", self.quiet_samples)
        if self.quiet_samples >= EARLY_SAMPLES and not self.early_used:
            self.early_used = True
            return EndpointDecision("early", self.quiet_samples)
        return EndpointDecision("none", self.quiet_samples)
