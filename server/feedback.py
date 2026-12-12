"""Persist user decisions before asking the host to continue."""
import json
import sqlite3
from pathlib import Path
from uuid import uuid4

DDL = """
CREATE TABLE IF NOT EXISTS feedback (
    id TEXT PRIMARY KEY, result_id TEXT NOT NULL, payload TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS feedback_result ON feedback(result_id, created_at);
"""


def save_feedback(db: sqlite3.Connection, result_id: str, payload: dict) -> dict:
    identifier = uuid4().hex
    with db:
        db.execute(
            "INSERT INTO feedback (id,result_id,payload) VALUES (?,?,?)",
            (identifier, result_id, json.dumps(payload, allow_nan=False)),
        )
    return {"feedback_id": identifier, "result_id": result_id, **payload}


def load_feedback(
    db: sqlite3.Connection, result_id: str | None, feedback_id: str | None, limit: int
) -> list[dict]:
    rows = db.execute(
        """SELECT id, result_id, payload, created_at FROM feedback
        WHERE (? IS NULL OR result_id=?) AND (? IS NULL OR id=?)
        ORDER BY created_at DESC, rowid DESC LIMIT ?""",
        (result_id, result_id, feedback_id, feedback_id, limit),
    )
    return [
        {"feedback_id": i, "result_id": r, **json.loads(p), "created_at": t}
        for i, r, p, t in rows
    ]


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=30)
    db.execute("PRAGMA foreign_keys=ON")
    return db
