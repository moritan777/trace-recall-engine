"""LLM-backed Trace word extractor.

This module preserves the pre-refactor LLM extraction prompt and post-processing.
"""

from __future__ import annotations

import json
import os
import sys
import time
from typing import Any, Callable

from .base import ExtractedWord, clamp, dedupe_extracted_words, normalize_word, parse_json_object
from .fallback import fallback_extract_words
from .schema import EXPERIENCE_EXTRACTION_RESPONSE_FORMAT
from trace_recall.experience_units import (
    MAX_EXPERIENCE_UNITS_PER_SOURCE,
    ExperienceExtractionResult,
    ParticipantContext,
    ExtractedExperience,
    SubjectBinding,
    SubjectOwner,
    FactCandidate,
)

ChatClient = Callable[..., str]


class LLMTraceExtractor:
    name = "llm"

    def __init__(self, base_url: str = "", api_key: str = "", model: str = "local-model", timeout_sec: float = 12.0, debug: bool = False, chat_client: ChatClient | None = None, normalize_base_url: Callable[[str], str] | None = None) -> None:
        if normalize_base_url is None:
            normalize_base_url = lambda value: value.rstrip("/")
        self.base_url = normalize_base_url(base_url or os.getenv("LLM_BASE_URL", ""))
        self.api_key = api_key or os.getenv("LLM_API_KEY", "")
        self.model = model or os.getenv("LLM_MODEL", "local-model")
        self.timeout_sec = timeout_sec
        self.debug = debug or os.getenv("LLM_EXTRACTOR_DEBUG", "").strip().lower() in {"1", "true", "yes", "on"}
        self.chat_client = chat_client
        self.last_result_metadata: dict[str, Any] = {}

    def extract(self, text: str) -> list[ExtractedWord]:
        started = time.perf_counter()
        metadata = {
            "configured_extractor": "llm", "actual_extractor": "fallback",
            "llm_attempted": bool(self.base_url), "llm_succeeded": False,
            "fallback_used": True, "failure_type": "NONE", "failure_message": "",
            "model": self.model, "timeout_sec": self.timeout_sec,
        }
        try:
            if self.base_url:
                print(f"[llm] extracting words via {self.base_url} model={self.model}", file=sys.stderr)
                try:
                    result = self._extract_with_llm(text)
                    metadata.update(actual_extractor="llm", llm_succeeded=True, fallback_used=False)
                    return result
                except Exception as exc:
                    metadata.update(failure_type=_failure_type(exc), failure_message=str(exc)[:500])
                    print(f"[warn] LLM word extraction failed, fallback used: {exc}", file=sys.stderr)
            return fallback_extract_words(text)
        finally:
            metadata["elapsed_ms"] = (time.perf_counter() - started) * 1000.0
            self.last_result_metadata = metadata


    def extract_experiences(
        self,
        text: str,
        created_by: str,
        context: list[dict[str, str]] | None = None,
        participants: ParticipantContext | None = None,
        assistant_name: str | None = None,
    ) -> ExperienceExtractionResult:
        """Shadow-extract independently recallable experience units and fact candidates.

        This method does not participate in the production save/recall path.
        It performs one LLM call that jointly decides experience boundaries,
        subject bindings, trace words, and fact candidates.
        """
        created_by = (created_by or "").strip().lower()
        if participants is None:
            participants = ParticipantContext(self_display_name=assistant_name)
        if created_by not in {"user", "assistant"}:
            raise ValueError("created_by must be 'user' or 'assistant'")
        if not text.strip():
            raise ValueError("text must not be blank")

        started = time.perf_counter()
        metadata = {
            "configured_extractor": "llm",
            "actual_extractor": "fallback",
            "llm_attempted": bool(self.base_url),
            "llm_succeeded": False,
            "fallback_used": True,
            "failure_type": "NONE",
            "failure_message": "",
            "model": self.model,
            "timeout_sec": self.timeout_sec,
            "mode": "experience_units_shadow",
        }
        try:
            if self.base_url:
                try:
                    result = self._extract_experiences_with_llm(
                        text=text,
                        created_by=created_by,
                        context=context,
                        participants=participants,
                    )
                    metadata.update(
                        actual_extractor="llm",
                        llm_succeeded=True,
                        fallback_used=False,
                        experience_count=len(result.experiences),
                        fact_candidate_count=len(result.fact_candidates),
                    )
                    return result
                except Exception as exc:
                    metadata.update(
                        failure_type=_failure_type(exc),
                        failure_message=str(exc)[:500],
                    )
                    print(
                        f"[warn] LLM experience extraction failed, UNKNOWN fallback used: {exc}",
                        file=sys.stderr,
                    )
            result = self._fallback_experience_result(text)
            metadata["experience_count"] = len(result.experiences)
            metadata["fact_candidate_count"] = len(result.fact_candidates)
            return result
        finally:
            metadata["elapsed_ms"] = (time.perf_counter() - started) * 1000.0
            self.last_experience_result_metadata = metadata

    def _extract_experiences_with_llm(
        self,
        text: str,
        created_by: str,
        context: list[dict[str, str]] | None,
        participants: ParticipantContext,
    ) -> ExperienceExtractionResult:
        if self.chat_client is None:
            raise RuntimeError("LLM chat client is not configured")

        self_name = participants.self_display_name or "unknown"
        user_name = participants.user_display_name or "unknown"
        system = f"""You extract independently recallable experience units and persistent fact candidates from one utterance.
Return strict JSON only. Preserve the input language and verbatim meaning.

Known conversation participants:
- SELF display name: {self_name}
- USER display name: {user_name}
Display names are identity hints, not exhaustive aliases and not deterministic string-matching rules.
Resolve first-person, second-person, nicknames, omitted subjects, and quoted speech from the recorded speaker and language context.
Treat subject metadata as a factual memory attribute, not a conversational guess.
If the current utterance or supplied recent context does not contain sufficient evidence to identify the content subject, use UNKNOWN.
Do not infer SELF merely because the user says someone previously "said", "liked", or "remembered" something.
Do not infer USER merely because the recorded speaker is the user, and do not infer SELF merely because the recorded speaker is the assistant.

A unit is an experience that may be useful to recall independently later.
Do not split mechanically by periods, commas, or conjunctions.
- Multiple sentences that describe the same subject, event, or state and merely add detail remain one unit.
- One sentence containing independent experiences must be split.
- A change of content subject is a strong reason to split.
- Multiple subject bindings do not by themselves justify merging independent facts. If different subjects have independently recallable attributes, preferences, actions, or states, split them into separate units. Keep multiple subjects in one unit only when the relation/comparison itself is the independently recallable experience.
- Return between 1 and {MAX_EXPERIENCE_UNITS_PER_SOURCE} units. Never return more than {MAX_EXPERIENCE_UNITS_PER_SOURCE}.
- Apply the same rules to user and assistant utterances.

For every unit, classify who the content is about:
- SELF: the assistant itself ({self_name})
- USER: the user
- SHARED: one real or imagined experience, plan, possession, or world jointly shared by assistant and user
- Do not add SHARED merely because both USER and SELF appear in the same unit. If the unit compares separate USER and SELF attributes, keep USER and SELF bindings without SHARED.
- THIRD_PARTY: someone other than assistant and user
- UNKNOWN: the subject cannot be safely determined

The recorded speaker and content subject are different. Do not infer USER only because the speaker is user. Do not infer SELF only because the speaker is assistant.
Quoted first-person language belongs to the quoted speaker, not automatically to the outer speaker.
A subject is the entity to which the experience's state, action, preference, possession, or experience is attributed. Mere objects, places, destinations, or things being observed are not THIRD_PARTY subjects.
A third party may be anonymous (for example, "that person"). Use THIRD_PARTY when it is clear the experience belongs to someone other than USER or SELF even if that person's identity is unknown. Use UNKNOWN only when the owner category itself cannot be determined.
A unit may contain multiple subject bindings. Use UNKNOWN rather than guessing.
Evidence must be a verbatim span from that unit, not a generated explanation.

Extract short trace words useful for reconnecting each unit later. Preserve proper nouns. Do not translate. Weight range is 0.1 to 2.0.

Additionally, extract persistent Current Fact candidates from the utterance if present.
- A fact candidate represents a lasting attribute, preference, identity, or state (e.g. preferred drink, hobby, name, dislike) rather than a transient event.
- subject_owner: USER, SELF, SHARED, THIRD_PARTY, or UNKNOWN (do not guess UNKNOWN).
- attribute: a normalized concept key (e.g. "preferred_drink", "hobby", "user.name").
- fact_text: a clear statement of the fact.
- evidence: a verbatim span from the source text.
- confidence: float between 0.0 and 1.0.
If no persistent facts are present, return an empty array for `fact_candidates`.

Schema:
{{
  "experiences": [
    {{
      "text": "verbatim or minimally trimmed unit text",
      "subjects": [{{"owner": "USER", "confidence": 0.95, "evidence": "verbatim span"}}],
      "words": [{{"word": "...", "weight": 1.0}}]
    }}
  ],
  "fact_candidates": [
    {{
      "subject_owner": "USER",
      "attribute": "preferred_drink",
      "fact_text": "最近は紅茶を好む傾向がある",
      "evidence": "紅茶の方が好きになってきた",
      "confidence": 0.9
    }}
  ]
}}
"""
        compact_context: list[dict[str, str]] = []
        for item in (context or [])[-2:]:
            role = str(item.get("role", "")).strip().lower()
            content = str(item.get("content", "")).strip()
            if role in {"user", "assistant"} and content:
                compact_context.append({"role": role, "content": content[:1000]})
        user_message = json.dumps(
            {
                "recorded_speaker": created_by,
                "participants": {
                    "SELF": participants.self_display_name,
                    "USER": participants.user_display_name,
                },
                "recent_context": compact_context,
                "utterance": text,
            },
            ensure_ascii=False,
        )
        try:
            content = self.chat_client(
                base_url=self.base_url,
                api_key=self.api_key,
                model=self.model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user_message},
                ],
                temperature=0.0,
                max_tokens=1200,
                timeout_sec=self.timeout_sec,
                response_format=EXPERIENCE_EXTRACTION_RESPONSE_FORMAT,
            )
        except TypeError:
            content = self.chat_client(
                base_url=self.base_url,
                api_key=self.api_key,
                model=self.model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user_message},
                ],
                temperature=0.0,
                max_tokens=1200,
                timeout_sec=self.timeout_sec,
            )
        return self._parse_experience_response(text, content)

    def _parse_experience_response(
        self,
        source_text: str,
        content: str,
    ) -> ExperienceExtractionResult:
        data = parse_json_object(content)
        rows = data.get("experiences")
        if not isinstance(rows, list) or not rows:
            raise ValueError("experiences must be a non-empty list")
        if len(rows) > MAX_EXPERIENCE_UNITS_PER_SOURCE:
            raise ValueError(
                f"experiences exceeds maximum {MAX_EXPERIENCE_UNITS_PER_SOURCE}"
            )

        experiences: list[ExtractedExperience] = []
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("each experience must be an object")
            unit_text = str(row.get("text", "")).strip()
            if not unit_text:
                raise ValueError("experience text must not be blank")

            subjects_raw = row.get("subjects")
            if not isinstance(subjects_raw, list) or not subjects_raw:
                raise ValueError("experience subjects must be a non-empty list")
            subjects: list[SubjectBinding] = []
            for subject_raw in subjects_raw:
                if not isinstance(subject_raw, dict):
                    raise ValueError("each subject must be an object")
                try:
                    owner = SubjectOwner(str(subject_raw.get("owner", "UNKNOWN")).upper())
                except ValueError as exc:
                    raise ValueError("invalid subject owner") from exc
                try:
                    confidence = float(subject_raw.get("confidence", 0.0))
                except (TypeError, ValueError) as exc:
                    raise ValueError("invalid subject confidence") from exc
                evidence_raw = subject_raw.get("evidence")
                evidence = None if evidence_raw is None else str(evidence_raw).strip()
                if evidence and evidence not in unit_text and evidence not in source_text:
                    raise ValueError("subject evidence must be verbatim source text")
                subjects.append(SubjectBinding(owner, confidence, evidence))

            words_raw = row.get("words")
            if not isinstance(words_raw, list) or not words_raw:
                raise ValueError("experience words must be a non-empty list")
            words: list[ExtractedWord] = []
            for word_raw in words_raw:
                if not isinstance(word_raw, dict):
                    raise ValueError("each word must be an object")
                word = normalize_word(str(word_raw.get("word", "")))
                if not word:
                    continue
                try:
                    weight = float(word_raw.get("weight", 1.0))
                except (TypeError, ValueError):
                    weight = 1.0
                words.append(ExtractedWord(word, clamp(weight, 0.1, 2.0)))
            words = dedupe_extracted_words(words)
            if not words:
                raise ValueError("experience contains no valid words")
            experiences.append(ExtractedExperience(unit_text, subjects, words))

        fact_candidates: list[FactCandidate] = []
        facts_raw = data.get("fact_candidates")
        if isinstance(facts_raw, list):
            for f_row in facts_raw:
                if not isinstance(f_row, dict):
                    continue
                try:
                    f_owner = SubjectOwner(str(f_row.get("subject_owner", "UNKNOWN")).upper())
                except ValueError:
                    f_owner = SubjectOwner.UNKNOWN
                attr = str(f_row.get("attribute", "")).strip()
                f_text = str(f_row.get("fact_text", "")).strip()
                f_ev = str(f_row.get("evidence", "")).strip()
                try:
                    f_conf = float(f_row.get("confidence", 0.8))
                except (TypeError, ValueError):
                    f_conf = 0.8
                if attr and f_text:
                    if f_ev and f_ev not in source_text and f_ev not in f_text:
                        f_ev = f_text[:10]
                    elif not f_ev:
                        f_ev = f_text[:10]
                    fact_candidates.append(FactCandidate(
                        subject_owner=f_owner,
                        attribute=attr,
                        fact_text=f_text,
                        evidence=f_ev,
                        confidence=clamp(f_conf, 0.0, 1.0),
                    ))

        return ExperienceExtractionResult(source_text, experiences, fact_candidates)

    def _fallback_experience_result(self, text: str) -> ExperienceExtractionResult:
        words = fallback_extract_words(text)
        if not words:
            words = [ExtractedWord(normalize_word(text) or "unknown", 0.1)]
        return ExperienceExtractionResult(
            source_text=text,
            experiences=[
                ExtractedExperience(
                    text=text.strip(),
                    subjects=[SubjectBinding(SubjectOwner.UNKNOWN, 0.0, None)],
                    words=words,
                )
            ],
            fact_candidates=[],
        )

    def _extract_with_llm(self, text: str) -> list[ExtractedWord]:
        system = (
            "You extract memory trigger words from an utterance.\n"
            "Preserve the input language. Do not translate extracted words into another language.\n"
            "\n"
            "Do not classify words.\n"
            "Do not infer relationship labels.\n"
            "Do not rewrite the utterance as a summary.\n"
            "Return strict JSON only.\n"
            "\n"
            "Schema:\n"
            "{\"words\":[{\"word\":\"...\",\"weight\":1.0}]}\n"
            "\n"
            "Extract short words that may be useful for reconnecting the experience later.\n"
            "\n"
            "Include:\n"
            "- people\n"
            "- objects\n"
            "- actions\n"
            "- places\n"
            "- feelings\n"
            "- time expressions\n"
            "- notable nouns, verbs, and adjectives\n"
            "- short relational bridge words when they are necessary to reconnect concrete entities later\n"
            "\n"
            "A relational bridge word is an ordinary word such as:\n"
            "名前, 好き, 嫌い, 誕生日, 約束, 仕事, 家族, 予定\n"
            "\n"
            "Do not return only the most specific proper noun when a short bridge word is necessary to reconstruct the connection later.\n"
            "\n"
            "Keep words short.\n"
            "Preserve meaningful inflection from the original utterance.\n"
            "Do not stem or lemmatize words merely to simplify them.\n"
            "Avoid full sentences and long phrases.\n"
            "\n"
            "Weight range: 0.4 to 1.4.\n"
            "Important concrete words may use 1.2 to 1.4.\n"
            "Bridge words should normally use about 0.8 to 1.1.\n"
            "\n"
            "Examples:\n"
            "\n"
            "Input:\n"
            "私の名前はのりこです。\n"
            "\n"
            "Output:\n"
            "{\"words\":[\n"
            "  {\"word\":\"名前\",\"weight\":1.0},\n"
            "  {\"word\":\"のりこ\",\"weight\":1.4}\n"
            "]}\n"
            "\n"
            "Input:\n"
            "僕の名前はみつきです。\n"
            "\n"
            "Output:\n"
            "{\"words\":[\n"
            "  {\"word\":\"名前\",\"weight\":1.0},\n"
            "  {\"word\":\"みつき\",\"weight\":1.4}\n"
            "]}\n"
            "\n"
            "Input:\n"
            "僕はチーズケーキが好きです。\n"
            "\n"
            "Output:\n"
            "{\"words\":[\n"
            "  {\"word\":\"チーズケーキ\",\"weight\":1.4},\n"
            "  {\"word\":\"好き\",\"weight\":1.0}\n"
            "]}\n"
            "\n"
            "Input:\n"
            "今度一緒に映画を見に行こうね。\n"
            "\n"
            "Output:\n"
            "{\"words\":[\n"
            "  {\"word\":\"今度\",\"weight\":0.9},\n"
            "  {\"word\":\"映画\",\"weight\":1.3},\n"
            "  {\"word\":\"見に行く\",\"weight\":1.0}\n"
            "]}\n"
            "\n"
            "Return JSON only."
        )
        user_message = f"Input:\n{text}\n\nReturn JSON only."
        if self.debug:
            print("[LLM Extractor Debug] system prompt BEGIN", file=sys.stderr)
            print(system, file=sys.stderr)
            print("[LLM Extractor Debug] system prompt END", file=sys.stderr)
            print("[LLM Extractor Debug] user message BEGIN", file=sys.stderr)
            print(user_message, file=sys.stderr)
            print("[LLM Extractor Debug] user message END", file=sys.stderr)

        content = self.chat_client(
            base_url=self.base_url,
            api_key=self.api_key,
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user_message},
            ],
            temperature=0.0,
            max_tokens=256,
            timeout_sec=self.timeout_sec,
        )
        if self.debug:
            print("[LLM Extractor Debug] raw response BEGIN", file=sys.stderr)
            print(content, file=sys.stderr)
            print("[LLM Extractor Debug] raw response END", file=sys.stderr)

        data = parse_json_object(content)
        words_raw = data.get("words", [])
        if self.debug:
            print("[LLM Extractor Debug] parsed words raw=" + json.dumps(words_raw, ensure_ascii=False), file=sys.stderr)
        words: list[ExtractedWord] = []
        removed_items: list[Any] = []
        for item in words_raw:
            if not isinstance(item, dict):
                removed_items.append(item)
                continue
            word = normalize_word(str(item.get("word", "")))
            if not word:
                removed_items.append(item, file=sys.stderr)
                continue
            try:
                weight = float(item.get("weight", 1.0))
            except Exception:
                weight = 1.0
            words.append(ExtractedWord(word, clamp(weight, 0.1, 2.0)))
        deduped_words = dedupe_extracted_words(words)
        final_words = deduped_words or fallback_extract_words(text)
        if self.debug:
            print("[LLM Extractor Debug] python normalized words=" + json.dumps([w.__dict__ for w in words], ensure_ascii=False), file=sys.stderr)
            print("[LLM Extractor Debug] python removed items=" + json.dumps(removed_items, ensure_ascii=False), file=sys.stderr)
            print("[LLM Extractor Debug] final words=" + json.dumps([w.__dict__ for w in final_words], ensure_ascii=False), file=sys.stderr)
            print(f"[LLM Extractor Debug] contains 名前 after python filter={'名前' in {w.word for w in final_words}}", file=sys.stderr)
        return final_words


def _failure_type(exc: Exception) -> str:
    name = type(exc).__name__.lower()
    message = str(exc).lower()
    if "timeout" in name or "timed out" in message or "timeout" in message:
        return "TIMEOUT"
    if "http" in name or "http" in message:
        return "HTTP_ERROR"
    if isinstance(exc, (ValueError, json.JSONDecodeError)) or "json" in message or "parse" in message:
        return "PARSE_ERROR"
    return "OTHER"
