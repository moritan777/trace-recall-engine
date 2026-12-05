"""Temporal Concept Binding and Cue Generation Prototype (Phase T1 & T2).

Translates relative and absolute time expressions into absolute temporal concepts
(e.g., DATE:YYYY-MM-DD, MONTH:YYYY-MM) relative to a reference time and timezone,
and generates weighted temporal cues for activation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import re
from typing import List, Optional

from trace_recall.extractors.base import ExtractedWord


@dataclass(frozen=True)
class TemporalConcept:
    key: str  # e.g., "DATE:2026-12-16" or "MONTH:2027-02"
    surface_text: str | None = None
    granularity: str = "DAY"
    weight: float = 1.0


@dataclass(frozen=True)
class WeightedTemporalCue:
    key: str
    distance_days: int
    weight: float


class TemporalConceptBinding:
    """Binds temporal expressions in utterances to absolute temporal concepts."""

    def extract(
        self,
        text: str,
        reference_time: datetime,
        timezone: str = "Asia/Tokyo",
    ) -> list[TemporalConcept]:
        concepts: list[TemporalConcept] = []
        text_clean = text.strip()

        # 1. Next week weekday expressions (e.g. "来週水曜日")
        # Mon=0, Tue=1, Wed=2, Thu=3, Fri=4, Sat=5, Sun=6
        weekdays = {"月": 0, "火": 1, "水": 2, "木": 3, "金": 4, "土": 5, "日": 6}
        if "来週" in text_clean:
            for w_char, w_idx in weekdays.items():
                if f"来週{w_char}" in text_clean:
                    wd = reference_time.weekday()
                    days_to_monday = (7 - wd) % 7
                    if days_to_monday == 0:
                        days_to_monday = 7
                    target_date = reference_time.date() + timedelta(days=days_to_monday + w_idx)
                    date_str = target_date.strftime("%Y-%m-%d")
                    concepts.append(TemporalConcept(
                        key=f"DATE:{date_str}",
                        surface_text=f"来週{w_char}曜日",
                        granularity="DAY",
                        weight=1.0
                    ))
                    return concepts

        # 2. YYYY年M月D日
        m_ymd = re.search(r'(\d{4})年(\d{1,2})月(\d{1,2})日', text_clean)
        if m_ymd:
            year = int(m_ymd.group(1))
            month = int(m_ymd.group(2))
            day = int(m_ymd.group(3))
            try:
                dt = datetime(year, month, day)
                date_str = dt.strftime("%Y-%m-%d")
                if not any(c.key == f"DATE:{date_str}" for c in concepts):
                    concepts.append(TemporalConcept(
                        key=f"DATE:{date_str}",
                        surface_text=m_ymd.group(0),
                        granularity="DAY",
                        weight=1.0
                    ))
            except ValueError:
                pass

        # 3. M月D日
        m_md = re.search(r'(\d{1,2})月(\d{1,2})日', text_clean)
        if m_md and not m_ymd:
            month = int(m_md.group(1))
            day = int(m_md.group(2))
            year = reference_time.year
            if month < reference_time.month:
                year += 1
            try:
                dt = datetime(year, month, day)
                date_str = dt.strftime("%Y-%m-%d")
                if not any(c.key == f"DATE:{date_str}" for c in concepts):
                    concepts.append(TemporalConcept(
                        key=f"DATE:{date_str}",
                        surface_text=m_md.group(0),
                        granularity="DAY",
                        weight=1.0
                    ))
            except ValueError:
                pass

        # 4. Day-only like "16日"
        if not m_ymd and not m_md:
            m_day = re.search(r'(\d{1,2})日', text_clean)
            if m_day:
                day = int(m_day.group(1))
                year = reference_time.year
                month = reference_time.month
                try:
                    dt = datetime(year, month, day)
                    if dt < reference_time:
                        if month == 12:
                            dt = datetime(year + 1, 1, day)
                        else:
                            dt = datetime(year, month + 1, day)
                    date_str = dt.strftime("%Y-%m-%d")
                    if not any(c.key == f"DATE:{date_str}" for c in concepts):
                        concepts.append(TemporalConcept(
                            key=f"DATE:{date_str}",
                            surface_text=m_day.group(0),
                            granularity="DAY",
                            weight=1.0
                        ))
                except ValueError:
                    pass

        # 5. Relative day expressions
        if "今日" in text_clean:
            dt = reference_time
            date_str = dt.strftime("%Y-%m-%d")
            concepts.append(TemporalConcept(key=f"DATE:{date_str}", surface_text="今日", granularity="DAY", weight=1.0))

        if "明日" in text_clean:
            dt = reference_time + timedelta(days=1)
            date_str = dt.strftime("%Y-%m-%d")
            concepts.append(TemporalConcept(key=f"DATE:{date_str}", surface_text="明日", granularity="DAY", weight=1.0))

        if "明後日" in text_clean:
            dt = reference_time + timedelta(days=2)
            date_str = dt.strftime("%Y-%m-%d")
            concepts.append(TemporalConcept(key=f"DATE:{date_str}", surface_text="明後日", granularity="DAY", weight=1.0))

        if "昨日" in text_clean:
            dt = reference_time - timedelta(days=1)
            date_str = dt.strftime("%Y-%m-%d")
            concepts.append(TemporalConcept(key=f"DATE:{date_str}", surface_text="昨日", granularity="DAY", weight=1.0))

        if "一昨日" in text_clean:
            dt = reference_time - timedelta(days=2)
            date_str = dt.strftime("%Y-%m-%d")
            concepts.append(TemporalConcept(key=f"DATE:{date_str}", surface_text="一昨日", granularity="DAY", weight=1.0))

        # 6. Long-term / Month expressions
        m_start = re.search(r'(\d{4})年(\d{1,2})月', text_clean)
        if m_start:
            start_y = int(m_start.group(1))
            start_m = int(m_start.group(2))
            remaining_text = text_clean[m_start.end():]
            m_end = re.search(r'(?:(\d{4})年)?(\d{1,2})月', remaining_text)
            if m_end:
                end_y = int(m_end.group(1)) if m_end.group(1) else start_y
                end_m = int(m_end.group(2))
                cur_dt = datetime(start_y, start_m, 1)
                end_dt = datetime(end_y, end_m, 1)
                while cur_dt <= end_dt:
                    m_str = cur_dt.strftime("%Y-%m")
                    concepts.append(TemporalConcept(
                        key=f"MONTH:{m_str}",
                        surface_text=f"{m_str}",
                        granularity="MONTH",
                        weight=1.0
                    ))
                    if cur_dt.month == 12:
                        cur_dt = datetime(cur_dt.year + 1, 1, 1)
                    else:
                        cur_dt = datetime(cur_dt.year, cur_dt.month + 1, 1)

        return concepts


class TemporalCueGenerator:
    """Generates weighted temporal cues centered around a reference date."""

    DEFAULT_WEIGHTS = {
        0: 1.00,
        1: 0.85,
        2: 0.70,
        3: 0.55,
        4: 0.40,
        5: 0.30,
        6: 0.20,
        7: 0.10,
    }

    def generate(
        self,
        reference_time: datetime,
        window_days: int = 7,
    ) -> list[WeightedTemporalCue]:
        cues: list[WeightedTemporalCue] = []
        ref_date = reference_time.date()

        for offset in range(-window_days, window_days + 1):
            target_date = ref_date + timedelta(days=offset)
            abs_offset = abs(offset)
            weight = self.DEFAULT_WEIGHTS.get(abs_offset, 0.05 if abs_offset <= window_days else 0.0)
            if weight > 0:
                cues.append(WeightedTemporalCue(
                    key=f"DATE:{target_date.strftime('%Y-%m-%d')}",
                    distance_days=offset,
                    weight=weight
                ))
        return cues

    def generate_month_cue(self, reference_time: datetime) -> WeightedTemporalCue:
        m_str = reference_time.strftime("%Y-%m")
        return WeightedTemporalCue(
            key=f"MONTH:{m_str}",
            distance_days=0,
            weight=1.0
        )


def build_production_recall_query(
    semantic_words: list[ExtractedWord],
    reference_time: datetime,
    user_utterance: str | None = None,
    window_days: int = 7,
    enable_month_cue: bool = True,
) -> list[ExtractedWord]:
    """Builds a merged query payload for Production Recall containing semantic cues,

    temporal auto cues (±window_days around reference_time), and temporal explicit cues
    parsed from user_utterance.
    """
    cue_gen = TemporalCueGenerator()
    binder = TemporalConceptBinding()

    word_map: dict[str, float] = {}

    # Add semantic words
    for w in semantic_words:
        if w.word:
            word_map[w.word] = max(word_map.get(w.word, 0.0), w.weight)

    # Add temporal auto cues
    auto_cues = cue_gen.generate(reference_time, window_days=window_days)
    for ac in auto_cues:
        word_map[ac.key] = max(word_map.get(ac.key, 0.0), ac.weight)

    # Add month cue if enabled
    if enable_month_cue:
        m_cue = cue_gen.generate_month_cue(reference_time)
        word_map[m_cue.key] = max(word_map.get(m_cue.key, 0.0), m_cue.weight)

    # Add temporal explicit cues from user utterance
    if user_utterance and user_utterance.strip():
        explicit_concepts = binder.extract(user_utterance, reference_time)
        for ec in explicit_concepts:
            word_map[ec.key] = max(word_map.get(ec.key, 0.0), 1.2)  # explicit date cue gets 1.2 weight

    return [ExtractedWord(word, weight) for word, weight in sorted(word_map.items(), key=lambda kv: (-kv[1], kv[0]))]
