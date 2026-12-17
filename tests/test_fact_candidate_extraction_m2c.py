"""Phase M2-C2 Unit tests for simultaneous experience and fact candidate extraction."""

import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from trace_recall.extractors.llm import LLMTraceExtractor
from trace_recall.experience_units import SubjectOwner, FactCandidate, ExperienceExtractionResult


def mock_chat_client_with_facts(*args, **kwargs):
    return """
    {
      "experiences": [
        {
          "text": "最近は紅茶を好む傾向がある",
          "subjects": [{"owner": "USER", "confidence": 0.95, "evidence": "紅茶"}],
          "words": [{"word": "紅茶", "weight": 1.2}]
        }
      ],
      "fact_candidates": [
        {
          "subject_owner": "USER",
          "attribute": "preferred_drink",
          "fact_text": "最近は紅茶を好む傾向がある",
          "evidence": "紅茶",
          "confidence": 0.9
        }
      ]
    }
    """


def test_simultaneous_experience_and_fact_extraction():
    extractor = LLMTraceExtractor(base_url="http://localhost:11434", chat_client=mock_chat_client_with_facts)
    result = extractor.extract_experiences("最近は紅茶を好む傾向がある", created_by="user")

    assert isinstance(result, ExperienceExtractionResult)
    assert len(result.experiences) == 1
    assert len(result.fact_candidates) == 1

    fact = result.fact_candidates[0]
    assert fact.subject_owner == SubjectOwner.USER
    assert fact.attribute == "preferred_drink"
    assert fact.fact_text == "最近は紅茶を好む傾向がある"
    assert fact.evidence == "紅茶"
    assert fact.confidence == 0.9
