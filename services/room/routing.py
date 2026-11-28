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
    Persona("mira", "ひかり", "Thoughtful, notices the small details.", "slt"),
    Persona("kabir", "れん", "Dry humour, short sentences.", "rms"),
    Persona("anya", "あおい", "Curious, expressive, follows the story.", "awb"),
    Persona("rohan", "そら", "Direct, practical, gives a concrete example.", "kal"),
)
IDS = tuple(p.id for p in ROSTER)
NAMES = {persona.name: persona.id for persona in ROSTER}
NAME_PATTERN = "|".join((*IDS, *NAMES))


def select_speakers(
    text: str,
    *,
    tapped: FriendId | None = None,
    mode: str = "direct",
    last_speaker: FriendId | None = None,
    last_spoken: dict[FriendId, int] | None = None,
) -> tuple[list[FriendId], str]:
    """Conservative vocatives, explicit lists/rounds, then continuity and fairness.

    Deliberately not a general language-understanding implementation. In particular,
    quoted/reported names do not become invitations. A tap resolves ambiguity.
    """
    value = re.sub(r'["“][^"”]*["”]', "", text.lower()).strip()
    everyone = bool(re.search(r"\b(all four|each of you|everyone.s take|four takes)\b", value))
    is_round = mode == "round" or everyone
    if tapped:
        return ([tapped] + [p for p in IDS if p != tapped] if is_round else [tapped], "tap")
    first = re.search(rf"({NAME_PATTERN})\s+first\b", value)
    if is_round:
        head: FriendId = (NAMES.get(first.group(1), first.group(1)) if first else last_speaker or IDS[0])  # type: ignore
        return [head] + [p for p in IDS if p != head], "invited_round"
    pair = re.search(rf"({NAME_PATTERN})\s+and\s+({NAME_PATTERN})", value)
    if pair and not re.search(r"\b(said|told|were|are|met|yesterday)\b", value):
        return list(dict.fromkeys(NAMES.get(name, name) for name in pair.groups())), "explicit_list"  # type: ignore
    for persona in ROSTER:
        vocative = rf"(?:^|\b(?:hey|wait|actually|ruko|okay)\s*[,!:]?\s*)(?:{persona.id}|{persona.name})"
        addressed = re.search(
            vocative + r"(?:\s*[,!?:]|\s+(?:can|could|what|tell|please)\b)", value
        )
        if addressed:
            return [persona.id], "vocative"
    if last_speaker:
        return [last_speaker], "continuity"
    spoken = last_spoken or {}
    return [min(IDS, key=lambda p: (spoken.get(p, -1), IDS.index(p)))], "fair_tie"
