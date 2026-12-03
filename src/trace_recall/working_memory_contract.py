"""Subject-aware Working Memory contract for Trace Recall.

This module converts query extraction plus selected GatedThreadGroups into a
plain, serializable contract. It does not re-rank, filter, or alter Recall.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .experience_units import SubjectBinding


@dataclass(frozen=True)
class WorkingMemoryQuery:
    text: str
    subjects: list[SubjectBinding] = field(default_factory=list)
    words: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class WorkingMemoryExperience:
    thread_id: str
    source_event_id: str | None
    source_text: str
    recorded_speaker: str | None
    subjects: list[SubjectBinding] = field(default_factory=list)
    words: list[str] = field(default_factory=list)
    score: float | None = None


@dataclass(frozen=True)
class WorkingMemoryContract:
    query: WorkingMemoryQuery
    recalled_experiences: list[WorkingMemoryExperience] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _dedupe_subjects(bindings: list[SubjectBinding]) -> list[SubjectBinding]:
    seen: set[tuple[str, str | None]] = set()
    result: list[SubjectBinding] = []
    for binding in bindings:
        key = (binding.owner.value, binding.evidence)
        if key not in seen:
            seen.add(key)
            result.append(binding)
    return result


def query_from_extraction(query_text: str, extraction) -> WorkingMemoryQuery:
    subjects: list[SubjectBinding] = []
    words: list[str] = []
    for unit in extraction.experiences:
        subjects.extend(unit.subjects)
        for item in unit.words:
            if item.word not in words:
                words.append(item.word)
    return WorkingMemoryQuery(query_text, _dedupe_subjects(subjects), words)


def build_working_memory_contract(store, query_text: str, query_extraction, gated) -> WorkingMemoryContract:
    """Build contract from already-selected candidates without ranking changes."""
    recalled: list[WorkingMemoryExperience] = []
    for group in gated.threads:
        for thread_id in group.member_thread_ids:
            thread = store.get_thread(thread_id)
            if thread is None:
                continue
            bindings = list(group.subject_bindings_by_thread.get(thread_id, thread.subject_bindings))
            recalled.append(
                WorkingMemoryExperience(
                    thread_id=thread_id,
                    source_event_id=thread.source_event_id,
                    source_text=thread.source_text or "",
                    recorded_speaker=thread.created_by,
                    subjects=bindings,
                    words=list(thread.words),
                    score=float(group.score),
                )
            )
    return WorkingMemoryContract(query_from_extraction(query_text, query_extraction), recalled)


def render_working_memory(contract: WorkingMemoryContract) -> str:
    """Render a compact LLM-facing block without exposing engine internals."""
    query_subjects = ", ".join(binding.owner.value for binding in contract.query.subjects) or "UNKNOWN"
    lines = [
        "[Memory context]",
        f"Question subject: {query_subjects}",
        "Use the subject attached to each recalled experience to avoid mixing USER and SELF.",
        "The recorded speaker is the utterance author and is not the same as the content subject.",
        "UNKNOWN means the content owner was not established; do not infer it from recorded speaker alone.",
        "Recalled experiences:",
    ]
    if not contract.recalled_experiences:
        lines.append("- none")
        return "\n".join(lines)
    for item in contract.recalled_experiences:
        subjects = ", ".join(binding.owner.value for binding in item.subjects) or "UNKNOWN"
        lines.extend([
            f"- subject: {subjects}",
            f"  recorded speaker: {item.recorded_speaker or 'unknown'}",
            f"  related utterance: {item.source_text}",
        ])
    return "\n".join(lines)
