"""Exercise production endpoint decisions using deterministic PCM frames."""

import struct

from services.room.endpoint import AdaptiveEndpoint


def frame(amplitude=0):
    return struct.pack("<h", amplitude) * 480


def test_early_then_final_without_resumed_speech():
    endpoint = AdaptiveEndpoint()
    assert endpoint.push(frame(3000)).action == "none"
    decisions = [endpoint.push(frame()).action for _ in range(25)]
    assert decisions[11] == "early"
    assert decisions[24] == "final"
    assert decisions.count("early") == 1


def test_hesitation_extends_final_and_never_starts_second_speculation():
    endpoint = AdaptiveEndpoint()
    for _ in range(12):
        decision = endpoint.push(frame())
    assert decision.action == "early"
    assert endpoint.push(frame(2500)).action == "resume"
    decisions = [endpoint.push(frame()).action for _ in range(37)]
    assert "early" not in decisions
    assert "final" not in decisions[:36]
    assert decisions[-1] == "final"


def test_noise_calibration_ignores_loud_speech():
    endpoint = AdaptiveEndpoint()
    for _ in range(200):
        endpoint.observe_idle(frame(300))
    assert endpoint.threshold > 350
    threshold = endpoint.threshold
    for _ in range(50):
        endpoint.observe_idle(frame(4000))
    assert endpoint.threshold == threshold
    endpoint.reset()
    assert endpoint.threshold == threshold
