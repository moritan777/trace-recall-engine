"""Opt-in save API for one source event and its extracted experiences.

Phase S4 does not replace the legacy production save route. Callers must
explicitly invoke save_experience_extraction(). One call creates exactly one
SourceEvent and one to four Threads sharing the same source_event_id and turn.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from .experience_metadata import (
    create_source_event,
    ensure_experience_metadata_schema,
    link_thread_to_source_event,
    save_thread_subject_bindings,
)
from .experience_units import ExperienceExtractionResult
from .extractors.base import ExtractedWord
from .temporal_concept import TemporalConceptBinding


@dataclass(frozen=True)
class SavedExperienceThread:
    thread_id: str
    source_event_id: str
    source_text: str
    turn_no: int


@dataclass(frozen=True)
class SavedExperienceBatch:
    source_event_id: str
    source_text: str
    created_by: str
    turn_no: int
    threads: list[SavedExperienceThread]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def save_experience_extraction(
    store,
    extraction: ExperienceExtractionResult,
    created_by: str,
    *,
    turn_no: int | None = None,
    created_at: str | None = None,
    source_event_id: str | None = None,
    extractor_version: int = 1,
    reference_time: datetime | None = None,
    enable_temporal_binding: bool = True,
) -> SavedExperienceBatch:
    """Persist one extraction result without changing legacy save behavior.

    A missing turn_no advances the authoritative store turn exactly once.
    Every generated Thread receives that same turn_no and source_event_id.
    When enable_temporal_binding is True and reference_time is provided (or parsed from created_at),
    Temporal Concepts (DATE:YYYY-MM-DD, MONTH:YYYY-MM) are automatically extracted per experience unit.
    """
    created_by = (created_by or "").strip().lower()
    if created_by not in {"user", "assistant"}:
        raise ValueError("created_by must be user or assistant")
    if not extraction.experiences:
        raise ValueError("extraction must contain at least one experience")

    ensure_experience_metadata_schema(store)
    effective_turn = int(turn_no) if turn_no is not None else int(store.begin_turn())
    if effective_turn < 0:
        raise ValueError("turn_no must be >= 0")
    effective_created_at = created_at or _utc_now_iso()

    # Determine reference_time for temporal concept binding
    effective_ref_time = reference_time
    if effective_ref_time is None and created_at:
        try:
            # Parse ISO format if provided
            clean_ts = created_at.replace("Z", "+00:00")
            effective_ref_time = datetime.fromisoformat(clean_ts)
        except (ValueError, TypeError):
            effective_ref_time = None

    event = create_source_event(
        store,
        source_text=extraction.source_text,
        created_by=created_by,
        turn_no=effective_turn,
        created_at=effective_created_at,
        source_event_id=source_event_id,
    )

    temporal_binder = TemporalConceptBinding() if enable_temporal_binding and effective_ref_time else None

    saved: list[SavedExperienceThread] = []
    for experience in extraction.experiences:
        final_words = list(experience.words)
        if temporal_binder and effective_ref_time:
            t_concepts = temporal_binder.extract(experience.text, effective_ref_time)
            existing_word_texts = {w.word for w in final_words}
            for tc in t_concepts:
                if tc.key not in existing_word_texts:
                    final_words.append(ExtractedWord(tc.key, tc.weight))
                    existing_word_texts.add(tc.key)

        thread_id = store.create_thread(
            final_words,
            source_text=experience.text,
            created_by=created_by,
            turn_no=effective_turn,
        )
        link_thread_to_source_event(store, thread_id, event.source_event_id)
        save_thread_subject_bindings(
            store,
            thread_id,
            experience.subjects,
            extractor_version=extractor_version,
        )
        saved.append(
            SavedExperienceThread(
                thread_id=thread_id,
                source_event_id=event.source_event_id,
                source_text=experience.text,
                turn_no=effective_turn,
            )
        )

    return SavedExperienceBatch(
        source_event_id=event.source_event_id,
        source_text=extraction.source_text,
        created_by=created_by,
        turn_no=effective_turn,
        threads=saved,
    )
