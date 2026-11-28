import itertools

import pytest

from services.room.controller import Clause
from services.room.routing import IDS, select_speakers


def declare_two(d, grant):
    d.ready(grant)
    d.room.declare(grant, Clause("I hear you.", 0, 24_000))
    d.room.declare(grant, Clause("Try calling Neha tomorrow.", 24_000, 48_000))
    d.room.sent(grant, 48_000)


def drain(d):
    grant = d.room.active.id
    d.ready(grant)
    d.room.declare(grant, Clause("A complete thought.", 0, 1000))
    d.room.sent(grant, 1000)
    d.room.done(grant, d.now)
    d.receipt(1000, "output.drained")


def test_stop_before_bind_never_resurrects(d):
    old = d.start()
    d.send("control.stop", grant=old)
    assert d.room.bind(old, "late-track") == []
    assert d.room.done(old, 1) == []
    assert d.room.active is None
    assert not d.room.invitations


def test_interrupted_fact_is_not_shared_with_next_friend(d):
    old = d.start()
    declare_two(d, old)
    d.receipt(24_000)
    d.room.done(old, 0)  # Inference completed; buffered sound is still playing.
    d.candidate(24_000)
    d.confirm(old)
    d.start("Wait, Shin, it was the introduction.")
    assert d.room.active.speaker == "kabir"
    context = d.room.context()
    assert any(entry.text == "I hear you." for entry in context)
    assert all("Neha" not in entry.text for entry in context)
    assert sum(entry.grant == old for entry in context) == 1
    assert d.room.done(old, 2) == []


def test_no_character_percentage_history_guess(d):
    grant = d.start()
    declare_two(d, grant)
    d.receipt(23_999)
    d.send("control.stop", grant=grant)
    assert not any(e.role == "assistant" for e in d.room.context())


def test_receipt_ahead_of_sent_media_is_rejected(d):
    grant = d.start()
    declare_two(d, grant)
    effects = d.receipt(48_001)
    assert any(e.data.get("payload", {}).get("code") == "receipt_ahead_of_media" for e in effects)
    d.send("control.stop", grant=grant)
    assert not any(e.role == "assistant" for e in d.room.context())


def test_uncertain_receipts_do_not_enter_context(d):
    grant = d.start()
    declare_two(d, grant)
    d.receipt(48_000, confidence="uncertain")
    d.send("control.stop", grant=grant)
    assert not any(e.role == "assistant" for e in d.room.context())


def test_uncertain_webrtc_drain_preserves_speaker_continuity_without_text(d):
    grant = d.start(friend="kabir")
    declare_two(d, grant)
    d.send("output.started", {"binding": d.room.active.binding}, grant)
    d.room.done(grant, d.now)
    d.receipt(0, "output.drained", confidence="uncertain")
    assert not any(e.role == "assistant" for e in d.room.context())
    d.start("What happened next?")
    assert d.room.active.speaker == "kabir"


def test_false_alarm_can_restore_same_grant_but_cannot_commit_obscured_words(d):
    grant = d.start()
    declare_two(d, grant)
    d.receipt(24_000)
    d.candidate(24_000)
    d.send("interrupt.clear", {"candidate": "candidate"}, grant)
    assert d.room.current(grant)
    d.receipt(48_000)
    d.room.done(grant, d.now)
    d.receipt(48_000, "output.drained")
    assert d.room.context()[-1].text == "I hear you."


def test_late_stop_and_clear_cannot_kill_or_reopen_next_grant(d):
    old = d.start()
    d.candidate()
    d.confirm(old)
    new = d.start("Yuki, what happened?")
    d.send("interrupt.clear", {"candidate": "candidate"}, old)
    d.send("control.stop", grant=old)
    assert d.room.current(new)
    assert not d.room.current(old)


def test_duplicate_event_does_not_create_another_generation(d):
    event = d.event("input.commit", {"text": "Hi", "friend": None, "mode": "direct"})
    d.room.handle(event, 0)
    assert d.room.handle(event, 1) == []
    assert d.room.generation == 1
    assert len(d.room.context()) == 1


def test_wrong_incarnation_is_fenced(d):
    d.send(
        "input.commit", {"text": "Hi", "friend": None, "mode": "direct"}, incarnation="old-worker"
    )
    assert d.room.active is None


def test_out_of_order_sequence_is_ignored(d):
    d.start()
    grant = d.room.active.id
    d.send("control.stop", grant=grant, seq=1)
    assert d.room.current(grant)


