import itertools

from services.room.controller import Clause


def test_all_5040_late_completion_orders_preserve_new_floor_and_context(d):
    """Force accepted, freshly sequenced callbacks carrying an obsolete grant.

    They represent independent media, cancel, completion, and receipt paths.
    Deduplication alone cannot pass this: each callback has a new event identity.
    """
    late_callbacks = ("bind", "ready", "done", "progress", "drain", "clear", "stop")
    for ordering in itertools.permutations(late_callbacks):
        trial = type(d)()
        old = trial.start()
        binding = trial.ready(old)
        trial.room.declare(old, Clause("I hear you.", 0, 1000))
        trial.room.declare(old, Clause("Try calling Neha tomorrow.", 1000, 2000))
        trial.room.sent(old, 2000)
        trial.receipt(1000)
        trial.candidate(1000)
        trial.confirm(old)
        new = trial.start("Wait, Kabir, it was the introduction.")
        trial.ready(new)
        for callback in ordering:
            if callback == "bind":
                trial.room.bind(old, "late-track")
            elif callback == "done":
                trial.room.done(old, 1)
            elif callback == "ready":
                trial.send("output.ready", {"binding": binding}, old)
            elif callback in ("progress", "drain"):
                trial.send(
                    "output.progress" if callback == "progress" else "output.drained",
                    {
                        "binding": binding,
                        "played_samples": 2000,
                        "confidence": "render_estimate",
                    },
                    old,
                )
            elif callback == "clear":
                trial.send("interrupt.clear", {"candidate": "candidate"}, old)
            elif callback == "stop":
                trial.send("control.stop", grant=old)
            assert trial.room.current(new), ordering
            assert all("Neha" not in e.text for e in trial.room.context()), ordering
            assert sum(e.grant == old for e in trial.room.context()) == 1, ordering
