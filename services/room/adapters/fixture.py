"""Pre-rendered, original diagnostic speech. It never pretends to be an LLM."""

import json
import wave
from functools import lru_cache
from pathlib import Path

from .contracts import ProcessingPolicy, SpeechClause

ASSETS = Path(__file__).resolve().parents[3] / "eval" / "fixtures" / "speech"


@lru_cache(maxsize=4)
def load_fixture(speaker: str) -> tuple[SpeechClause, ...]:
    ProcessingPolicy().authorize("local_fixture")
    manifest = json.loads((ASSETS / "manifest.json").read_text())
    result = []
    for item in manifest["speakers"][speaker]["clauses"]:
        with wave.open(str(ASSETS / item["file"]), "rb") as audio:
            if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, 24000):
                raise ValueError("unsupported fixture format")
            result.append(
                SpeechClause(
                    item["text"],
                    audio.readframes(audio.getnframes()),
                    24000,
                    manifest["speakers"][speaker]["voice"],
                )
            )
    return tuple(result)
