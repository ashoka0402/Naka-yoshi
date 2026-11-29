"""The input boundary. Exported to JSON Schema and TypeScript; reject extra fields."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

FriendId = Literal["mira", "kabir", "anya", "rohan"]
Confidence = Literal["render_estimate", "uncertain"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Envelope(Strict):
    v: Literal[1] = 1
    room: str = Field(min_length=1, max_length=80)
    incarnation: str = Field(min_length=1, max_length=80)
    id: str = Field(min_length=1, max_length=80)
    seq: int = Field(ge=1)
    grant: str | None = Field(default=None, max_length=100)


class Ready(Strict):
    binding: str = Field(min_length=1, max_length=120)


class Receipt(Ready):
    played_samples: int = Field(ge=0, le=24_000 * 120)
    confidence: Confidence


class Candidate(Strict):
    candidate: str = Field(min_length=1, max_length=80)
    input_sample: int = Field(ge=0)
    played_samples: int = Field(ge=0, le=24_000 * 120)


class Clear(Strict):
    candidate: str = Field(min_length=1, max_length=80)


class Confirm(Clear):
    reason: Literal["sustained_speech", "explicit_takeover", "manual"]


class Commit(Strict):
    text: str = Field(min_length=1, max_length=2000)
    friend: FriendId | None = None
    mode: Literal["direct", "round", "social", "spectator"] = "direct"


class Empty(Strict):
    pass


class Muted(Strict):
    muted: bool


class ReadyEvent(Envelope):
    type: Literal["output.ready", "output.started"]
    payload: Ready


class ProgressEvent(Envelope):
    type: Literal["output.progress", "output.drained"]
    payload: Receipt


class CandidateEvent(Envelope):
    type: Literal["interrupt.candidate"]
    payload: Candidate


class ClearEvent(Envelope):
    type: Literal["interrupt.clear"]
    payload: Clear


class ConfirmEvent(Envelope):
    type: Literal["interrupt.confirm"]
    payload: Confirm


class CommitEvent(Envelope):
    type: Literal["input.commit"]
    payload: Commit


class StopEvent(Envelope):
    type: Literal["control.stop", "control.end", "control.clear_memory"]
    payload: Empty


class MuteEvent(Envelope):
    type: Literal["control.mute"]
    payload: Muted


ClientEvent = Annotated[
    ReadyEvent
    | ProgressEvent
    | CandidateEvent
    | ClearEvent
    | ConfirmEvent
    | CommitEvent
    | StopEvent
    | MuteEvent,
    Field(discriminator="type"),
]
CLIENT_EVENT = TypeAdapter(ClientEvent)
