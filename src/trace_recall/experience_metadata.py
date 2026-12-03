"""Persistence for source-event identity and native thread subject metadata.

Phase S3A is opt-in. Importing this module does not mutate a database. Call
``ensure_experience_metadata_schema(store)`` explicitly before using CRUD.
The production save/recall path is intentionally unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass
import uuid
from typing import Iterable

from .experience_units import SubjectBinding, SubjectOwner


@dataclass(frozen=True)
class SourceEvent:
    source_event_id: str
    source_text: str
    created_by: str
    turn_no: int | None
    created_at: str


@dataclass(frozen=True)
class StoredSubjectBinding:
    thread_id: str
    owner: SubjectOwner
    confidence: float
    evidence: str | None
    extractor_version: int


def _columns(store, table: str) -> set[str]:
    return {str(row["name"]) for row in store.conn.execute(f"PRAGMA table_info({table})").fetchall()}


def ensure_experience_metadata_schema(store) -> None:
    """Idempotently add S3 metadata tables and the nullable thread link."""
    cur = store.conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS source_events (
            source_event_id TEXT PRIMARY KEY,
            source_text TEXT NOT NULL,
            created_by TEXT NOT NULL,
            turn_no INTEGER,
            created_at TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS thread_subject_bindings (
            thread_id TEXT NOT NULL,
            owner TEXT NOT NULL,
            confidence REAL NOT NULL,
            evidence TEXT,
            extractor_version INTEGER NOT NULL,
            PRIMARY KEY (thread_id, owner, evidence)
        )
        """
    )
    if "source_event_id" not in _columns(store, "threads"):
        cur.execute("ALTER TABLE threads ADD COLUMN source_event_id TEXT")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_threads_source_event_id ON threads(source_event_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_subject_bindings_thread_id ON thread_subject_bindings(thread_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_subject_bindings_owner ON thread_subject_bindings(owner)")
    store.conn.commit()


def create_source_event(
    store,
    source_text: str,
    created_by: str,
    turn_no: int | None,
    created_at: str,
    source_event_id: str | None = None,
) -> SourceEvent:
    if not source_text.strip():
        raise ValueError("source_text must not be blank")
    created_by = (created_by or "").strip().lower()
    if created_by not in {"user", "assistant"}:
        raise ValueError("created_by must be user or assistant")
    source_event_id = source_event_id or ("event_" + uuid.uuid4().hex[:16])
    store.conn.execute(
        "INSERT INTO source_events(source_event_id, source_text, created_by, turn_no, created_at) VALUES (?, ?, ?, ?, ?)",
        (source_event_id, source_text, created_by, turn_no, created_at),
    )
    store.conn.commit()
    return SourceEvent(source_event_id, source_text, created_by, turn_no, created_at)


def get_source_event(store, source_event_id: str) -> SourceEvent | None:
    row = store.conn.execute(
        "SELECT source_event_id, source_text, created_by, turn_no, created_at FROM source_events WHERE source_event_id = ?",
        (source_event_id,),
    ).fetchone()
    if row is None:
        return None
    return SourceEvent(str(row["source_event_id"]), str(row["source_text"]), str(row["created_by"]), row["turn_no"], str(row["created_at"]))


def link_thread_to_source_event(store, thread_id: str, source_event_id: str) -> None:
    event = get_source_event(store, source_event_id)
    if event is None:
        raise ValueError(f"unknown source_event_id: {source_event_id}")
    row = store.conn.execute("SELECT 1 FROM threads WHERE thread_id = ?", (thread_id,)).fetchone()
    if row is None:
        raise ValueError(f"unknown thread_id: {thread_id}")
    store.conn.execute("UPDATE threads SET source_event_id = ? WHERE thread_id = ?", (source_event_id, thread_id))
    store.conn.commit()


def save_thread_subject_bindings(
    store,
    thread_id: str,
    bindings: Iterable[SubjectBinding],
    extractor_version: int = 1,
) -> None:
    if extractor_version < 1:
        raise ValueError("extractor_version must be >= 1")
    row = store.conn.execute("SELECT 1 FROM threads WHERE thread_id = ?", (thread_id,)).fetchone()
    if row is None:
        raise ValueError(f"unknown thread_id: {thread_id}")
    cur = store.conn.cursor()
    for binding in bindings:
        cur.execute(
            "INSERT OR REPLACE INTO thread_subject_bindings(thread_id, owner, confidence, evidence, extractor_version) VALUES (?, ?, ?, ?, ?)",
            (thread_id, binding.owner.value, float(binding.confidence), binding.evidence, extractor_version),
        )
    store.conn.commit()


def get_thread_subject_bindings(store, thread_id: str) -> list[StoredSubjectBinding]:
    rows = store.conn.execute(
        "SELECT thread_id, owner, confidence, evidence, extractor_version FROM thread_subject_bindings WHERE thread_id = ? ORDER BY rowid",
        (thread_id,),
    ).fetchall()
    return [
        StoredSubjectBinding(
            thread_id=str(row["thread_id"]),
            owner=SubjectOwner(str(row["owner"])),
            confidence=float(row["confidence"]),
            evidence=row["evidence"],
            extractor_version=int(row["extractor_version"]),
        )
        for row in rows
    ]


def get_thread_source_event_id(store, thread_id: str) -> str | None:
    row = store.conn.execute("SELECT source_event_id FROM threads WHERE thread_id = ?", (thread_id,)).fetchone()
    return None if row is None or row["source_event_id"] is None else str(row["source_event_id"])
