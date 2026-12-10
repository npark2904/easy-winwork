"""등록 결과를 저장하는 로컬 SQLite DB. 저장값은 화면 값이 아니라 **내부 값(모델)**이다."""
from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3


class ReceiptDB:
    def __init__(self, path: str):
        self.path = path
        d = os.path.dirname(os.path.abspath(path))
        os.makedirs(d, exist_ok=True)
        with self._conn() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS receipts(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                receipt_no TEXT UNIQUE, screen TEXT, created_at TEXT, data TEXT)""")

    def _conn(self):
        return sqlite3.connect(self.path, timeout=5)

    def next_no(self, prefix="H", year=None) -> tuple[str, str]:
        year = year or dt.date.today().strftime("%y")
        with self._conn() as c:
            n = c.execute("SELECT COUNT(*) FROM receipts WHERE receipt_no LIKE ?", ("%s-%s-%%" % (prefix, year),)).fetchone()[0]
        serial = "%05d" % (n + 1)
        return "%s-%s-%s" % (prefix, year, serial), serial

    def insert(self, receipt_no: str, screen: str, data: dict) -> int:
        with self._conn() as c:
            cur = c.execute("INSERT INTO receipts(receipt_no, screen, created_at, data) VALUES(?,?,?,?)",
                            (receipt_no, screen, dt.datetime.now().isoformat(timespec="seconds"),
                             json.dumps(data, ensure_ascii=False)))
            return cur.lastrowid

    def find(self, serial_or_no: str):
        with self._conn() as c:
            row = c.execute("SELECT receipt_no, screen, created_at, data FROM receipts WHERE receipt_no=? OR receipt_no LIKE ?",
                            (serial_or_no, "%-" + serial_or_no)).fetchone()
        if not row:
            return None
        return {"receipt_no": row[0], "screen": row[1], "created_at": row[2], "data": json.loads(row[3])}

    def all(self):
        with self._conn() as c:
            rows = c.execute("SELECT receipt_no, screen, created_at, data FROM receipts ORDER BY id").fetchall()
        return [{"receipt_no": r[0], "screen": r[1], "created_at": r[2], "data": json.loads(r[3])} for r in rows]
