"""Test actual reducer memory isolation, supported playback and deletion."""

from services.room.controller import Clause, LedgerEntry


def test_scoped_older_recall_and_exact_predicted_context(d):
    d.room.profile = "local_pipeline"
    d.start("Kaito, remember the blue notebook.", friend="mira")
    for index in range(9):
        d.start(f"Shin, shared turn {index}", friend="kabir")
    assert any("blue notebook" in item.text for item in d.room.context_for("mira"))
    assert not any("blue notebook" in item.text for item in d.room.context_for("kabir"))
    pending = LedgerEntry(
        "human", "you", "Kaito, hello", d.room.revision + 1, evidence="recognized"
    )
    expected = d.room.context_for("mira", pending)
    d.room.commit_recognized(pending.text, d.room.revision, d.now)
    assert d.room.context_for("mira") == expected


def test_memory_only_stores_supported_clauses_and_clear_revokes(d):
    d.room.profile = "local_pipeline"
    grant = d.start(friend="mira")
    d.ready(grant)
    d.room.declare(grant, Clause("Heard sentence.", 0, 1000))
    d.room.declare(grant, Clause("Unheard sentence.", 1000, 2000))
    d.room.sent(grant, 2000)
    d.receipt(1000)
    d.send("control.stop", grant=grant)
    assert any(item.text == "Heard sentence." for item in d.room.personal["mira"])
    assert not any("Unheard" in item.text for item in d.room.personal["mira"])
    current = d.start(friend="kabir")
    d.send("control.clear_memory")
    assert not d.room.current(current)
    assert not d.room.context()
    assert all(not items for items in d.room.personal.values())
    assert d.room.last_speaker is None


def test_memory_is_bounded_and_leave_clears_it(d):
    d.room.profile = "local_pipeline"
    for index in range(20):
        d.start(f"Turn {index}", friend="mira")
    assert len(d.room.personal["mira"]) == 16
    d.send("control.end")
    assert not d.room.context()
    assert all(not items for items in d.room.personal.values())
