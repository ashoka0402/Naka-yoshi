"""Exercise the running ASGI worker over real HTTP/WebSocket, without a browser.

Receipts here are synthetic. This verifies transport/lifecycle, not acoustics.
"""

import argparse
import asyncio
import json
import struct
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
import websockets


async def main():
    started = time.monotonic()
    checks = []
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8000", trust_env=False) as http:
        response = await http.post("/v1/rooms", json={"request_id": str(uuid.uuid4())})
        response.raise_for_status()
        joined = response.json()
        seq = 0

        async with websockets.connect(
            f"ws://127.0.0.1:8000/v1/rooms/{joined['room']}/stream",
            origin="http://127.0.0.1:3000",
            subprotocols=["agf.v1"],
            proxy=None,
        ) as ws:
            await ws.send(json.dumps({"type": "authenticate", "token": joined["token"]}))
            snapshot = json.loads(await ws.recv())
            assert [p["name"] for p in snapshot["payload"]["roster"]] == [
                "Kaito", "Shin", "Yuki", "Sakura",
            ]
            checks.append("authenticated_five_seat_snapshot")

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
                            "type": kind,
                            "grant": grant,
                            "payload": payload or {},
                        }
                    )
                )

            async def bound_to(friend):
                while True:
                    event = json.loads(await asyncio.wait_for(ws.recv(), 6))
                    if event["type"] == "output.bind":
                        assert event["payload"]["speaker"] == friend
                        return event["grant"], event["payload"]["binding"]

            await send("input.commit", {"text": "Kaito, test the gate.", "friend": "mira"})
            old, binding = await bound_to("mira")
            await send("output.ready", {"binding": binding}, old)
            packets = 0
            while packets < 4:
                value = await asyncio.wait_for(ws.recv(), 3)
                if isinstance(value, bytes):
                    packets += 1
            await send("control.stop", grant=old)
            while True:
                value = await asyncio.wait_for(ws.recv(), 3)
                if isinstance(value, str):
                    event = json.loads(value)
                    if event["type"] == "output.finished" and event["grant"] == old:
                        assert event["payload"]["heard_text"] == ""
                        break
            checks.append("live_producer_stop_excludes_unacknowledged_text")

            await send(
                "input.commit", {"text": "Wait, Shin, it was the introduction.", "friend": None}
            )
            new, binding = await bound_to("kabir")
            assert old != new
            await send("control.stop", grant=old)  # stale targeted Stop after next grant
            await send("output.ready", {"binding": binding}, new)
            expected = 0
            completed = False
            while not completed:
                value = await asyncio.wait_for(ws.recv(), 3)
                if isinstance(value, bytes):
                    size = struct.unpack("<I", value[:4])[0]
                    header = json.loads(value[4 : 4 + size])
                    assert header["grant"] == new and header["binding"] == binding
                    assert header["offset"] == expected
                    assert header["rate"] == 24000
                    expected += (len(value) - 4 - size) // 2
                    if expected % 4800 == 0:
                        await send(
                            "output.progress",
                            {
                                "binding": binding,
                                "played_samples": max(0, expected - 2880),
                                "confidence": "render_estimate",
                            },
                            new,
                        )
                else:
                    event = json.loads(value)
                    if event["type"] == "output.complete" and event["grant"] == new:
                        assert event["payload"]["total_samples"] == expected
                        completed = True
            checks.append("continuous_tagged_pcm_has_no_old_media_or_sample_gaps")
            await send(
                "output.drained",
                {"binding": binding, "played_samples": expected, "confidence": "render_estimate"},
                new,
            )
            while True:
                event = json.loads(await asyncio.wait_for(ws.recv(), 3))
                if event["type"] == "output.finished" and event["grant"] == new:
                    assert event["payload"]["reason"] == "drained"
                    assert event["payload"]["heard_text"].startswith("I am Shin.")
                    break
            checks.append("producer_completion_and_client_drain_reconcile")
            await send("control.end")
        # A second create after closure exercises registry cleanup.
        for _ in range(20):
            response = await http.post("/v1/rooms", json={"request_id": str(uuid.uuid4())})
            if response.status_code == 201:
                break
            await asyncio.sleep(0.02)
        response.raise_for_status()
        second = response.json()
        assert second["incarnation"] != joined["incarnation"]
        await http.post(f"/v1/rooms/{second['room']}/abandon", json={"token": second["token"]})
        checks.append("leave_reclaims_room_and_rejoin_gets_new_incarnation")
    report = {
        "passed": True,
        "kind": "running_asgi_wire_smoke",
        "synthetic_receipts": True,
        "browser_or_acoustic_measurement": False,
        "checks": checks,
        "duration_ms": round((time.monotonic() - started) * 1000),
    }
    path = Path("artifacts/wire-smoke.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(path.write_text, json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--start-api", action="store_true", help="Start and stop a test API process"
    )
    options = parser.parse_args()
    process = None
    try:
        if options.start_api:
            process = subprocess.Popen(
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
                ]
            )
            with httpx.Client(trust_env=False) as client:
                for _ in range(100):
                    if process.poll() is not None:
                        raise SystemExit("Test API exited before readiness.")
                    try:
                        if client.get("http://127.0.0.1:8000/health", timeout=0.2).is_success:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(0.05)
                else:
                    raise SystemExit("Test API did not become ready.")
        asyncio.run(main())
    finally:
        if process:
            process.terminate()
            process.wait(timeout=5)
