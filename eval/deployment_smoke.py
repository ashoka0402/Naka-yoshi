"""Exercise the actual TLS gateway, Basic Auth and authenticated WebSocket.

Only localhost CI's ephemeral Caddy certificate skips trust verification.
Never use this certificate bypass for a remote deployment.
"""

import asyncio
import base64
import json
import os
import ssl
import uuid

import httpx
import websockets


async def main():
    origin = "https://localhost"
    auth = (os.environ["NAKAYOSHI_OWNER"], os.environ["CI_GATEWAY_PASSWORD"])
    encoded = base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode()
    async with httpx.AsyncClient(base_url=origin, verify=False, trust_env=False) as client:
        assert (await client.get("/")).status_code == 401
        assert (await client.get("/health", auth=auth)).raise_for_status().json()["deployment"]
        assert "Nakayoshi" in (await client.get("/", auth=auth)).raise_for_status().text
        body = {"request_id": str(uuid.uuid4()), "participants": ["anya"]}
        assert (await client.post("/v1/rooms", auth=auth, json=body)).status_code == 403
        response = await client.post(
            "/v1/rooms", auth=auth, json=body, headers={"origin": origin}
        )
        response.raise_for_status()
        joined = response.json()
        assert joined["participants"] == ["anya"]
        context = ssl._create_unverified_context()
        async with websockets.connect(
            f"wss://localhost/v1/rooms/{joined['room']}/stream",
            origin=origin, subprotocols=["agf.v1"], ssl=context, proxy=None,
            additional_headers={"Authorization": f"Basic {encoded}"},
        ) as ws:
            await ws.send(json.dumps({"type": "authenticate", "token": joined["token"]}))
            snapshot = json.loads(await asyncio.wait_for(ws.recv(), 10))
            assert snapshot["type"] == "room.snapshot"
            assert [p["id"] for p in snapshot["payload"]["roster"]] == ["anya"]
            await ws.send(json.dumps({
                "v": 1, "room": joined["room"], "incarnation": joined["incarnation"],
                "id": "end", "seq": 1, "type": "control.end", "payload": {},
            }))
    print("TLS gateway, authenticated HTTP, exact origin and actual WSS checks passed")


if __name__ == "__main__":
    asyncio.run(main())
