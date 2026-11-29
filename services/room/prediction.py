"""One private, bounded speculative speech stream; never publishes room events."""

import asyncio
from contextlib import aclosing
from dataclasses import dataclass

from .adapters.contracts import SpeechClause
from .controller import LedgerEntry
from .protocol import FriendId


@dataclass
class Prediction:
    revision: int
    context: tuple[LedgerEntry, ...]
    speaker: FriendId
    queue: asyncio.Queue
    task: asyncio.Task

    @classmethod
    def start(cls, pipeline, revision, context, speaker):
        queue = asyncio.Queue(maxsize=1)

        async def fill():
            try:
                async with aclosing(pipeline.stream_reply(context, speaker)) as stream:
                    async for clause in stream:
                        await queue.put(clause)
            except asyncio.CancelledError:
                raise
            except Exception:
                await queue.put(False)
            else:
                await queue.put(None)

        return cls(revision, context, speaker, queue, asyncio.create_task(fill()))

    def matches(self, revision, context, speaker):
        return (self.revision, self.context, self.speaker) == (revision, context, speaker)

    def cancel(self):
        self.task.cancel()

    async def clauses(self):
        while True:
            item = await self.queue.get()
            if item is None:
                return
            if item is False or not isinstance(item, SpeechClause):
                raise RuntimeError("prediction_failed")
            yield item
