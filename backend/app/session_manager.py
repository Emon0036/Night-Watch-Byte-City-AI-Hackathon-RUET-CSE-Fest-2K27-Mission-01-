import asyncio
import sqlite3
from dataclasses import dataclass, field

from .processor import Night
from .persistence import Journal
from .validation import EventError


@dataclass
class Delivery:
    event: dict
    future: asyncio.Future
    arrived: float


@dataclass
class Session:
    night: Night
    journal: Journal | None = None
    unavailable: bool = False
    cursor: int = 1
    deliveries: dict = field(default_factory=dict)
    pending: dict = field(default_factory=dict)
    worker: asyncio.Task | None = None
    changed: asyncio.Event = field(default_factory=asyncio.Event)

    async def accept(self, event):
        seq = event["seq"]
        existing = self.deliveries.get(seq)
        if existing:
            if existing.event != event:
                raise EventError("PAYLOAD_MISMATCH", 409)
            return await asyncio.shield(existing.future)
        if seq < self.cursor:
            raise EventError("STALE_SEQ", 409)
        self.night.check_accounts(event)
        loop = asyncio.get_running_loop()
        delivery = Delivery(event, loop.create_future(), loop.time())
        self.deliveries[seq] = self.pending[seq] = delivery
        self.changed.set()
        if self.worker is None or self.worker.done():
            self.worker = loop.create_task(self.drain())
        return await asyncio.shield(delivery.future)

    async def drain(self):
        loop = asyncio.get_running_loop()
        while self.pending:
            if self.cursor not in self.pending:
                deadline = min(d.arrived for d in self.pending.values()) + self.night.gap_seconds
                if loop.time() < deadline:
                    self.changed.clear()
                    try:
                        async with asyncio.timeout_at(deadline):
                            await self.changed.wait()
                    except TimeoutError:
                        pass
                    continue
                self.cursor = min(self.pending)
            delivery = self.pending.pop(self.cursor)
            result = await self.night.process(delivery.event, delivery.arrived + 7.5)
            if self.journal:
                try:
                    self.journal.append(delivery.event, *result, self.night)
                except sqlite3.Error:
                    self.unavailable = True
                    for entry in [delivery, *self.pending.values()]:
                        entry.future.set_exception(EventError("STORAGE_UNAVAILABLE", 503))
                    self.pending.clear()
                    return
            delivery.future.set_result(result)
            self.cursor += 1


class Sessions:
    """Access only on the single application event loop."""
    def __init__(self, database=None):
        self.sessions = {}
        self.journal = Journal(database) if database else None

    def recover(self, name):
        session = None
        for event,status,body,compiled in self.journal.read(name):
            if session is None:
                session = Session(Night(event["config"]), self.journal)
            session.night.restore(event,body,compiled)
            future = asyncio.get_running_loop().create_future()
            future.set_result((status,body))
            session.deliveries[event["seq"]] = Delivery(event,future,0)
            session.cursor = event["seq"] + 1
        if session:
            self.sessions[name] = session

    async def submit(self, event):
        name = event["session_id"]
        if name in self.sessions and self.sessions[name].unavailable:
            del self.sessions[name]
        if self.journal and name not in self.sessions:
            self.recover(name)
        if name not in self.sessions:
            if event["type"] != "SESSION_START":
                raise EventError("UNKNOWN_SESSION")
            self.sessions[name] = Session(Night(event["config"]), self.journal)
        return await self.sessions[name].accept(event)
