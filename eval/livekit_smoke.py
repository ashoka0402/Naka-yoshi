"""Real self-hosted LiveKit + Opus + worker smoke. No browser/acoustic claims.

Optional --server starts the official server binary with the loopback-only
config. --start-api starts a temporary API. Requires pip install -e '.[rtc,dev]'.
Records contain codes/counts, never tokens, microphone PCM, or conversation.
"""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
import websockets
from livekit import rtc

ROOT = Path(__file__).resolve().parents[1]
DEV_SECRET = "development-only-change-this-secret-123456"


async def exercise():
    checks = []
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8000", trust_env=False) as http:
        response = await http.post(
            "/v1/rooms", json={"request_id": str(uuid.uuid4()), "transport": "livekit"}
        )
        response.raise_for_status()
        joined = response.json()
        human = rtc.Room()
        mic = rtc.AudioSource(24000, 1, queue_size_ms=60)
        readers = []
        streams = []
        ready: dict[str, asyncio.Event] = {}
        voiced: dict[str, asyncio.Event] = {}
        samples: dict[str, int] = {}
        mic_task = None
        input_samples = 0
        seq = 0

        async def read(track, sid):
            stream = rtc.AudioStream(
                track, sample_rate=24000, num_channels=1, frame_size_ms=20, capacity=10
            )
            streams.append(stream)
            async for item in stream:
                samples[sid] = samples.get(sid, 0) + item.frame.samples_per_channel
                if any(abs(x) > 200 for x in item.frame.data):
                    voiced.setdefault(sid, asyncio.Event()).set()

        @human.on("track_subscribed")
        def subscribed(track, publication, participant):
            if participant.identity == joined["media"]["worker_identity"]:
                ready.setdefault(publication.sid, asyncio.Event()).set()
                readers.append(asyncio.create_task(read(track, publication.sid)))

        async def transmit_mic():
            frame = rtc.AudioFrame(b"\xf4\x01\x0c\xfe" * 240, 24000, 1, 480)
            while True:
                await mic.capture_frame(frame)
                await asyncio.sleep(0.02)

        try:
            async with websockets.connect(
                f"ws://127.0.0.1:8000/v1/rooms/{joined['room']}/stream",
                origin="http://127.0.0.1:3000",
                subprotocols=["agf.v1"],
                proxy=None,
            ) as ws:
                await ws.send(json.dumps({"type": "authenticate", "token": joined["token"]}))

                async def receive():
                    nonlocal input_samples
                    raw = await asyncio.wait_for(ws.recv(), timeout=15)
                    assert isinstance(raw, str), "WebRTC mode must not duplicate audio on control"
                    event = json.loads(raw)
                    if (
                        event["type"] == "diagnostic"
                        and event["payload"].get("code") == "rtc_input"
                    ):
                        input_samples = max(input_samples, event["payload"]["samples"])
                    return event

                async def until(kind, grant=None):
                    async with asyncio.timeout(20):
                        while True:
                            event = await receive()
                            if event["type"] == kind and (grant is None or event["grant"] == grant):
                                return event

                async def send(kind, payload=None, grant=None):
                    nonlocal seq
                    seq += 1
                    await ws.send(
                        json.dumps(
                            {
                                "v": 1,
                                "room": joined["room"],
                                "incarnation": joined["incarnation"],
                                "id": str(uuid.uuid4()),
                                "seq": seq,
                                "grant": grant,
                                "type": kind,
                                "payload": payload or {},
                            }
                        )
                    )

                snapshot = await until("room.snapshot")
                assert len(snapshot["payload"]["roster"]) == 4
                await asyncio.wait_for(
                    human.connect(joined["media"]["url"], joined["media"]["token"]), timeout=10
                )
                track = rtc.LocalAudioTrack.create_audio_track("human-mic", mic)
                await human.local_participant.publish_track(
                    track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
                )
                mic_task = asyncio.create_task(transmit_mic())
                async with asyncio.timeout(8):
                    while input_samples == 0:
                        await receive()
                checks.append("real_opus_microphone_reaches_only_authorized_worker")

                await send("input.commit", {"text": "Kaito, test the handoff.", "friend": "mira"})
                bound = await until("output.bind")
                old, sid_a = bound["grant"], bound["payload"]["binding"]
                await asyncio.wait_for(ready.setdefault(sid_a, asyncio.Event()).wait(), 6)
                await send("output.ready", {"binding": sid_a}, old)
                await asyncio.wait_for(voiced.setdefault(sid_a, asyncio.Event()).wait(), 6)
                await send("output.started", {"binding": sid_a}, old)
                checks.append("first_reply_decodes_as_non_silent_opus_on_its_own_sid")
                await send("control.stop", grant=old)
                finished = await until("output.finished", old)
                assert not finished["payload"]["heard_text"]
                before = input_samples
                checks.append("stop_retires_reply_without_committing_unheard_text")

                await send(
                    "input.commit",
                    {"text": "Wait, Shin, it was the introduction.", "friend": None},
                )
                bound = await until("output.bind")
                new, sid_b = bound["grant"], bound["payload"]["binding"]
                assert sid_a != sid_b and old != new
                await asyncio.wait_for(ready.setdefault(sid_b, asyncio.Event()).wait(), 6)
                await send("control.stop", grant=old)
                await send("output.ready", {"binding": sid_b}, new)
                await asyncio.wait_for(voiced.setdefault(sid_b, asyncio.Event()).wait(), 6)
                await send("output.started", {"binding": sid_b}, new)
                checks.append("named_handoff_uses_new_sid_and_ignores_old_targeted_stop")
                await until("output.complete", new)
                await asyncio.sleep(0.5)
                await send(
                    "output.drained",
                    {"binding": sid_b, "played_samples": 0, "confidence": "uncertain"},
                    new,
                )
                finished = await until("output.finished", new)
                assert finished["payload"]["reason"] == "drained"
                assert finished["payload"]["heard_text"] == ""
                checks.append("uncalibrated_webrtc_drain_cannot_commit_assistant_facts")
                assert input_samples > before
                checks.append("same_microphone_stream_continues_across_stop_and_handoff")
                await send("control.end")
        finally:
            tasks = readers + ([mic_task] if mic_task else [])
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for stream in streams:
                await stream.aclose()
            mic.clear_queue()
            await mic.aclose()
            await human.disconnect()
    return checks


