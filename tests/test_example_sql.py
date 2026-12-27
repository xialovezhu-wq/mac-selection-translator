"""Execute the exact statement prepared by the Lua card, against an in-memory FTS5 table."""
import shutil
import sqlite3
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LUA = next((name for name in ("lua5.5", "lua5.4", "lua5.3", "lua") if shutil.which(name)), None)


class ExampleSearchTests(unittest.TestCase):
    @unittest.skipUnless(LUA, "Standalone Lua needed for the SQLite integration test")
    def test_winners(self):
        sql = subprocess.check_output([LUA, "-E", "tests/test_word_card_examples.lua", "--query"],
                                      cwd=ROOT, text=True, timeout=5)
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE VIRTUAL TABLE examples USING fts5(en, zh UNINDEXED, blocks UNINDEXED,"
                   " credit UNINDEXED, tokenize='porter unicode61')")
        rows = [
            (1, "sea a seal", "海豹"),  # A separated phrase cannot win.
            (-10, "Sea seals are here.", "动物"),
            (-9, "Sea seals are here.", "动物"),
            (2, "Sea seals are here.", "动物"),
            (2**53 + 1, "Sea seal Áé.", "海豹"),
            (2**53 + 2, "Sea seal Bob.", "海豹"),
            (2**53 + 3, "Sea seal Áé.", "海豹"),
        ]
        db.executemany("INSERT INTO examples(rowid,en,zh,blocks,credit) VALUES(?,?,?,?,?)",
                       [(i, en, zh, str(i), f"credit-{i}") for i, en, zh in rows])
        args = ['"sea seal"', "缺失", "海豹", "动物", "无匹配"] + [None] * 4
        actual = list(db.execute(sql, args))
        self.assertCountEqual(actual, [(2, str(2**53 + 1), f"credit-{2**53 + 1}"),
                                       (3, "-10", "credit--10")])
