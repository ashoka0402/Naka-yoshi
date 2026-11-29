"""Single-writer floor reducer. No I/O, tasks, model calls, or wall-clock reads.

All asynchronous completions re-enter this boundary carrying the original grant.
Generation completion is deliberately independent from playback completion.
"""

from collections import deque
from dataclasses import asdict, dataclass, field
from typing import Any

from .protocol import ClientEvent, FriendId
from .routing import IDS, ROSTER, select_speakers, social_speaker

SAMPLE_RATE = 24_000


@dataclass(frozen=True)
class Effect:
    kind: str
    grant: str | None = None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Clause:
    text: str
    start: int
    end: int


@dataclass
class Reply:
    id: str
    speaker: FriendId
    revision: int
    binding: str | None = None
    ready: bool = False
    audible: bool = False
    sent: int = 0
    acknowledged: int = 0
    history_ceiling: int | None = None
    production_done: bool = False
    drained: bool = False
    clauses: list[Clause] = field(default_factory=list)


@dataclass(frozen=True)
class LedgerEntry:
    role: str
    speaker: str
    text: str
    revision: int
    grant: str | None = None
    interrupted: bool = False
    evidence: str = "typed"


@dataclass
class Interruption:
    id: str
    grant: str | None
    revision: int
    deadline: float