def wait_http(url, process):
    with httpx.Client(trust_env=False) as http:
        for _ in range(100):
            if process and process.poll() is not None:
                return False
            try:
                if http.get(url, timeout=0.2).is_success:
                    return True
            except httpx.HTTPError:
                pass
            time.sleep(0.05)
    return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--server", help="Path to installed livekit-server; starts a local test server"
    )
    parser.add_argument("--start-api", action="store_true")
    args = parser.parse_args()
    output = ROOT / "artifacts/livekit-smoke.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    report = {"status": "not_run", "checks": [], "browser_or_acoustic_measurement": False}
    processes, logs = [], []
    started = time.monotonic()
    try:
        if args.server:
            log_path = ROOT / "artifacts/livekit-server.log"
            log = log_path.open("w")
            logs.append(log)
            server = subprocess.Popen(
                [str(Path(args.server).resolve()), "--config", str(ROOT / "infra/livekit.yaml")],
                stdout=log,
                stderr=log,
            )
            processes.append(server)
            if not wait_http("http://127.0.0.1:7880", server):
                text = log_path.read_text()
                report.update(
                    status="blocked",
                    reason=(
                        "environment_denied_network_interface_discovery"
                        if "netlink" in text and "operation not permitted" in text
                        else "livekit_server_unavailable"
                    ),
                )
                return 2
        if args.start_api:
            log = (ROOT / "artifacts/livekit-api.log").open("w")
            logs.append(log)
            env = {
                **os.environ,
                "LIVEKIT_URL": "ws://127.0.0.1:7880",
                "LIVEKIT_API_KEY": "devkey",
                "LIVEKIT_API_SECRET": DEV_SECRET,
            }
            api = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "services.api.app:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8000",
                    "--no-access-log",
                ],
                cwd=ROOT,
                env=env,
                stdout=log,
                stderr=log,
            )
            processes.append(api)
            if not wait_http("http://127.0.0.1:8000/health", api):
                raise RuntimeError("test_api_unavailable")
        report["checks"] = asyncio.run(exercise())
        report["status"] = "passed"
        return 0
    except Exception as error:
        report.update(status="failed", reason=type(error).__name__)
        return 1
    finally:
        for process in reversed(processes):
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        for log in logs:
            log.close()
        report["duration_ms"] = round((time.monotonic() - started) * 1000)
        output.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report))


if __name__ == "__main__":
    raise SystemExit(main())
