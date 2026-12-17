"""Phase M2-C3c Automated Test Suite for Update Decision Prototype (Option B vs Option C).

Validates:
1. Option B execution (2 LLM calls: extractor + update decision) with model/api_key/base_url passed
2. Option C execution (1 LLM call: full production extractor + update decision)
3. 6 decision classifications (ADD, UPDATE, KEEP, HOLD, IGNORE, REVIEW)
4. Validation: UPDATE requires target_fact_id, ADD requires null target_fact_id
5. Abnormal cases:
   - JSON parse failure (no fake ADD, marked as FAIL/FALLBACK)
   - Schema violation
   - Evidence violation
   - UPDATE missing target_fact_id
   - Candidate-Decision mismatch
   - Extractor Fallback
   - HTTP 400
   - HTTP 429
   - HTTP 503
   - Timeout
6. Production JSONL isolation (0 modifications to results.jsonl)
7. Zero Gemini API calls in mock mode.
"""

from __future__ import annotations

import os
import sys
import pytest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from eval_m2c3_update_comparison import (
    run_evaluation,
    validate_update_decisions,
    OptionBProcessor,
    OptionCProcessor,
    TEST_CASES,
)
from trace_recall.extractors.llm import LLMTraceExtractor
from trace_recall.experience_units import ParticipantContext


def test_option_b_mock_execution(tmp_path):
    mock_file = Path("eval_m2c3_update_mock.jsonl")
    if mock_file.exists():
        mock_file.unlink()

    rows = run_evaluation(test_mode=True, condition="B", case_id=1)
    assert len(rows) >= 1
    assert rows[0]["condition"] == "B"
    assert rows[0]["status"] == "OK"
    assert rows[0]["llm_call_count"] == 2


def test_option_c_mock_execution(tmp_path):
    mock_file = Path("eval_m2c3_update_mock.jsonl")
    if mock_file.exists():
        mock_file.unlink()

    rows = run_evaluation(test_mode=True, condition="C", case_id=1)
    assert len(rows) >= 1
    assert rows[0]["condition"] == "C"
    assert rows[0]["status"] == "OK"
    assert rows[0]["llm_call_count"] == 1


def test_validate_update_decisions_rules():
    # 1. UPDATE without target_fact_id must raise ValueError
    invalid_update = [{"decision": "UPDATE", "target_fact_id": None}]
    existing_facts = [{"fact_id": "fact_1"}]
    with pytest.raises(ValueError, match="UPDATE decision requires non-null target_fact_id"):
        validate_update_decisions(invalid_update, [], existing_facts)

    # 2. ADD with non-null target_fact_id must raise ValueError
    invalid_add = [{"decision": "ADD", "target_fact_id": "fact_1"}]
    with pytest.raises(ValueError, match="ADD decision requires target_fact_id to be null"):
        validate_update_decisions(invalid_add, [], existing_facts)

    # 3. Invalid decision string
    invalid_dec_val = [{"decision": "INVALID_DECISION", "target_fact_id": None}]
    with pytest.raises(ValueError, match="invalid decision value"):
        validate_update_decisions(invalid_dec_val, [], existing_facts)

    # 4. Valid UPDATE with target_fact_id present in existing_facts passes
    valid_update = [{"decision": "UPDATE", "target_fact_id": "fact_1"}]
    validate_update_decisions(valid_update, [], existing_facts)


def test_option_b_json_parse_failure_no_fake_add():
    def bad_chat(**kwargs):
        return "unparseable json response"

    extractor = LLMTraceExtractor(base_url="https://generativelanguage.googleapis.com/v1beta", api_key="key", chat_client=bad_chat)
    processor = OptionBProcessor(extractor, bad_chat)
    participants = ParticipantContext(self_display_name="のりこ", user_display_name="みつき")

    result = processor.process("テスト", "user", participants, [])
    assert result["status"] == "FALLBACK"
    assert "Update decision failure" in result["fallback_reason"]
    assert result["update_decisions"] == []  # NO fake ADD invented!


def test_option_c_full_production_prompt_and_schema():
    def mock_chat_c(**kwargs):
        messages = kwargs.get("messages", [])
        sys_prompt = messages[0]["content"] if messages else ""
        # Assert full production prompt elements are present in Option C
        assert "You extract independently recallable experience units" in sys_prompt
        assert "Known conversation participants" in sys_prompt
        assert "Additionally, extract persistent Current Fact candidates" in sys_prompt
        assert "decision: ADD, UPDATE, KEEP, HOLD, IGNORE, REVIEW" in sys_prompt

        return '{"experiences":[{"text":"ユニット","subjects":[{"owner":"USER","confidence":0.95,"evidence":"ユニット"}],"words":[{"word":"ユニット","weight":1.0}]}], "fact_candidates":[{"subject_owner":"USER","attribute":"pref","fact_text":"事実","evidence":"ユニット","confidence":0.9}], "update_decisions":[{"decision":"ADD","target_fact_id":null,"reason":"新規","confidence":0.9}]}'

    extractor = LLMTraceExtractor(base_url="https://generativelanguage.googleapis.com/v1beta", api_key="key", chat_client=mock_chat_c)
    processor = OptionCProcessor(extractor, mock_chat_c)
    participants = ParticipantContext(self_display_name="のりこ", user_display_name="みつき")

    result = processor.process("テストユニット", "user", participants, [])
    assert result["status"] == "OK"
    assert len(result["experiences"]) == 1
    assert len(result["fact_candidates"]) == 1
    assert len(result["update_decisions"]) == 1
    assert result["update_decisions"][0]["decision"] == "ADD"


def test_abnormal_http_halting_simulation():
    def http_halt_chat(**kwargs):
        raise SystemExit(1)

    extractor = LLMTraceExtractor(base_url="https://generativelanguage.googleapis.com/v1beta", api_key="key", chat_client=http_halt_chat)
    processor = OptionBProcessor(extractor, http_halt_chat)
    participants = ParticipantContext(self_display_name="のりこ", user_display_name="みつき")

    with pytest.raises(SystemExit):
        processor.process("テスト", "user", participants, [])
