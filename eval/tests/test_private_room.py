"""Verify server-enforced participant selection and room-local memory."""

from fastapi.testclient import TestClient

from services.api.app import app
from services.room.controller import RoomController


def test_private_room_routes_only_selected_friend(d):
    d.room = RoomController("room", "incarnation", participants=("anya",))
    d.room.profile = "local_pipeline"
    d.start("Kaito, can we talk?")
    assert d.room.active.speaker == "anya"
    assert list(d.room.personal) == ["anya"]
    assert [p["id"] for p in d.room.snapshot()["roster"]] == ["anya"]
    effects = d.send("input.commit", {"text": "hello", "friend": "mira"})
    assert any(e.data.get("payload", {}).get("code") == "friend_not_in_room" for e in effects)
    assert d.room.active.speaker == "anya"


def test_round_never_invites_absent_friends(d):
    d.room = RoomController("room", "incarnation", participants=("mira", "rohan"))
    d.start("All four takes, Yuki first", mode="round")
    assert d.room.active.speaker == "mira"
    assert list(d.room.invitations) == ["rohan"]


def test_create_room_roster_validation_and_idempotency():
    with TestClient(app) as client:
        body = {"request_id": "private-test-request", "participants": ["kabir"]}
        response = client.post("/v1/rooms", json=body)
        assert response.status_code == 201
        joined = response.json()
        assert joined["participants"] == ["kabir"]
        assert client.post("/v1/rooms", json=body).json() == joined
        assert client.post(
            "/v1/rooms", json={**body, "participants": ["mira"]}
        ).status_code == 409
        for invalid in ([], ["mira", "mira"], ["unknown"]):
            assert client.post(
                "/v1/rooms", json={**body, "participants": invalid}
            ).status_code == 422
        with client.websocket_connect(
            f"/v1/rooms/{joined['room']}/stream",
            subprotocols=["agf.v1"], headers={"origin": "http://localhost:3000"},
        ) as socket:
            socket.send_json({"type": "authenticate", "token": joined["token"]})
            snapshot = socket.receive_json()
            assert [p["id"] for p in snapshot["payload"]["roster"]] == ["kabir"]
