"""Persistence for source-event identity, native thread subject metadata, and Current Facts.

Phase S3A / M2-B. Call ``ensure_experience_metadata_schema(store)`` explicitly
before using CRUD operations.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import uuid
from typing import Iterable, Any

from .experience_units import FactCandidate, FactStatus, SubjectBinding, SubjectOwner


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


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


@dataclass(frozen=True)
class CurrentFact:
    """Current active, superseded, or uncertain fact grounded in a SourceEvent."""

    fact_id: str
    subject_owner: SubjectOwner
    attribute: str
    fact_text: str
    status: FactStatus = FactStatus.ACTIVE
    confidence: float = 1.0
    source_event_id: str | None = None
    created_at: str = ""
    updated_at: str = ""
    supersedes_fact_id: str | None = None


def _columns(store, table: str) -> set[str]:
    return {str(row["name"]) for row in store.conn.execute(f"PRAGMA table_info({table})").fetchall()}


def ensure_experience_metadata_schema(store) -> None:
    """Idempotently add metadata tables, thread link, and current_facts table."""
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
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS current_facts (
            fact_id TEXT PRIMARY KEY,
            subject_owner TEXT NOT NULL,
            attribute TEXT NOT NULL,
            fact_text TEXT NOT NULL,
            status TEXT NOT NULL,
            confidence REAL NOT NULL DEFAULT 1.0,
            source_event_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            supersedes_fact_id TEXT,
            FOREIGN KEY (source_event_id) REFERENCES source_events(source_event_id),
            FOREIGN KEY (supersedes_fact_id) REFERENCES current_facts(fact_id)
        )
        """
    )
    if "source_event_id" not in _columns(store, "threads"):
        cur.execute("ALTER TABLE threads ADD COLUMN source_event_id TEXT")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_threads_source_event_id ON threads(source_event_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_subject_bindings_thread_id ON thread_subject_bindings(thread_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_subject_bindings_owner ON thread_subject_bindings(owner)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_current_facts_subject ON current_facts(subject_owner)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_current_facts_status ON current_facts(status)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_current_facts_attribute ON current_facts(attribute)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_current_facts_source_event ON current_facts(source_event_id)")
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


# --- Current Facts CRUD API (Phase M2-B) ---

def save_current_fact(
    store,
    subject_owner: SubjectOwner,
    attribute: str,
    fact_text: str,
    *,
    status: FactStatus = FactStatus.ACTIVE,
    confidence: float = 1.0,
    source_event_id: str | None = None,
    supersedes_fact_id: str | None = None,
    created_at: str | None = None,
    fact_id: str | None = None,
) -> CurrentFact:
    """Save or update a Current Fact linked to a Source Event without mutating Episode traces."""
    attribute = (attribute or "").strip()
    fact_text = (fact_text or "").strip()
    if not attribute:
        raise ValueError("attribute must not be blank")
    if not fact_text:
        raise ValueError("fact_text must not be blank")
    if not 0.0 <= float(confidence) <= 1.0:
        raise ValueError("confidence must be between 0.0 and 1.0")

    ensure_experience_metadata_schema(store)

    if source_event_id is not None:
        event = get_source_event(store, source_event_id)
        if event is None:
            raise ValueError(f"unknown source_event_id: {source_event_id}")

    if supersedes_fact_id is not None:
        old_fact = get_current_fact(store, supersedes_fact_id)
        if old_fact is None:
            raise ValueError(f"unknown supersedes_fact_id: {supersedes_fact_id}")
        if old_fact.status != FactStatus.ACTIVE:
            raise ValueError(f"supersedes_fact_id fact is not ACTIVE (status: {old_fact.status})")
        if old_fact.subject_owner != subject_owner:
            raise ValueError(f"subject_owner mismatch: old={old_fact.subject_owner}, new={subject_owner}")
        if old_fact.attribute != attribute:
            raise ValueError(f"attribute mismatch: old={old_fact.attribute}, new={attribute}")

    now = created_at or _utc_now_iso()
    fact_id = fact_id or ("fact_" + uuid.uuid4().hex[:16])

    cur = store.conn.cursor()

    try:
        # If superseding an older fact, mark that older fact as SUPERSEDED and update its timestamp
        if supersedes_fact_id is not None:
            cur.execute(
                "UPDATE current_facts SET status = ?, updated_at = ? WHERE fact_id = ?",
                (FactStatus.SUPERSEDED.value, now, supersedes_fact_id),
            )

        cur.execute(
            """
            INSERT OR REPLACE INTO current_facts
            (fact_id, subject_owner, attribute, fact_text, status, confidence, source_event_id, created_at, updated_at, supersedes_fact_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fact_id,
                subject_owner.value,
                attribute,
                fact_text,
                status.value,
                float(confidence),
                source_event_id,
                now,
                now,
                supersedes_fact_id,
            ),
        )
        store.conn.commit()
    except Exception:
        store.conn.rollback()
        raise

    return CurrentFact(
        fact_id=fact_id,
        subject_owner=subject_owner,
        attribute=attribute,
        fact_text=fact_text,
        status=status,
        confidence=float(confidence),
        source_event_id=source_event_id,
        created_at=now,
        updated_at=now,
        supersedes_fact_id=supersedes_fact_id,
    )


def get_current_fact(store, fact_id: str) -> CurrentFact | None:
    """Retrieve one CurrentFact by fact_id."""
    ensure_experience_metadata_schema(store)
    row = store.conn.execute(
        """
        SELECT fact_id, subject_owner, attribute, fact_text, status, confidence,
               source_event_id, created_at, updated_at, supersedes_fact_id
        FROM current_facts
        WHERE fact_id = ?
        """,
        (fact_id,),
    ).fetchone()

    if row is None:
        return None

    return CurrentFact(
        fact_id=str(row["fact_id"]),
        subject_owner=SubjectOwner(str(row["subject_owner"])),
        attribute=str(row["attribute"]),
        fact_text=str(row["fact_text"]),
        status=FactStatus(str(row["status"])),
        confidence=float(row["confidence"]),
        source_event_id=row["source_event_id"],
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        supersedes_fact_id=row["supersedes_fact_id"],
    )


def get_active_facts(store, subject_owner: SubjectOwner | None = None) -> list[CurrentFact]:
    """Retrieve all ACTIVE current facts, optionally filtered by subject_owner."""
    ensure_experience_metadata_schema(store)
    if subject_owner is not None:
        rows = store.conn.execute(
            """
            SELECT fact_id, subject_owner, attribute, fact_text, status, confidence,
                   source_event_id, created_at, updated_at, supersedes_fact_id
            FROM current_facts
            WHERE status = ? AND subject_owner = ?
            ORDER BY created_at DESC, rowid DESC
            """,
            (FactStatus.ACTIVE.value, subject_owner.value),
        ).fetchall()
    else:
        rows = store.conn.execute(
            """
            SELECT fact_id, subject_owner, attribute, fact_text, status, confidence,
                   source_event_id, created_at, updated_at, supersedes_fact_id
            FROM current_facts
            WHERE status = ?
            ORDER BY created_at DESC, rowid DESC
            """,
            (FactStatus.ACTIVE.value,),
        ).fetchall()

    return [
        CurrentFact(
            fact_id=str(row["fact_id"]),
            subject_owner=SubjectOwner(str(row["subject_owner"])),
            attribute=str(row["attribute"]),
            fact_text=str(row["fact_text"]),
            status=FactStatus(str(row["status"])),
            confidence=float(row["confidence"]),
            source_event_id=row["source_event_id"],
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            supersedes_fact_id=row["supersedes_fact_id"],
        )
        for row in rows
    ]


def get_fact_history(store, attribute: str, subject_owner: SubjectOwner | None = None) -> list[CurrentFact]:
    """Retrieve complete fact generation/superseding history for an attribute."""
    ensure_experience_metadata_schema(store)
    if subject_owner is not None:
        rows = store.conn.execute(
            """
            SELECT fact_id, subject_owner, attribute, fact_text, status, confidence,
                   source_event_id, created_at, updated_at, supersedes_fact_id
            FROM current_facts
            WHERE attribute = ? AND subject_owner = ?
            ORDER BY created_at DESC, rowid DESC
            """,
            (attribute, subject_owner.value),
        ).fetchall()
    else:
        rows = store.conn.execute(
            """
            SELECT fact_id, subject_owner, attribute, fact_text, status, confidence,
                   source_event_id, created_at, updated_at, supersedes_fact_id
            FROM current_facts
            WHERE attribute = ?
            ORDER BY created_at DESC, rowid DESC
            """,
            (attribute,),
        ).fetchall()

    return [
        CurrentFact(
            fact_id=str(row["fact_id"]),
            subject_owner=SubjectOwner(str(row["subject_owner"])),
            attribute=str(row["attribute"]),
            fact_text=str(row["fact_text"]),
            status=FactStatus(str(row["status"])),
            confidence=float(row["confidence"]),
            source_event_id=row["source_event_id"],
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            supersedes_fact_id=row["supersedes_fact_id"],
        )
        for row in rows
    ]


def supersede_fact(store, fact_id: str, new_fact_id: str | None = None) -> None:
    """Explicitly transition a fact to SUPERSEDED status."""
    ensure_experience_metadata_schema(store)
    fact = get_current_fact(store, fact_id)
    if fact is None:
        raise ValueError(f"unknown fact_id: {fact_id}")

    now = _utc_now_iso()
    store.conn.execute(
        "UPDATE current_facts SET status = ?, updated_at = ? WHERE fact_id = ?",
        (FactStatus.SUPERSEDED.value, now, fact_id),
    )
    store.conn.commit()


@dataclass(frozen=True)
class FactUpdateResult:
    status: str
    action: str
    applied: bool
    fact_id: str | None = None
    reason: str | None = None


def apply_fact_update_decision(
    store,
    candidate: FactCandidate,
    decision: dict[str, Any] | Any,
    source_event_id: str,
    *,
    fallback_used: bool = False,
) -> FactUpdateResult:
    """Apply an LLM UpdateDecision for a FactCandidate against Current Facts in storage (Phase M2-C3)."""
    if fallback_used:
        return FactUpdateResult(
            status="REJECTED",
            action="NONE",
            applied=False,
            reason="Extractor or LLM fallback occurred",
        )

    # Extract decision fields whether dict or object
    if isinstance(decision, dict):
        dec_str = str(decision.get("decision", "")).upper()
        target_fact_id = decision.get("target_fact_id")
    else:
        dec_str = str(getattr(decision, "decision", "")).upper()
        target_fact_id = getattr(decision, "target_fact_id", None)

    valid_decisions = {"ADD", "UPDATE", "HOLD", "KEEP", "IGNORE", "REVIEW"}
    if dec_str not in valid_decisions:
        return FactUpdateResult(
            status="REJECTED",
            action=dec_str or "UNKNOWN",
            applied=False,
            reason=f"Invalid decision value: {dec_str}",
        )

    # Decisions that do not modify DB
    if dec_str in {"HOLD", "KEEP", "IGNORE", "REVIEW"}:
        return FactUpdateResult(
            status="OK",
            action=dec_str,
            applied=False,
            reason=f"Decision {dec_str} requires no DB update",
        )

    # Candidate validation
    if not candidate.attribute.strip():
        return FactUpdateResult(
            status="REJECTED", action=dec_str, applied=False, reason="Fact attribute must not be blank"
        )
    if not candidate.fact_text.strip():
        return FactUpdateResult(
            status="REJECTED", action=dec_str, applied=False, reason="Fact text must not be blank"
        )
    if not candidate.evidence.strip():
        return FactUpdateResult(
            status="REJECTED", action=dec_str, applied=False, reason="Fact evidence must not be blank"
        )

    # Subject UNKNOWN check
    owner = candidate.subject_owner
    if isinstance(owner, str):
        try:
            owner = SubjectOwner(owner)
        except ValueError:
            return FactUpdateResult(
                status="REJECTED", action=dec_str, applied=False, reason=f"Invalid SubjectOwner: {owner}"
            )
    if owner == SubjectOwner.UNKNOWN:
        return FactUpdateResult(
            status="REJECTED", action=dec_str, applied=False, reason="Cannot register ACTIVE fact with UNKNOWN subject owner"
        )

    # SourceEvent check & Evidence verification
    event = get_source_event(store, source_event_id)
    if event is None:
        return FactUpdateResult(
            status="REJECTED", action=dec_str, applied=False, reason=f"Unknown source_event_id: {source_event_id}"
        )
    if candidate.evidence not in event.source_text:
        return FactUpdateResult(
            status="REJECTED", action=dec_str, applied=False, reason="Evidence string not found in SourceEvent text"
        )

    # Execute ADD or UPDATE
    if dec_str == "ADD":
        if target_fact_id is not None:
            return FactUpdateResult(
                status="REJECTED", action="ADD", applied=False, reason="ADD decision requires target_fact_id to be None"
            )
        try:
            saved_fact = save_current_fact(
                store,
                subject_owner=owner,
                attribute=candidate.attribute,
                fact_text=candidate.fact_text,
                status=FactStatus.ACTIVE,
                confidence=candidate.confidence,
                source_event_id=source_event_id,
            )
            return FactUpdateResult(
                status="OK", action="ADD", applied=True, fact_id=saved_fact.fact_id
            )
        except Exception as exc:
            return FactUpdateResult(
                status="ERROR", action="ADD", applied=False, reason=str(exc)
            )

    elif dec_str == "UPDATE":
        if not target_fact_id:
            return FactUpdateResult(
                status="REJECTED", action="UPDATE", applied=False, reason="UPDATE decision requires non-empty target_fact_id"
            )
        target_fact = get_current_fact(store, target_fact_id)
        if target_fact is None:
            return FactUpdateResult(
                status="REJECTED", action="UPDATE", applied=False, reason=f"Target fact_id {target_fact_id} not found"
            )
        if target_fact.status != FactStatus.ACTIVE:
            return FactUpdateResult(
                status="REJECTED", action="UPDATE", applied=False, reason=f"Target fact {target_fact_id} is not ACTIVE"
            )
        if target_fact.subject_owner != owner:
            return FactUpdateResult(
                status="REJECTED", action="UPDATE", applied=False, reason=f"Subject mismatch: target={target_fact.subject_owner}, candidate={owner}"
            )
        if target_fact.attribute != candidate.attribute:
            return FactUpdateResult(
                status="REJECTED", action="UPDATE", applied=False, reason=f"Attribute mismatch: target={target_fact.attribute}, candidate={candidate.attribute}"
            )

        try:
            saved_fact = save_current_fact(
                store,
                subject_owner=owner,
                attribute=candidate.attribute,
                fact_text=candidate.fact_text,
                status=FactStatus.ACTIVE,
                confidence=candidate.confidence,
                source_event_id=source_event_id,
                supersedes_fact_id=target_fact_id,
            )
            return FactUpdateResult(
                status="OK", action="UPDATE", applied=True, fact_id=saved_fact.fact_id
            )
        except Exception as exc:
            return FactUpdateResult(
                status="ERROR", action="UPDATE", applied=False, reason=str(exc)
            )

    return FactUpdateResult(
        status="REJECTED", action=dec_str, applied=False, reason=f"Unhandled decision: {dec_str}"
    )

