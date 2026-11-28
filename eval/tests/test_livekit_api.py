import pytest
from fastapi.testclient import TestClient

pytest.importorskip("livekit.rtc")

from services.api.app import app, rooms


def configured(monkeypatch):
    monkeypatch.setenv("LIVEKIT_API_KEY", "devkey")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "x" * 32)
    monkeypatch.setenv("LIVEKIT_URL", "ws://127.0.0.1:7880")


def test_livekit_requires_explicit_configuration_without_allocating_a_room(monkeypatch):
    monkeypatch.delenv("LIVEKIT_API_KEY", raising=False)
    monkeypatch.delenv("LIVEKIT_API_SECRET", raising=False)
    with TestClient(app) as client:
        response = client.post(
            "/v1/rooms", json={"request_id": "request-without-media-keys", "transport": "livekit"}
        )
        assert response.status_code == 503 and not rooms


def test_livekit_create_keeps_api_secret_server_side_and_does_not_silently_switch(monkeypatch):
    monkeypatch.setenv("LIVEKIT_API_KEY", "devkey")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "x" * 32)
    monkeypatch.setenv("LIVEKIT_URL", "ws://127.0.0.1:7880")
    with TestClient(app) as client:
        response = client.post(
            "/v1/rooms", json={"request_id": "rtc-request-idempotence", "transport": "livekit"}
        )
        assert response.status_code == 201
        data = response.json()
        assert data["transport"] == "livekit" and data["media"]["worker_identity"]
        assert "x" * 32 not in response.text
        conflict = client.post(
            "/v1/rooms", json={"request_id": "rtc-request-idempotence", "transport": "diagnostic"}
        )
        assert conflict.status_code == 409


def test_failed_media_start_still_closes_worker_and_reclaims_room(monkeypatch):
    from starlette.websockets import WebSocketDisconnect

    configured(monkeypatch)
    closed = []

    class Failing:
        def __init__(self, *args):
            pass

        async def start(self):
            raise RuntimeError("simulated_media_connect_failure")

        async def close(self):
            closed.append(True)
            raise RuntimeError("simulated_native_close_failure")

    monkeypatch.setattr("services.room.livekit_runtime.LiveKitRuntime", Failing)
    with TestClient(app) as client:
        response = client.post(
            "/v1/rooms", json={"request_id": "request-failed-media-start", "transport": "livekit"}
        )
        joined = response.json()
        with client.websocket_connect(
            f"/v1/rooms/{joined['room']}/stream",
            subprotocols=["agf.v1"],
            headers={"origin": "http://localhost:3000"},
        ) as ws:
            ws.send_json({"type": "authenticate", "token": joined["token"]})
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()
        assert closed == [True] and not rooms
