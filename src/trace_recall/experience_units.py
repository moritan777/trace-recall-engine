"""First-class contracts for experience-unit extraction and subject binding.

This module is intentionally model-only.  It does not alter the production
extractor, storage, activation, gate, or working-memory paths.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .extractors.base import ExtractedWord
else:
    ExtractedWord = Any

MAX_EXPERIENCE_UNITS_PER_SOURCE = 4


@dataclass(frozen=True)
class ParticipantContext:
    """Known display names supplied by a caller as LLM identity hints.

    A display name is not an alias dictionary and is never a deterministic
    string-matching rule. Reference resolution remains an LLM responsibility.
    """

    self_display_name: str | None = None
    user_display_name: str | None = None

    def __post_init__(self) -> None:
        for value in (self.self_display_name, self.user_display_name):
            if value is not None and not value.strip():
                raise ValueError("participant display name must be non-blank when provided")


class SubjectOwner(str, Enum):
    """Who an experience is about, independent of who uttered it."""

    SELF = "SELF"
    USER = "USER"
    SHARED = "SHARED"
    THIRD_PARTY = "THIRD_PARTY"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class SubjectBinding:
    """A subject classification grounded in verbatim source evidence."""

    owner: SubjectOwner
    confidence: float
    evidence: str | None = None

    def __post_init__(self) -> None:
        if not 0.0 <= float(self.confidence) <= 1.0:
            raise ValueError("subject confidence must be between 0.0 and 1.0")
        if self.evidence is not None and not self.evidence.strip():
            raise ValueError("subject evidence must be non-blank when provided")


@dataclass
class ExtractedExperience:
    """One independently recallable experience extracted from an utterance."""

    text: str
    subjects: list[SubjectBinding]
    words: list[ExtractedWord]

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("experience text must not be blank")
        if not self.subjects:
            raise ValueError("experience must contain at least one subject binding")
        if not self.words:
            raise ValueError("experience must contain at least one extracted word")


@dataclass
class ExperienceExtractionResult:
    """Result of decomposing one source event into one to four experiences."""

    source_text: str
    experiences: list[ExtractedExperience] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.source_text.strip():
            raise ValueError("source text must not be blank")
        if not 1 <= len(self.experiences) <= MAX_EXPERIENCE_UNITS_PER_SOURCE:
            raise ValueError(
                "experience count must be between 1 and "
                f"{MAX_EXPERIENCE_UNITS_PER_SOURCE}"
            )
