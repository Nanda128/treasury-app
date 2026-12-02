"""SQLite store: one row per receipt. Files themselves live in Nextcloud."""

import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    purchase_date TEXT NOT NULL,
    paid_by TEXT NOT NULL,
    description TEXT NOT NULL,
    amount TEXT NOT NULL,
    submitter_id TEXT NOT NULL,
    submitter_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    receipt_path TEXT NOT NULL,
    proof_path TEXT,
    discord_message_id TEXT,
    decided_by TEXT,
    decided_at TEXT,
    decision_note TEXT,
    token TEXT
);
"""


def _connect() -> sqlite3.Connection:
    os.makedirs(config.DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(os.path.join(config.DATA_DIR, "treasury.db"))
    conn.row_factory = sqlite3.Row
    return conn


def init() -> None:
    with closing(_connect()) as conn, conn:
        conn.executescript(SCHEMA)
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(receipts)")}
        if "token" not in columns:
            conn.execute("ALTER TABLE receipts ADD COLUMN token TEXT")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS receipts_token ON receipts(token)")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def insert(**fields) -> int:
    fields.setdefault("created_at", now())
    cols = ", ".join(fields)
    marks = ", ".join("?" for _ in fields)
    with closing(_connect()) as conn, conn:
        cur = conn.execute(f"INSERT INTO receipts ({cols}) VALUES ({marks})", list(fields.values()))
        return cur.lastrowid


def get(receipt_id: int) -> sqlite3.Row | None:
    with closing(_connect()) as conn:
        return conn.execute("SELECT * FROM receipts WHERE id = ?", (receipt_id,)).fetchone()


def by_token(token: str) -> sqlite3.Row | None:
    with closing(_connect()) as conn:
        return conn.execute("SELECT * FROM receipts WHERE token = ?", (token,)).fetchone()


def update(receipt_id: int, **fields) -> None:
    sets = ", ".join(f"{k} = ?" for k in fields)
    with closing(_connect()) as conn, conn:
        conn.execute(f"UPDATE receipts SET {sets} WHERE id = ?", [*fields.values(), receipt_id])


def claim_decision(receipt_id: int, status: str, decided_by: str, note: str | None) -> bool:
    """Atomically move a pending receipt to a decided status. False if already decided."""
    with closing(_connect()) as conn, conn:
        cur = conn.execute(
            "UPDATE receipts SET status = ?, decided_by = ?, decided_at = ?, decision_note = ? "
            "WHERE id = ? AND status = 'pending'",
            (status, decided_by, now(), note, receipt_id),
        )
        return cur.rowcount == 1


def by_submitter(submitter_id: str) -> list[sqlite3.Row]:
    with closing(_connect()) as conn:
        return conn.execute(
            "SELECT * FROM receipts WHERE submitter_id = ? ORDER BY id DESC LIMIT 100",
            (submitter_id,),
        ).fetchall()


def unposted() -> list[sqlite3.Row]:
    with closing(_connect()) as conn:
        return conn.execute(
            "SELECT * FROM receipts WHERE discord_message_id IS NULL AND status = 'pending'"
        ).fetchall()
