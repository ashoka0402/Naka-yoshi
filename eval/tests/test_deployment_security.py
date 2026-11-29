"""Exercise actual security configuration and protected API/WS admission."""

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from services.api.app import app
from services.api.security import Security, TokenBucket


def test_deployment_fails_closed_without_secret(monkeypatch):
    monkeypatch.setenv("NAKAYOSHI_DEPLOYMENT", "1")
    monkeypatch.setenv("NAKAYOSHI_PUBLIC_ORIGIN", "https://example.invalid")
    monkeypatch.delenv("NAKAYOSHI_PROXY_TOKEN", raising=False)
    with pytest.raises(ValueError):
        Security.from_environment()


def test_protected_create_join_and_abandon(monkeypatch):
    monkeypatch.setenv("NAKAYOSHI_DEPLOYMENT", "1")
    monkeypatch.setenv("NAKAYOSHI_PUBLIC_ORIGIN", "https://example.invalid")
    monkeypatch.setenv("NAKAYOSHI_PROXY_TOKEN", "a" * 64)
    headers = {"origin": "https://example.invalid", "x-nakayoshi-proxy-token": "a" * 64}
    body = {"request_id": "deployment-test-request"}
    with TestClient(app) as client:
        assert client.post("/v1/rooms", json=body).status_code == 403
        assert client.post(
            "/v1/rooms", json=body, headers={**headers, "origin": "https://evil.invalid"}
        ).status_code == 403
        response = client.post("/v1/rooms", json=body, headers=headers)
        assert response.status_code == 201
        assert response.headers["cache-control"] == "no-store"
        joined = response.json()
        url = f"/v1/rooms/{joined['room']}/stream"
        with pytest.raises(WebSocketDisconnect), client.websocket_connect(
            url, subprotocols=["agf.v1"], headers={"origin": headers["origin"]}
        ):
            pass
        with client.websocket_connect(url, subprotocols=["agf.v1"], headers=headers) as ws:
            ws.send_json({"type": "authenticate", "token": joined["token"]})
            assert ws.receive_json()["type"] == "room.snapshot"


def test_bucket_refills_and_bounds_burst():
    bucket = TokenBucket(2, 3, 0)
    assert all(bucket.take(0) for _ in range(3))
    assert not bucket.take(0)
    assert bucket.take(0.5)
    assert not bucket.take(0.5)
