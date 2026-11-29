"""Exercise actual resident STT, LLM and TTS models. No provider stubs or fallbacks."""

import argparse
import asyncio
import json
import re
import sys
import time
import unicodedata
import wave
from contextlib import aclosing
from pathlib import Path

from services.room.adapters.fixture import load_fixture
from services.room.adapters.local import LocalPipeline
from services.room.controller import SAMPLE_RATE, LedgerEntry
from services.room.routing import ROSTER


def words(text):
    # Devanagari combining marks are part of words, not punctuation.
    normalized = unicodedata.normalize("NFC", text).casefold()
    return "".join(
        char if unicodedata.category(char)[0] in {"L", "M", "N"} else " "
        for char in normalized
    ).split()


def cases(manifest):
    for persona in ROSTER:
        fixture = load_fixture(persona.id)[0]
        yield "en", persona, fixture.text, fixture.pcm16
    if manifest is None:
        return
    entries = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(entries, list) or not entries:
        raise ValueError("missing_multilingual_cases")
    languages = set()
    for item in entries:
        language = item["language"]
        require(language in {"hi", "hinglish"}, "invalid_language")
        reference = item["reference"]
        require(bool(words(reference)), "empty_reference")
        require(bool(re.search(r"[\u0900-\u097f]", reference)), "missing_devanagari_reference")
        if language == "hinglish":
            require(bool(re.search(r"[a-zA-Z]", reference)), "missing_english_reference")
        persona = next(p for p in ROSTER if p.name == item["speaker"])
        audio = manifest.parent / item["wav"]
        with wave.open(str(audio), "rb") as wav:
            require(
                (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) ==
                (1, 2, SAMPLE_RATE), "invalid_reference_pcm"
            )
            require(0 < wav.getnframes() <= SAMPLE_RATE * 20, "invalid_reference_duration")
            pcm = wav.readframes(wav.getnframes())
        require(any(pcm), "silent_reference")
        languages.add(language)
        yield language, persona, reference, pcm
    require(languages == {"hi", "hinglish"}, "missing_language_coverage")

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

async def exercise(report, manifest=None):
    pipeline = LocalPipeline()
    started = time.perf_counter()
    await pipeline.warm()
    report["warm_ms"] = round((time.perf_counter() - started) * 1000)
    for language, persona, reference, pcm in cases(manifest):
        started = time.perf_counter()
        transcript = await pipeline.recognize(pcm)
        stt_ms = round((time.perf_counter() - started) * 1000)
        wer = word_error_rate(reference, transcript)
        require(wer <= 0.5, "recognition_word_error_rate_exceeded")
        context = (LedgerEntry("human", "you", transcript, 1, evidence="recognized"),)
        started = time.perf_counter()
        samples = 0
        count = 0
        first_clause_ms = None
        generated = []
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
                if language != "en":
                    generated.append(clause)
        reply_ms = round((time.perf_counter() - started) * 1000)
        require(count > 0, "missing_speech")
        require(samples >= SAMPLE_RATE // 10, "speech_too_short")
        check = {
            "language": language,
            "speaker": persona.name,
            "stt_ms": stt_ms,
            "word_error_rate": round(wer, 3),
            "first_clause_ms": first_clause_ms,
            "dialogue_and_tts_ms": reply_ms,
            "clauses": count,
            "audio_ms": round(samples / SAMPLE_RATE * 1000),
        }
        if language != "en":
            reply_text = " ".join(clause.text for clause in generated)
            require(bool(re.search(r"[\u0900-\u097f]", reply_text)), "reply_missing_hindi")
            if language == "hinglish":
                require(bool(re.search(r"[a-zA-Z]", reply_text)), "reply_missing_english")
            # Round-trip each real synthesized clause through the configured ASR.
            decoded = []
            for clause in generated:
                decoded.append(await pipeline.recognize(clause.pcm16))
            roundtrip_wer = word_error_rate(reply_text, " ".join(decoded))
            check["tts_roundtrip_wer"] = round(roundtrip_wer, 3)
            report["checks"].append(check)
            require(roundtrip_wer <= 0.65, "tts_roundtrip_word_error_rate_exceeded")
        else:
            report["checks"].append(check)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", default="artifacts/local-inference-smoke.json")
    parser.add_argument("--multilingual-manifest", type=Path)
    args = parser.parse_args()
    report = {
        "status": "failed",
        "kind": "real_local_models_with_reference_audio",
        "multilingual_requested": args.multilingual_manifest is not None,
        "acoustic_measurement": False,
        "checks": [],
    }
    try:
        asyncio.run(exercise(report, args.multilingual_manifest))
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
