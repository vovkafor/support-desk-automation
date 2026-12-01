"""A small SQLite queue with revision checks on every write."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Sequence

from .engine import DATA, Message


class Conflict(Exception):
    pass


@dataclass(frozen=True)
class Ticket:
    id: str
    customer: str
    initials: str
    subject: str
    time: str
    history: tuple[Message, ...]
    result: dict[str, object] | None
    revision: int

    def payload(self) -> dict[str, object]:
        return asdict(self)


class Store:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS tickets (
                id TEXT PRIMARY KEY, customer TEXT NOT NULL, initials TEXT NOT NULL,
                subject TEXT NOT NULL, time TEXT NOT NULL, messages TEXT NOT NULL,
                result TEXT, revision INTEGER NOT NULL DEFAULT 0
            )""")
            conn.execute("CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value INTEGER NOT NULL)")
            if conn.execute("INSERT OR IGNORE INTO settings VALUES ('seeded', 1)").rowcount:
                self.seed(conn)
            conn.execute("""
                INSERT OR IGNORE INTO settings
                SELECT 'next_id', COALESCE(MAX(CAST(SUBSTR(id, 4) AS INTEGER)), 1048) + 1 FROM tickets
            """)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def seed(conn: sqlite3.Connection) -> None:
        for item in json.loads((DATA / "demo.json").read_text(encoding="utf-8")):
            conn.execute("""INSERT INTO tickets
                (id, customer, initials, subject, time, messages)
                VALUES (?, ?, ?, ?, ?, ?)""",
                (item["id"], item["customer"], item["initials"], item["subject"], item["time"],
                 Store.encode_messages([Message("customer", item["message"])])))

    @staticmethod
    def encode_messages(history: Sequence[Message]) -> str:
        return json.dumps([asdict(message) for message in history])

    @staticmethod
    def read(row: sqlite3.Row) -> Ticket:
        return Ticket(
            row["id"], row["customer"], row["initials"], row["subject"], row["time"],
            tuple(Message(**item) for item in json.loads(row["messages"])),
            json.loads(row["result"]) if row["result"] else None, row["revision"],
        )

    def list_tickets(self) -> list[Ticket]:
        with self.connection() as conn:
            return self._ordered_list(conn)

    def _ordered_list(self, conn: sqlite3.Connection) -> list[Ticket]:
        return [self.read(row) for row in conn.execute("SELECT * FROM tickets ORDER BY CAST(SUBSTR(id, 4) AS INTEGER) DESC")]

    def get(self, ticket_id: str) -> Ticket:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
            if row is None:
                raise KeyError(ticket_id)
            return self.read(row)

    def create(self, customer: str, subject: str, message: str) -> Ticket:
        initials = "".join(word[0] for word in customer.split()[:2]).upper()
        stamp = datetime.now(timezone.utc).strftime("%H:%M")
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            next_id = conn.execute("SELECT value FROM settings WHERE name = 'next_id'").fetchone()[0]
            conn.execute("UPDATE settings SET value = value + 1 WHERE name = 'next_id'")
            ticket_id = f"SD-{next_id}"
            conn.execute("""INSERT INTO tickets (id, customer, initials, subject, time, messages)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                       (ticket_id, customer, initials, subject, stamp, self.encode_messages([Message("customer", message)])))
        return self.get(ticket_id)

    def update(self, ticket: Ticket, result: dict[str, object] | None, messages: Sequence[Message]) -> Ticket:
        with self.connection() as conn:
            count = conn.execute("""UPDATE tickets SET result = ?, messages = ?, revision = revision + 1
                             WHERE id = ? AND revision = ?""",
                             (json.dumps(result) if result is not None else None, self.encode_messages(messages),
                              ticket.id, ticket.revision)).rowcount
            if not count:
                raise Conflict("The ticket changed. Refresh it and try again.")
            row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket.id,)).fetchone()
            return self.read(row)

    def reset(self) -> list[Ticket]:
        with self.connection() as conn:
            # Increment revisions of demo tickets so stale snapshots cannot overwrite a reset.
            conn.execute("BEGIN IMMEDIATE")
            revisions = dict(conn.execute("SELECT id, revision FROM tickets"))
            conn.execute("DELETE FROM tickets")
            self.seed(conn)
            conn.executemany("UPDATE tickets SET revision = ? WHERE id = ?",
                             [(value + 1, key) for key, value in revisions.items()])
            return self._ordered_list(conn)
