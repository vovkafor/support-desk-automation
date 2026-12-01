from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from desk.engine import Engine
from desk.store import Conflict, Store


class TestStore(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "queue.sqlite"
        self.store = Store(self.db)

    def test_persists_result_and_rejects_stale_run(self) -> None:
        ticket = self.store.get("SD-1048")
        result = Engine().run(ticket.history, ticket.subject)
        updated = self.store.update(ticket, result.payload(), ticket.history)
        self.assertEqual(updated.revision, 1)
        self.assertEqual(Store(self.db).get(ticket.id), updated)
        with self.assertRaises(Conflict):
            self.store.update(ticket, None, ticket.history)

    def test_reset_invalidates_open_tickets_without_reusing_id(self) -> None:
        seed = self.store.get("SD-1048")
        old = self.store.create("Demo User", "Reports", "Can I export this report?")
        self.store.reset()
        self.assertEqual(len(self.store.list_tickets()), 6)
        with self.assertRaises(Conflict):
            self.store.update(seed, None, seed.history)
        with self.assertRaises(KeyError):
            self.store.get(old.id)
        fresh = self.store.create("Demo User", "Reports", "Can I export this report?")
        self.assertNotEqual(old.id, fresh.id)
