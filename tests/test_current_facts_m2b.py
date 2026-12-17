"""Phase M2-B Unit tests for Current Facts storage, CRUD API, and history tracking."""

import os
import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from threaded_concept_memory_probe import ThreadedConceptMemoryStore
from trace_recall import (
    CurrentFact,
    FactStatus,
    create_source_event,
    ensure_experience_metadata_schema,
    get_active_facts,
    get_current_fact,
    get_fact_history,
    save_current_fact,
    supersede_fact,
)
from trace_recall.experience_units import SubjectOwner


@pytest.fixture
def memory_store(tmp_path):
    db_file = tmp_path / "test_m2b_store.db"
    store = ThreadedConceptMemoryStore(str(db_file))
    ensure_experience_metadata_schema(store)
    return store


def test_save_and_get_user_fact(memory_store):
    event = create_source_event(memory_store, "紅茶が好きになっちゃった", "user", 1, "2026-12-08T10:00:00Z")

    fact = save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.USER,
        attribute="preferred_drink",
        fact_text="最近は紅茶を好む傾向がある",
        status=FactStatus.UNCERTAIN,
        confidence=0.8,
        source_event_id=event.source_event_id,
    )

    assert fact.fact_id.startswith("fact_")
    assert fact.subject_owner == SubjectOwner.USER
    assert fact.attribute == "preferred_drink"
    assert fact.fact_text == "最近は紅茶を好む傾向がある"
    assert fact.status == FactStatus.UNCERTAIN
    assert fact.confidence == 0.8
    assert fact.source_event_id == event.source_event_id

    fetched = get_current_fact(memory_store, fact.fact_id)
    assert fetched == fact


def test_save_self_and_third_party_facts(memory_store):
    event1 = create_source_event(memory_store, "私はパズルゲームが好きです", "assistant", 2, "2026-12-08T11:00:00Z")
    event2 = create_source_event(memory_store, "田中さんは新しい車を買ったらしい", "user", 3, "2026-12-08T12:00:00Z")

    # SELF fact
    fact_self = save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.SELF,
        attribute="favorite_game_type",
        fact_text="のりこはパズルゲームが好きだと話した",
        status=FactStatus.ACTIVE,
        source_event_id=event1.source_event_id,
    )

    # THIRD_PARTY fact
    fact_tp = save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.THIRD_PARTY,
        attribute="neighbor_car",
        fact_text="田中さんは新しい車を購入した",
        status=FactStatus.ACTIVE,
        source_event_id=event2.source_event_id,
    )

    active_self = get_active_facts(memory_store, subject_owner=SubjectOwner.SELF)
    active_tp = get_active_facts(memory_store, subject_owner=SubjectOwner.THIRD_PARTY)

    assert len(active_self) == 1
    assert active_self[0].fact_id == fact_self.fact_id
    assert len(active_tp) == 1
    assert active_tp[0].fact_id == fact_tp.fact_id


def test_unknown_subject_preservation(memory_store):
    # SubjectOwner.UNKNOWN must be preserved without guessing or forced conversion
    fact_unknown = save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.UNKNOWN,
        attribute="unresolved_topic",
        fact_text="主体未確定の話題",
        status=FactStatus.UNCERTAIN,
    )

    fetched = get_current_fact(memory_store, fact_unknown.fact_id)
    assert fetched.subject_owner == SubjectOwner.UNKNOWN


def test_fact_superseding_and_history(memory_store):
    event1 = create_source_event(memory_store, "コーヒーが好き", "user", 1, "2026-12-01T10:00:00Z")
    event2 = create_source_event(memory_store, "紅茶の方が好きになった", "user", 10, "2026-12-08T10:00:00Z")

    fact1 = save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.USER,
        attribute="preferred_drink",
        fact_text="コーヒーが好き",
        status=FactStatus.ACTIVE,
        source_event_id=event1.source_event_id,
        created_at="2026-12-01T10:00:00Z",
    )

    assert get_current_fact(memory_store, fact1.fact_id).status == FactStatus.ACTIVE

    # Save new fact that supersedes fact1
    fact2 = save_current_fact(
        memory_store,
        subject_owner=SubjectOwner.USER,
        attribute="preferred_drink",
        fact_text="紅茶を好む傾向がある",
        status=FactStatus.ACTIVE,
        source_event_id=event2.source_event_id,
        supersedes_fact_id=fact1.fact_id,
        created_at="2026-12-08T10:00:00Z",
    )

    # Old fact1 must now be SUPERSEDED
    old_fact1 = get_current_fact(memory_store, fact1.fact_id)
    assert old_fact1.status == FactStatus.SUPERSEDED

    # Active facts should now only return fact2
    active_user_facts = get_active_facts(memory_store, subject_owner=SubjectOwner.USER)
    assert len(active_user_facts) == 1
    assert active_user_facts[0].fact_id == fact2.fact_id

    # History should contain both fact2 and fact1 ordered by created_at DESC
    history = get_fact_history(memory_store, attribute="preferred_drink", subject_owner=SubjectOwner.USER)
    assert len(history) == 2
    assert history[0].fact_id == fact2.fact_id
    assert history[1].fact_id == fact1.fact_id


def test_unknown_source_event_or_supersedes_id_raises_error(memory_store):
    with pytest.raises(ValueError, match="unknown source_event_id"):
        save_current_fact(
            memory_store,
            subject_owner=SubjectOwner.USER,
            attribute="test",
            fact_text="test text",
            source_event_id="invalid_event_id",
        )

    with pytest.raises(ValueError, match="unknown supersedes_fact_id"):
        save_current_fact(
            memory_store,
            subject_owner=SubjectOwner.USER,
            attribute="test",
            fact_text="test text",
            supersedes_fact_id="invalid_fact_id",
        )


def test_blank_attribute_or_fact_text_raises_error(memory_store):
    with pytest.raises(ValueError, match="attribute must not be blank"):
        save_current_fact(
            memory_store,
            subject_owner=SubjectOwner.USER,
            attribute="",
            fact_text="some text",
        )

    with pytest.raises(ValueError, match="fact_text must not be blank"):
        save_current_fact(
            memory_store,
            subject_owner=SubjectOwner.USER,
            attribute="some_attr",
            fact_text="   ",
        )