def test_ready_requires_exact_binding(d):
    grant = d.start()
    d.room.bind(grant, "track-a")
    d.send("output.ready", {"binding": "track-b"}, grant)
    assert not d.room.active.ready
    d.send("output.ready", {"binding": "track-a"}, grant)
    assert d.room.active.ready
    assert not any(e.kind == "ready" for e in d.send("output.ready", {"binding": "track-a"}, grant))


def test_generation_done_does_not_release_floor(d):
    grant = d.start()
    declare_two(d, grant)
    d.room.done(grant, d.now)
    assert d.room.current(grant)
    d.candidate()
    d.confirm(grant)
    assert d.room.active is None


def test_drain_arriving_before_production_callback_is_reconciled(d):
    grant = d.start()
    declare_two(d, grant)
    d.receipt(48_000, "output.drained")
    assert d.room.current(grant)
    d.room.done(grant, d.now)
    assert d.room.active is None
    assert d.room.context()[-1].text.endswith("Neha tomorrow.")


def test_all_four_round_is_serial_and_ordered(d):
    d.start("I want all four takes. Yuki first.", mode="round")
    spoken = []
    for i in range(4):
        spoken.append(d.room.active.speaker)
        drain(d)
        assert d.room.active is None
        d.now += 0.74
        d.room.tick(d.now)
        assert d.room.active is None
        d.now += 0.02
        d.room.tick(d.now)
        assert bool(d.room.active) == (i < 3)
    assert spoken == ["anya", "mira", "kabir", "rohan"]
    assert not d.room.invitations


def test_stop_during_invited_round_clears_every_pending_reply(d):
    old = d.start("all four takes", mode="round")
    d.send("control.stop", grant=old)
    d.room.tick(100)
    assert d.room.active is None and not d.room.invitations


def test_candidate_in_listen_window_pauses_then_noise_can_resume_round(d):
    d.start("all four takes", mode="round")
    drain(d)
    d.now = 0.6
    d.candidate()
    d.room.tick(0.8)
    assert d.room.active is None
    d.now = 0.85
    d.send("interrupt.clear", {"candidate": "candidate"})
    d.room.tick(1.59)
    assert d.room.active is None
    d.room.tick(1.61)
    assert d.room.active is not None


def test_confirm_in_listen_window_cancels_round(d):
    d.start("all four takes", mode="round")
    drain(d)
    d.candidate()
    d.confirm(None)
    d.room.tick(100)
    assert d.room.active is None and not d.room.invitations


def test_candidate_without_verdict_expires_closed(d):
    grant = d.start()
    d.candidate()
    d.room.tick(0.399)
    assert d.room.current(grant)
    d.room.tick(0.401)
    assert d.room.active is None and d.room.candidate is None


@pytest.mark.parametrize(("source", "destination"), list(itertools.permutations(IDS, 2)))
def test_all_twelve_directed_handoffs(d, source, destination):
    old = d.start(friend=source)
    d.candidate()
    d.confirm(old)
    new = d.start(f"Wait, {destination}, what do you think?")
    assert new != old
    assert d.room.active.speaker == destination


@pytest.mark.parametrize("friend", IDS)
def test_same_friend_continuation(d, friend):
    d.start(friend=friend)
    drain(d)
    d.start("What happened next?")
    assert d.room.active.speaker == friend


@pytest.mark.parametrize(
    "text", ["Kaito said yesterday that it was fine.", 'He said "Kaito, can you help?" yesterday.']
)
def test_quoted_and_reported_names_are_not_summons(text):
    assert select_speakers(text, last_speaker="kabir") == (["kabir"], "continuity")


def test_explicit_tap_overrides_spoken_name():
    assert select_speakers("Kaito, can you help?", tapped="rohan") == (["rohan"], "tap")


def test_everyone_is_one_reply_unless_round_requested():
    assert len(select_speakers("Hey everyone, how are you?")[0]) == 1
    assert select_speakers("Kaito and Yuki, what do you think?")[0] == ["mira", "anya"]


def test_display_names_route_to_the_matching_friend():
    assert select_speakers("Yuki first", mode="round")[0][0] == "anya"
    assert select_speakers("Shin and Sakura, what do you think?")[0] == ["kabir", "rohan"]


def test_end_is_final_and_clears_private_ledger(d):
    old = d.start()
    d.send("control.end")
    assert d.room.ended
    assert not d.room.context()
    assert d.room.bind(old, "late") == []
    assert d.send("input.commit", {"text": "Hi", "friend": None, "mode": "direct"}) == []


def test_bounded_ledger_and_dedupe(d):
    for _ in range(550):
        d.start("Hi")
    assert len(d.room.ledger) == 40
    assert len(d.room._seen) == 512
    assert d.room.generation == 550
