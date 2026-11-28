import pytest

from services.room.controller import RoomController
from services.room.protocol import CLIENT_EVENT


class Driver:
    def __init__(self):
        self.room = RoomController("room", "incarnation")
        self.now = 0.0
        self.seq = 0

    def event(self, kind, payload=None, grant=None, **overrides):
        self.seq += 1
        return CLIENT_EVENT.validate_python(
            {
                "v": 1,
                "room": "room",
                "incarnation": "incarnation",
                "id": f"e{self.seq}",
                "seq": self.seq,
                "type": kind,
                "grant": grant,
                "payload": payload or {},
                **overrides,
            }
        )

    def send(self, kind, payload=None, grant=None, **overrides):
        return self.room.handle(self.event(kind, payload, grant, **overrides), self.now)

    def start(self, text="Mira, can we talk?", friend=None, mode="direct"):
        self.send("input.commit", {"text": text, "friend": friend, "mode": mode})
        return self.room.active.id

    def ready(self, grant=None, binding=None):
        grant = grant or self.room.active.id
        binding = binding or f"track:{grant}"
        self.room.bind(grant, binding)
        self.send("output.ready", {"binding": binding}, grant)
        return binding

    def receipt(self, samples, kind="output.progress", confidence="render_estimate"):
        return self.send(
            kind,
            {
                "binding": self.room.active.binding,
                "played_samples": samples,
                "confidence": confidence,
            },
            self.room.active.id,
        )

    def candidate(self, samples=0, name="candidate"):
        grant = self.room.active.id if self.room.active else None
        self.send(
            "interrupt.candidate",
            {"candidate": name, "input_sample": 6000, "played_samples": samples},
            grant,
        )
        return grant

    def confirm(self, grant, name="candidate"):
        return self.send(
            "interrupt.confirm", {"candidate": name, "reason": "explicit_takeover"}, grant
        )


@pytest.fixture
def d():
    return Driver()
