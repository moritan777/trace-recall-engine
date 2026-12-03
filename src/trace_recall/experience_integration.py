"""Opt-in end-to-end Experience extraction, persistence, and recall.

This module does not replace the legacy production route. It composes the
Phase S1 extractor, Phase S4 save API, and existing Activation/Gate classes.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .experience_save import SavedExperienceBatch, save_experience_extraction
from .experience_units import ExperienceExtractionResult, ParticipantContext


@dataclass(frozen=True)
class ExperienceRecallResult:
    query_extraction: ExperienceExtractionResult
    activation: Any
    gated: Any


def extract_and_save_experiences(
    store,
    extractor,
    text: str,
    created_by: str,
    *,
    participants: ParticipantContext | None = None,
    context: list[dict[str, str]] | None = None,
    turn_no: int | None = None,
    source_event_id: str | None = None,
    extractor_version: int = 1,
) -> SavedExperienceBatch:
    extraction = extractor.extract_experiences(
        text=text,
        created_by=created_by,
        participants=participants,
        context=context,
    )
    return save_experience_extraction(
        store,
        extraction,
        created_by,
        turn_no=turn_no,
        source_event_id=source_event_id,
        extractor_version=extractor_version,
    )


def recall_experiences(
    store,
    extractor,
    engine,
    gate,
    query_text: str,
    created_by: str,
    *,
    participants: ParticipantContext | None = None,
    context: list[dict[str, str]] | None = None,
    top_words: int = 20,
    top_threads: int = 8,
) -> ExperienceRecallResult:
    query_extraction = extractor.extract_experiences(
        text=query_text,
        created_by=created_by,
        participants=participants,
        context=context,
    )
    query_words = []
    for unit in query_extraction.experiences:
        query_words.extend(unit.words)
    activation = engine.activate(query_words, top_words=top_words, top_threads=top_threads)
    gated = gate.gate(activation)
    return ExperienceRecallResult(query_extraction, activation, gated)
