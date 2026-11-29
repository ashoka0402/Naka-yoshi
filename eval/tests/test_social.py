"""Exercise the actual reducer and routing; no inference claims."""

from services.room.controller import Clause
from services.room.routing import social_speaker


def finish_reply(d, text="Yuki, what do you think?", confidence="render_estimate"):
    grant = d.room.active.id
    d.ready(grant)
    d.room.declare(grant, Clause(text, 0, 1000))
    d.room.sent(grant, 1000)
    d.room.done(grant, d.now)
    d.receipt(1000, "output.drained", confidence=confidence)
    return grant


def advance(d):
    d.now += 1
    d.room.tick(d.now)


def test_social_is_opt_in_and_bounded(d):
    d.room.profile = "local_pipeline"
    d.start("Let's discuss music", mode="spectator", friend="mira")
    assert d.room.context()[-1].evidence == "spectator_topic"
    speakers = []
    for _ in range(4):
        assert d.room.active is not None
        speakers.append(d.room.active.speaker)
        finish_reply(d)
        advance(d)
    assert all(a != b for a, b in zip(speakers, speakers[1:], strict=False))
    assert d.room.active is None
    assert not d.room.invitations
    assert d.room.social_mode is None
    assert len([item for item in d.room.context() if item.role == "assistant"]) == 4


def test_social_never_continues_from_uncertain_playback(d):
    d.room.profile = "local_pipeline"
    d.start("Tell a story", mode="social")
    finish_reply(d, confidence="uncertain")
    advance(d)
    assert d.room.active is None
    assert not d.room.invitations
    assert d.room.social_mode is None


def test_human_takeover_cancels_spectator_handoff(d):
    d.room.profile = "local_pipeline"
    d.start("Discuss a game", mode="spectator")
    finish_reply(d)
    grant = d.candidate()
    d.confirm(grant)
    advance(d)
    assert d.room.active is None
    assert not d.room.invitations
    assert d.room.social_remaining == 0


def test_direct_input_replaces_social_conversation(d):
    d.room.profile = "local_pipeline"
    old = d.start("Discuss a movie", mode="social")
    d.start("Shin, tell me something", friend="kabir")
    assert not d.room.current(old)
    assert d.room.social_mode is None
    finish_reply(d)
    advance(d)
    assert d.room.active is None


def test_fixture_profile_rejects_spectator_mode(d):
    effects = d.send("input.commit", {"text": "Music", "mode": "spectator"})
    assert any(
        effect.data.get("payload", {}).get("code") == "social_requires_local_pipeline"
        for effect in effects
    )
    assert d.room.active is None


def test_social_routing_uses_topic_address_and_excludes_previous():
    assert social_speaker("build a project plan") == "rohan"
    assert social_speaker("anime movie story") == "anya"
    assert social_speaker("Shin, what do you think?", previous="mira") == "kabir"
    assert social_speaker("Shin, what do you think?", previous="kabir") != "kabir"