class RoomController:
    """Call handle/tick/internal methods from exactly one event-loop thread."""

    def __init__(
        self, room: str, incarnation: str, *, listen_window: float = 0.75,
        participants: tuple[FriendId, ...] = IDS,
    ):
        if not participants or len(set(participants)) != len(participants):
            raise ValueError("invalid_participants")
        if any(friend not in IDS for friend in participants):
            raise ValueError("unknown_participant")
        self.participants = participants
        self.profile = "local_fixture"
        self.room = room
        self.incarnation = incarnation
        self.listen_window = listen_window
        self.revision = 0
        self.generation = 0
        self.active: Reply | None = None
        self.candidate: Interruption | None = None
        self.invitations: deque[FriendId] = deque()
        self.next_at: float | None = None
        self.social_mode: str | None = None
        self.social_remaining = 0
        self.social_counts: dict[FriendId, int] = {}
        self.ended = False
        self.muted = False
        self.last_speaker: FriendId | None = None
        self.last_spoken: dict[FriendId, int] = {}
        self.ledger: deque[LedgerEntry] = deque(maxlen=40)
        self.personal: dict[FriendId, deque[LedgerEntry]] = {
            friend: deque(maxlen=16) for friend in self.participants
        }
        self._seen: deque[str] = deque(maxlen=512)
        self._last_seq = 0
        self._effects: list[Effect] = []

    def snapshot(self) -> dict[str, Any]:
        return {
            "room": self.room,
            "incarnation": self.incarnation,
            "revision": self.revision,
            "roster": [asdict(p) for p in ROSTER if p.id in self.participants],
            "active": None
            if self.active is None
            else {
                "grant": self.active.id,
                "speaker": self.active.speaker,
                "binding": self.active.binding,
                "ready": self.active.ready,
            },
            "pending": list(self.invitations),
            "social_mode": self.social_mode,
            "social_remaining": self.social_remaining,
            "memory_counts": {friend: len(items) for friend, items in self.personal.items()},
            "muted": self.muted,
            "ended": self.ended,
            "profile": self.profile,
        }

    def context(self) -> tuple[LedgerEntry, ...]:
        """Only completed, supported clauses; never generated/provisional text."""
        return tuple(self.ledger)[-10:]

    def context_for(
        self, speaker: FriendId, pending: LedgerEntry | None = None
    ) -> tuple[LedgerEntry, ...]:
        """Seven recent shared entries plus up to three older scoped recollections.

        Pending is a hypothetical recognized turn for prediction, not stored memory.
        """
        shared = list(self.ledger)
        if pending is not None:
            shared.append(pending)
        recent = tuple(shared[-7:])
        recall = [entry for entry in self.personal[speaker] if entry not in recent]
        return (*recall[-3:], *recent)

    def clear_memory(self) -> None:
        self.ledger.clear()
        for items in self.personal.values():
            items.clear()
        self.last_speaker = None
        self.last_spoken.clear()

    def current(self, grant: str) -> bool:
        return bool(
            not self.ended
            and self.active
            and self.active.id == grant
            and self.active.revision == self.revision
        )

    def _emit(self, event_type: str, grant: str | None = None, **payload: Any) -> None:
        self._effects.append(Effect("event", grant, {"type": event_type, "payload": payload}))

    def _take(self) -> list[Effect]:
        result, self._effects = self._effects, []
        return result

    def _finish(self, reason: str) -> None:
        reply = self.active
        if not reply:
            return
        limit = min(reply.acknowledged, reply.sent)
        if reply.history_ceiling is not None:
            limit = min(limit, reply.history_ceiling)
        heard = " ".join(c.text for c in reply.clauses if c.end <= limit)
        if heard:
            entry = LedgerEntry(
                "assistant", reply.speaker, heard, reply.revision, reply.id,
                reason != "drained", "render_estimate",
            )
            self.ledger.append(entry)
            if self.profile == "local_pipeline":
                self.personal[reply.speaker].append(entry)
        # No record with speculative text, even if inference finished before cancel.
        self._emit(
            "output.finished",
            reply.id,
            speaker=reply.speaker,
            heard_text=heard,
            reason=reason,
            supported_samples=limit,
        )
        self._effects.append(Effect("cancel", reply.id))
        self._emit("output.revoke", reply.id, reason=reason)
        self.active = None

    def _invalidate(self, reason: str) -> None:
        self._finish(reason)
        self.invitations.clear()
        self.next_at = None
        self.candidate = None
        self._end_social()

    def _end_social(self) -> None:
        self.social_mode = None
        self.social_remaining = 0
        self.social_counts.clear()

    def _grant_next(self, now: float) -> None:
        if self.ended or self.active or self.candidate or not self.invitations:
            return
        self.generation += 1
        friend = self.invitations.popleft()
        if friend not in self.participants:
            raise ValueError("uninvited_speaker")
        if self.social_mode:
            self.social_counts[friend] = self.social_counts.get(friend, 0) + 1
        grant = f"{self.incarnation}:{self.generation}"
        self.active = Reply(grant, friend, self.revision)
        self.next_at = None
        self._emit("output.grant", grant, speaker=friend, revision=self.revision)
        self._effects.append(Effect("start", grant, {"speaker": friend}))

    def _try_drain(self, now: float) -> None:
        r = self.active
        if r and r.production_done and r.drained:
            if r.acknowledged or r.audible:
                self.last_speaker = r.speaker
                self.last_spoken[r.speaker] = self.revision
            self._finish("drained")
            if self.social_mode:
                # Only playback-supported statements may trigger another friend.
                entry = self.ledger[-1] if self.ledger else None
                if self.social_remaining and entry and entry.grant == r.id:
                    friend = social_speaker(
                        entry.text, previous=r.speaker, counts=self.social_counts,
                        participants=self.participants,
                    )
                    self.social_remaining -= 1
                    self.invitations.append(friend)
                    self._emit("routing.selected", speakers=[friend], reason="social_handoff")
                else:
                    self._end_social()
            # A candidate in the gap pauses the invited round as well.
            self.next_at = now + self.listen_window if self.invitations else None

    def handle(self, event: ClientEvent, now: float) -> list[Effect]:
        if self.ended:
            return []
        if event.room != self.room or event.incarnation != self.incarnation:
            self._emit("diagnostic", code="stale_incarnation")
            return self._take()
        if event.id in self._seen:
            return []
        if event.seq <= self._last_seq:
            self._emit("diagnostic", code="stale_sequence")
            return self._take()
        self._seen.append(event.id)
        self._last_seq = event.seq
        kind, p = event.type, event.payload
        r = self.active

        if kind == "input.commit":
            if not p.text.strip():
                self._emit("diagnostic", code="empty_turn")
                return self._take()
            if p.mode in {"social", "spectator"} and self.profile != "local_pipeline":
                self._emit("diagnostic", code="social_requires_local_pipeline")
                return self._take()
            if p.friend is not None and p.friend not in self.participants:
                self._emit("diagnostic", code="friend_not_in_room")
                return self._take()
            if p.mode in {"social", "spectator"} and len(self.participants) < 2:
                self._emit("diagnostic", code="group_requires_two_friends")
                return self._take()
            self._commit_human(p.text, now, tapped=p.friend, mode=p.mode)
        elif kind == "control.end":
            self._invalidate("leave")
            self.ended = True
            self.clear_memory()
            self._effects.append(Effect("end"))

        elif kind == "control.clear_memory":
            # Revoke every grant before clearing, including pending prediction.
            self._invalidate("memory_cleared")
            self.revision += 1
            self.clear_memory()
            self._emit("memory.cleared")

        elif kind == "control.stop":
            # A delayed Stop for an old grant must not clear a new round or reply.
            if event.grant is None or (r and event.grant == r.id):
                self._invalidate("stop")

        elif kind == "control.mute":
            self.muted = p.muted
            self._effects.append(Effect("input_mute", data={"muted": p.muted}))

        elif kind == "interrupt.candidate":
            expected = r.id if r else None
            if self.muted or event.grant != expected or self.candidate:
                return []
            self.candidate = Interruption(p.candidate, expected, self.revision, now + 0.4)
            if r:
                ceiling = min(p.played_samples, r.sent)
                r.history_ceiling = (
                    min(r.history_ceiling, ceiling) if r.history_ceiling is not None else ceiling
                )
            self._emit("interrupt.pending", expected, candidate=p.candidate)

        elif kind in ("interrupt.clear", "interrupt.confirm"):
            c = self.candidate
            if (
                not c
                or c.id != p.candidate
                or c.grant != event.grant
                or c.revision != self.revision
            ):
                return []
            if kind == "interrupt.confirm":
                self._invalidate("human_takeover")
                self.revision += 1
            else:
                self.candidate = None
                self._emit("interrupt.cleared", event.grant, candidate=p.candidate)
                if not self.active and self.invitations:
                    self.next_at = now + self.listen_window

        elif kind == "output.ready":
            if r and self.current(event.grant or "") and p.binding == r.binding and not r.ready:
                r.ready = True
                self._effects.append(Effect("ready", r.id))

        elif kind == "output.started":
            if r and self.current(event.grant or "") and r.ready and p.binding == r.binding:
                r.audible = True

        elif kind in ("output.progress", "output.drained"):
            if not (r and self.current(event.grant or "") and r.ready and p.binding == r.binding):
                return []
            # Do not clamp a forged receipt into a valid final acknowledgement.
            if p.played_samples > r.sent:
                self._emit("diagnostic", r.id, code="receipt_ahead_of_media")
                return self._take()
            if p.confidence == "render_estimate":
                r.acknowledged = max(r.acknowledged, p.played_samples)
            if kind == "output.drained":
                r.drained = True
                self._try_drain(now)

        self._emit("room.state", **self.snapshot())
        return self._take()

    def _commit_human(self, text, now, *, tapped=None, mode="direct", evidence="typed"):
        self._invalidate("superseded")
        self.revision += 1
        if mode in {"social", "spectator"}:
            self.social_mode = mode
            # Total budget is four grants, including the first speaker.
            self.social_remaining = 3
            evidence = "spectator_topic" if mode == "spectator" else "social_topic"
            speakers = [social_speaker(text, preferred=tapped, participants=self.participants)]
            reason = mode
        else:
            speakers, reason = select_speakers(
                text, tapped=tapped, mode=mode, last_speaker=self.last_speaker,
                last_spoken=self.last_spoken, participants=self.participants,
            )
        entry = LedgerEntry("human", "you", text.strip(), self.revision, evidence=evidence)
        self.ledger.append(entry)
        if self.profile == "local_pipeline":
            for friend in speakers:
                self.personal[friend].append(entry)
        self.invitations.extend(speakers)
        self._emit("routing.selected", speakers=speakers, reason=reason)
        self._grant_next(now)

    def commit_recognized(self, text: str, revision: int, now: float) -> list[Effect]:
        if self.ended or self.muted or self.candidate or self.revision != revision:
            return []
        if not text.strip():
            return []
        self._commit_human(text[:2000], now, evidence="recognized")
        self._emit("room.state", **self.snapshot())
        return self._take()

    def bind(self, grant: str, binding: str) -> list[Effect]:
        if not self.current(grant) or not self.active or self.active.binding is not None:
            return []
        self.active.binding = binding
        self._emit(
            "output.bind",
            grant,
            binding=binding,
            speaker=self.active.speaker,
            sample_rate=SAMPLE_RATE,
        )
        return self._take()

    def declare(self, grant: str, clause: Clause) -> list[Effect]:
        if not self.current(grant) or not self.active:
            return []
        expected = self.active.clauses[-1].end if self.active.clauses else 0
        if clause.start != expected or clause.end <= clause.start:
            raise ValueError("non-contiguous clause alignment")
        self.active.clauses.append(clause)
        self._emit(
            "output.caption",
            grant,
            speaker=self.active.speaker,
            text=clause.text,
            start=clause.start,
            end=clause.end,
            provisional=True,
        )
        return self._take()

    def sent(self, grant: str, end_sample: int) -> None:
        if self.current(grant) and self.active and self.active.ready:
            declared = self.active.clauses[-1].end if self.active.clauses else 0
            if not self.active.sent <= end_sample <= declared:
                raise ValueError("invalid media offset")
            self.active.sent = end_sample

    def done(self, grant: str, now: float) -> list[Effect]:
        if self.current(grant) and self.active:
            self.active.production_done = True
            total = self.active.clauses[-1].end if self.active.clauses else 0
            self._emit("output.complete", grant, total_samples=total)
            self._try_drain(now)
        return self._take()

    def fail(self, grant: str, code: str) -> list[Effect]:
        if self.current(grant):
            self._invalidate(code)
            self._emit("diagnostic", code=code)
        return self._take()

    def tick(self, now: float) -> list[Effect]:
        if self.ended:
            return []
        if self.candidate and now >= self.candidate.deadline:
            # Missing verdicts fail closed, rather than leaving gain ducked forever.
            self._invalidate("candidate_timeout")
            self.revision += 1
            self._emit("room.state", **self.snapshot())
        if self.next_at is not None and now >= self.next_at and not self.candidate:
            self._grant_next(now)
        return self._take()
