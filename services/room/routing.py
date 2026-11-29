"""Bounded, deterministic four-person routing. No model or network call."""

import re
from dataclasses import dataclass

from .protocol import FriendId


@dataclass(frozen=True)
class Persona:
    id: FriendId
    name: str
    description: str
    voice: str


ROSTER = (
    Persona("mira", "Kaito", "Thoughtful, notices the small details.", "slt"),
    Persona("kabir", "Shin", "Dry humour, short sentences.", "rms"),
    Persona("anya", "Yuki", "Curious, expressive, follows the story.", "awb"),
    Persona("rohan", "Sakura", "Direct, practical, gives a concrete example.", "kal"),
)
IDS = tuple(p.id for p in ROSTER)
NAMES = {name: persona.id for persona in ROSTER for name in (persona.id, persona.name.lower())}
NAME_PATTERN = "|".join(map(re.escape, NAMES))


def select_speakers(
    text: str,
    *,
    tapped: FriendId | None = None,
    mode: str = "direct",
    last_speaker: FriendId | None = None,
    last_spoken: dict[FriendId, int] | None = None,
    participants: tuple[FriendId, ...] = IDS,
) -> tuple[list[FriendId], str]:
    """Conservative vocatives, explicit lists/rounds, then continuity and fairness.

    Deliberately not a general language-understanding implementation. In particular,
    quoted/reported names do not become invitations. A tap resolves ambiguity.
    """
    value = re.sub(r'["“][^"”]*["”]', "", text.lower()).strip()
    if not participants:
        raise ValueError("empty_participants")
    if tapped not in participants:
        tapped = None
    if last_speaker not in participants:
        last_speaker = None
    everyone = bool(re.search(r"\b(all four|each of you|everyone.s take|four takes)\b", value))
    is_round = mode == "round" or everyone
    if tapped:
        selected = [tapped] + [p for p in participants if p != tapped] if is_round else [tapped]
        return selected, "tap"
    first = re.search(rf"\b({NAME_PATTERN})\s+first\b", value)
    if is_round:
        requested = NAMES[first.group(1)] if first else None
        head = requested if requested in participants else last_speaker or participants[0]
        return [head] + [p for p in participants if p != head], "invited_round"
    pair = re.search(rf"\b({NAME_PATTERN})\s+and\s+({NAME_PATTERN})\b", value)
    if pair and not re.search(r"\b(said|told|were|are|met|yesterday)\b", value):
        selected = list(dict.fromkeys(
            NAMES[name] for name in pair.groups() if NAMES[name] in participants
        ))
        if selected:
            return selected, "explicit_list"
    addressed = re.search(
        rf"(?:^|\b(?:hey|wait|actually|ruko|okay)\s*[,!:]?\s*)({NAME_PATTERN})"
        r"(?:\s*[,!?:]|\s+(?:can|could|what|tell|please)\b)",
        value,
    )
    if addressed and NAMES[addressed.group(1)] in participants:
        return [NAMES[addressed.group(1)]], "vocative"
    if last_speaker:
        return [last_speaker], "continuity"
    spoken = last_spoken or {}
    return [min(participants, key=lambda p: (spoken.get(p, -1), IDS.index(p)))], "fair_tie"


# Small, transparent topic affinities; not a claim of semantic understanding.
TOPIC_WORDS = {
    "mira": {"feel", "feeling", "friend", "family", "remember", "sad", "happy", "worry"},
    "kabir": {"funny", "joke", "game", "meme", "weird", "fun", "laugh"},
    "anya": {"why", "story", "travel", "movie", "anime", "music", "curious"},
    "rohan": {"plan", "build", "work", "study", "fix", "idea", "project", "how"},
}


def social_speaker(
    text: str, *, previous=None, counts=None, preferred=None, participants=IDS
) -> FriendId:
    """Select one participant, respecting explicit addresses and avoiding repeats."""
    if preferred in participants and preferred != previous:
        return preferred
    value = re.sub(r'["“][^"”]*["”]', "", text.lower()).strip()
    addressed, reason = select_speakers(value, participants=participants)
    if reason == "vocative" and addressed[0] != previous:
        return addressed[0]
    words = set(re.findall(r"\w+", value))
    counts = counts or {}
    candidates = [friend for friend in participants if friend != previous]
    if not candidates:
        raise ValueError("no_social_participant")
    return max(
        candidates,
        key=lambda friend: (
            len(words & TOPIC_WORDS[friend]) - 2 * counts.get(friend, 0),
            -counts.get(friend, 0),
            -IDS.index(friend),
        ),
    )
