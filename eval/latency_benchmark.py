"""Real model + running ASGI loopback benchmark; no acoustic playback claims.

Run a configured, prewarmed API separately. Replay original reference PCM at
20 ms cadence, send explicit candidate/confirm, and time first received audio.
Stop after first packet; never synthesize playback receipts.
"""

import argparse
import asyncio
import json
import platform
import struct
import sys
import time
import uuid
from pathlib import Path

import httpx
import websockets

from services.room.adapters.fixture import load_fixture
from services.room.endpoint import AdaptiveEndpoint
from services.room.latency import summarize_ms
from services.room.routing import ROSTER


async def trial(http, persona):
    fixture = load_fixture(persona.id)[0]
    pcm = fixture.pcm16
    frames = [pcm[i:i + 960].ljust(960, b"\0") for i in range(0, len(pcm), 960)]
    voiced = [i for i, frame in enumerate(frames) if AdaptiveEndpoint.energy(frame)[0] >= 350]
    if not voiced:
        raise RuntimeError("no_voiced_reference")
    frames = frames[:voiced[-1] + 1]
    if len(frames) > 900:
        raise RuntimeError("reference_too_long")
    response = await http.post("/v1/rooms", json={
        "request_id": str(uuid.uuid4()), "profile": "local_pipeline",
    })
    response.raise_for_status()
    joined = response.json()
    seq = 0
    last_voice = None
    first = None
    binding = None
    grant = None

    async with websockets.connect(
        f"ws://127.0.0.1:8000/v1/rooms/{joined['room']}/stream",
        origin="http://127.0.0.1:3000", subprotocols=["agf.v1"], proxy=None,
    ) as ws:
        await ws.send(json.dumps({"type": "authenticate", "token": joined["token"]}))
        snapshot = json.loads(await asyncio.wait_for(ws.recv(), 10))
        if snapshot["payload"]["profile"] != "local_pipeline":
            raise RuntimeError("wrong_profile")

        async def send(kind, payload=None, target=None):
            nonlocal seq
            seq += 1
            await ws.send(json.dumps({
                "v": 1, "room": joined["room"], "incarnation": joined["incarnation"],
                "id": str(uuid.uuid4()), "seq": seq, "type": kind, "grant": target,
                "payload": payload or {},
            }))

        async def replay():
            nonlocal last_voice
            started = time.perf_counter()
            for index, frame in enumerate(frames):
                if index == 0:
                    await send("interrupt.candidate", {
                        "candidate": "benchmark", "input_sample": 0, "played_samples": 0,
                    })
                    await send("interrupt.confirm", {
                        "candidate": "benchmark", "reason": "manual",
                    })
                await ws.send(frame)
                if index == len(frames) - 1:
                    last_voice = time.perf_counter()
                await asyncio.sleep(max(0, started + (index + 1) * 0.02 - time.perf_counter()))
            for _ in range(50):
                await ws.send(bytes(960))
                await asyncio.sleep(0.02)

        async def receive():
            nonlocal first, binding, grant
            while True:
                raw = await ws.recv()
                if isinstance(raw, bytes):
                    size = struct.unpack("<I", raw[:4])[0]
                    header = json.loads(raw[4:4 + size])
                    if (
                        header["grant"] != grant or header["binding"] != binding
                        or header["offset"] != 0 or not raw[4 + size:]
                    ):
                        raise RuntimeError("invalid_first_audio")
                    first = time.perf_counter()
                    return
                event = json.loads(raw)
                if event["type"] == "output.bind":
                    grant = event["grant"]
                    binding = event["payload"]["binding"]
                    await send("output.ready", {"binding": binding}, grant)
                elif event["type"] == "output.finished":
                    raise RuntimeError("reply_finished_before_audio")

        sender = asyncio.create_task(replay())
        receiver = asyncio.create_task(receive())
        try:
            await asyncio.wait_for(receiver, 60)
            if last_voice is None or first < last_voice:
                raise RuntimeError("premature_endpoint")
            await send("control.stop", target=grant)
            return round((first - last_voice) * 1000, 2)
        finally:
            sender.cancel()
            receiver.cancel()
            await asyncio.gather(sender, receiver, return_exceptions=True)
            await send("control.end")


async def run(report, count):
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8000", trust_env=False) as http:
        health = (await http.get("/health")).raise_for_status().json()
        if not health.get("local_pipeline_warmed"):
            raise RuntimeError("prewarm_required")
        report["prediction_enabled"] = health["prediction_enabled"]
        for index in range(count):
            persona = ROSTER[index % len(ROSTER)]
            try:
                duration = await trial(http, persona)
                report["trials"].append({"speaker": persona.name, "first_pcm_ms": duration})
            except Exception as error:
                report["trials"].append({
                    "speaker": persona.name, "failure_type": type(error).__name__,
                })
            await asyncio.sleep(0.5)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--trials", type=int, default=20)
    parser.add_argument("--report", default="artifacts/latency-benchmark.json")
    args = parser.parse_args()
    if not 1 <= args.trials <= 100:
        parser.error("trials must be 1–100")
    report = {
        "kind": "real_local_models_loopback_first_pcm",
        "acoustic_measurement": False, "synthetic_playback_receipts": False,
        "input": "original prerecorded English speech, 20 ms frame replay",
        "client_platform": platform.platform(), "client_processor": platform.processor(),
        "python": platform.python_version(), "requested_trials": args.trials,
        "trials": [],
    }
    try:
        asyncio.run(run(report, args.trials))
    except Exception as error:
        report["failure_type"] = type(error).__name__
    values = [item["first_pcm_ms"] for item in report["trials"] if "first_pcm_ms" in item]
    report["first_pcm_ms"] = summarize_ms(values)
    report["failed_trials"] = args.trials - len(values)
    report["status"] = "passed" if len(values) == args.trials else "failed"
    path = Path(args.report)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
