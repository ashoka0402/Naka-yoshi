import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from services.api.app import app, rooms


@pytest.fixture
def client():
    with TestClient(app) as value:
        yield value


def create(client):
    response = client.post("/v1/rooms", json={"request_id": "a-reproducible-request-id"})
    assert response.status_code == 201
    return response.json()


def test_health_discloses_fixture_and_no_external_inference(client):
    data = client.get("/health").json()
    assert data["inference"] == "prerecorded" and not data["billable_inference"]


def test_abandon_requires_matching_unused_ticket(client):
    joined = create(client)
    url = f"/v1/rooms/{joined['room']}/abandon"
    assert client.post(url, json={"token": "wrong"}).status_code == 204
    assert joined["room"] in rooms
    assert client.post(url, json={"token": joined["token"]}).status_code == 204
    assert joined["room"] not in rooms


def test_malformed_join_json_does_not_consume_room(client):
    joined = create(client)
    with client.websocket_connect(
        f"/v1/rooms/{joined['room']}/stream",
        subprotocols=["agf.v1"],
        headers={"origin": "http://localhost:3000"},
    ) as ws:
        ws.send_text("not json")
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    assert not rooms[joined["room"]].used


def test_create_is_idempotent_and_room_count_bounded(client):
    assert create(client) == create(client)
    assert client.post("/v1/rooms", json={"request_id": "another-request-id"}).status_code == 409


def test_untrusted_origin_cannot_create_or_join(client):
    assert (
        client.post(
            "/v1/rooms",
            json={"request_id": "a-reproducible-request-id"},
            headers={"origin": "https://evil.invalid"},
        ).status_code
        == 403
    )
    joined = create(client)
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(
            f"/v1/rooms/{joined['room']}/stream",
            subprotocols=["agf.v1"],
            headers={"origin": "https://evil.invalid"},
        ),
    ):
        pass


def test_wrong_ticket_is_rejected_without_consuming_owner_ticket(client):
    joined = create(client)
    with client.websocket_connect(
        f"/v1/rooms/{joined['room']}/stream",
        subprotocols=["agf.v1"],
        headers={"origin": "http://localhost:3000"},
    ) as ws:
        ws.send_json({"type": "authenticate", "token": "wrong"})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    assert not rooms[joined["room"]].used


def test_join_has_five_seats_and_end_releases_room(client):
    joined = create(client)
    with client.websocket_connect(
        f"/v1/rooms/{joined['room']}/stream",
        subprotocols=["agf.v1"],
        headers={"origin": "http://localhost:3000"},
    ) as ws:
        ws.send_json({"type": "authenticate", "token": joined["token"]})
        snapshot = ws.receive_json()
        assert len(snapshot["payload"]["roster"]) == 4
        assert snapshot["payload"]["profile"] == "local_fixture"
        ws.send_json(
            {
                "v": 1,
                "room": joined["room"],
                "incarnation": joined["incarnation"],
                "id": "leave",
                "seq": 1,
                "grant": None,
                "type": "control.end",
                "payload": {},
            }
        )
    assert not rooms


def test_invalid_event_returns_code_without_echoing_private_input(client):
    joined = create(client)
    with client.websocket_connect(
        f"/v1/rooms/{joined['room']}/stream",
        subprotocols=["agf.v1"],
        headers={"origin": "http://localhost:3000"},
    ) as ws:
        ws.send_json({"type": "authenticate", "token": joined["token"]})
        ws.receive_json()
        ws.send_json({"private_secret": "never echo this"})
        event = ws.receive_json()
        assert event["payload"] == {"code": "invalid_event"}
        assert "never echo" not in json.dumps(event)
