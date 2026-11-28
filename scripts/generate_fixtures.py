"""Offline original speech using FFmpeg's bundled Flite synthesizer; no voice API."""

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "eval/fixtures/speech"
SPEECH = {
    "mira": (
        "slt",
        [
            "I am Kaito. This is a recorded voice test. You can interrupt me at any time.",
            "Try calling Neha tomorrow. This second sentence must stay out of memory if unheard.",
        ],
    ),
    "kabir": (
        "rms",
        [
            "I am Shin. That was a clean handoff. Only one friend should be speaking.",
            "This is recorded test audio. Say wait, press stop, or invite another friend.",
        ],
    ),
    "anya": (
        "awb",
        [
            "I am Yuki. I have the floor now. The other three friends are listening.",
            "This is a recorded test. A canceled reply must never come back after I start.",
        ],
    ),
    "rohan": (
        "kal",
        [
            "I am Sakura. One microphone, four friends, and one voice at a time.",
            "This is recorded speech for testing. The real conversation engine comes next.",
        ],
    ),
}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = {
        "sample_rate": 24000,
        "kind": "original_synthetic_test_speech",
        "generator": "FFmpeg Flite, offline",
        "speakers": {},
    }
    for speaker, (voice, texts) in SPEECH.items():
        clauses = []
        for i, text in enumerate(texts):
            name = f"{speaker}-{i}.wav"
            subprocess.run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    f"flite=text='{text}':voice={voice}",
                    "-ar",
                    "24000",
                    "-ac",
                    "1",
                    "-c:a",
                    "pcm_s16le",
                    str(OUT / name),
                ],
                check=True,
            )
            clauses.append({"text": text, "file": name})
        manifest["speakers"][speaker] = {"voice": voice, "clauses": clauses}
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print("Generated four local voices, two aligned clauses each.")


if __name__ == "__main__":
    main()
