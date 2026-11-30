import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from memory_store import MemoryStore


class HistoryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "historico.db"
        self.store = MemoryStore(db_path=str(self.path))
        self.addCleanup(self.store.close)
        self.chat = self.store.create_conversation("Bancada")
        for i in range(40):
            self.store.save_message(self.chat, "JARVIS", f"Microfone {i}")

    def test_search_and_delete_with_other_conversations(self):
        other = self.store.create_conversation("Outra")
        self.store.save_message(other, "Ricardo", "Microfone reserva")
        for fts in (self.store.fts_available, False):
            with self.subTest(fts=fts), patch.object(self.store, "fts_available", fts):
                statements = []
                self.store.conn.set_trace_callback(statements.append)
                try:
                    rows = self.store.search_messages("microfone", 30)
                finally:
                    self.store.conn.set_trace_callback(None)
                self.assertEqual(len(rows), 30)
                self.assertEqual(sum(s.lstrip().startswith("SELECT") for s in statements), 1)
                self.assertEqual(set(rows[0]), {"id", "message", "sender", "created_at",
                                               "conversation_title", "conversation_id"})
        self.store.delete_conversation(self.chat)
        self.assertEqual([r["message"] for r in self.store.search_messages("microfone")],
                         ["Microfone reserva"])
        self.assertEqual(self.store.get_setting("active_conversation_id"), str(other))

    def test_operational_failure_preserves_database(self):
        with patch.object(MemoryStore, "_configure", side_effect=sqlite3.OperationalError("database is locked")):
            with self.assertRaises(sqlite3.OperationalError):
                MemoryStore(db_path=str(self.path))
        self.assertFalse((self.path.parent / "recovery").exists())
        reopened = MemoryStore(db_path=str(self.path))
        self.addCleanup(reopened.close)
        self.assertEqual(len(reopened.load_messages(self.chat)), 40)

    def test_invalid_file_is_preserved_and_replaced(self):
        invalid = self.path.with_name("invalid.db")
        invalid.write_bytes(b"not a sqlite database" * 10)
        repaired = MemoryStore(db_path=str(invalid))
        self.addCleanup(repaired.close)
        self.assertTrue(repaired.recovery_notice)
        self.assertEqual(repaired.conn.execute("PRAGMA quick_check").fetchone()[0], "ok")
        self.assertEqual(next((self.path.parent / "recovery").glob("*.db")).read_bytes(),
                         b"not a sqlite database" * 10)
