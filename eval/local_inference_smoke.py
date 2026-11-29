"""Exercise actual resident STT, LLM and TTS models. No provider stubs or fallbacks."""

import argparse
import asyncio
import json
import re
import sys
import time
from contextlib import aclosing
from pathlib import Path

from services.room.adapters.fixture import load_fixture
from services.room.adapters.local import LocalPipeline
from services.room.controller import SAMPLE_RATE, LedgerEntry
from services.room.routing import ROSTER


def words(text):
    return re.findall(r"\w+", text.casefold())

def word_error_rate(reference, actual):
    a, b = words(reference), words(actual)
    if not a:
        raise ValueError("empty_reference")
    previous = list(range(len(b) + 1))
    for i, word in enumerate(a, 1):
        row = [i]
        for j, observed in enumerate(b, 1):
            row.append(min(row[-1] + 1, previous[j] + 1,
                           previous[j - 1] + (word != observed)))
        previous = row
    return previous[-1] / len(a)

def require(condition, code):
    if not condition:
        raise RuntimeError(code)

async def exercise(report):
    pipeline = LocalPipeline()
    started = time.perf_counter()
    await pipeline.warm()
    report["warm_ms"] = round((time.perf_counter() - started) * 1000)
    for persona in ROSTER:
        # Existing original prerecorded English speech has a known reference.
        fixture = load_fixture(persona.id)[0]
        started = time.perf_counter()
        transcript = await pipeline.recognize(fixture.pcm16)
        stt_ms = round((time.perf_counter() - started) * 1000)
        wer = word_error_rate(fixture.text, transcript)
        require(wer <= 0.5, "recognition_word_error_rate_exceeded")
        context = (LedgerEntry("human", "you", transcript, 1, evidence="recognized"),)
        started = time.perf_counter()
        samples = 0
        count = 0
        first_clause_ms = None
        async with aclosing(pipeline.stream_reply(context, persona.id)) as stream:
            async for clause in stream:
                if first_clause_ms is None:
                    first_clause_ms = round((time.perf_counter() - started) * 1000)
                require(bool(clause.text.strip()), "empty_model_text")
                require(clause.voice == persona.name, "wrong_voice")
                require(clause.sample_rate == SAMPLE_RATE, "wrong_sample_rate")
                require(len(clause.pcm16) % 2 == 0, "invalid_pcm")
                require(any(clause.pcm16), "silent_pcm")
                samples += len(clause.pcm16) // 2
                count += 1
        reply_ms = round((time.perf_counter() - started) * 1000)
        require(count > 0, "missing_speech")
        require(samples >= SAMPLE_RATE // 10, "speech_too_short")
        report["checks"].append({
            "speaker": persona.name,
            "stt_ms": stt_ms,
            "word_error_rate": round(wer, 3),
            "first_clause_ms": first_clause_ms,
            "dialogue_and_tts_ms": reply_ms,
            "clauses": count,
            "audio_ms": round(samples / SAMPLE_RATE * 1000),
        })

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", default="artifacts/local-inference-smoke.json")
    args = parser.parse_args()
    report = {
        "status": "failed",
        "kind": "real_local_models_with_prerecorded_english_input",
        "acoustic_measurement": False,
        "checks": [],
    }
    try:
        asyncio.run(exercise(report))
        report["status"] = "passed"
    except Exception as error:
        # Do not print model paths, transcripts, or generated content.
        report["failure_type"] = type(error).__name__
    finally:
        output = Path(args.report)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report))
    return 0 if report["status"] == "passed" else 1

if __name__ == "__main__":
    sys.exit(main())
