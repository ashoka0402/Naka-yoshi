"""Replaceable speech stages. No paid implementation is selected or contacted."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol

from ..controller import LedgerEntry
from ..protocol import FriendId


@dataclass(frozen=True)
class ProcessingPolicy:
    allowed_profiles: tuple[str, ...] = ("local_fixture", "local_pipeline")
    allow_external_audio: bool = False
    allow_external_text: bool = False
    allow_billable_inference: bool = False
    max_billable_cost_per_room: float = 0

    def authorize(
        self, profile: str, *, audio: bool = False, text: bool = False, billable: bool = False
    ) -> None:
        if profile not in self.allowed_profiles:
            raise PermissionError("profile_not_authorized")
        if audio and not self.allow_external_audio:
            raise PermissionError("external_audio_not_authorized")
        if text and not self.allow_external_text:
            raise PermissionError("external_text_not_authorized")
        if billable and (not self.allow_billable_inference or self.max_billable_cost_per_room <= 0):
            raise PermissionError("billable_inference_not_authorized")


@dataclass(frozen=True)
class SpeechClause:
    text: str
    pcm16: bytes
    sample_rate: int
    voice: str


class Dialogue(Protocol):
    def stream(
        self, context: tuple[LedgerEntry, ...], speaker: FriendId, grant: str
    ) -> AsyncIterator[str]: ...


class Synthesis(Protocol):
    def stream(self, text: str, speaker: FriendId, grant: str) -> AsyncIterator[SpeechClause]: ...


class Recognition(Protocol):
    async def push(self, pcm16: bytes, start_sample: int) -> None: ...
    async def finish(self, revision: int) -> str: ...
    async def close(self) -> None: ...
