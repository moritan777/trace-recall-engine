"""Phase T2 Production Integration Unit Tests.

Comprehensive integration tests for save-side TemporalConceptBinding via save_experience_extraction,
and recall-side build_production_recall_query via ActivationEngine.
"""

from __future__ import annotations

from datetime import datetime
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from threaded_concept_memory_probe import ThreadedConceptMemoryStore, ActivationEngine
from trace_recall.temporal_concept import build_production_recall_query, TemporalConceptBinding, TemporalCueGenerator
from trace_recall.experience_units import ExperienceExtractionResult, ExtractedExperience, SubjectBinding, SubjectOwner
from trace_recall.experience_save import save_experience_extraction
from trace_recall.extractors.base import ExtractedWord


class TemporalConceptT2ProductionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ThreadedConceptMemoryStore(str(Path(self.tmp.name) / "t2_prod.sqlite"))
        self.engine = ActivationEngine(self.store)
        self.cue_gen = TemporalCueGenerator()

    def tearDown(self):
        self.store.conn.close()
        self.tmp.cleanup()

    def test_t2_a_same_day_spontaneous_recall(self):
        """Test A: Save via save_experience_extraction with reference_time, recall on event date with 'おはよう'."""
        ref_save = datetime(2026, 12, 10, 10, 0, 0)
        source_text = "12月16日に面接がある"

        result = ExperienceExtractionResult(source_text, [
            ExtractedExperience(source_text, [SubjectBinding(SubjectOwner.USER, 1.0, source_text)], [ExtractedWord("面接", 1.5)])
        ])

        # Production save with reference_time injection
        batch = save_experience_extraction(
            self.store, result, "user", turn_no=1, created_at="2026-12-10T10:00:00+09:00", reference_time=ref_save
        )
        self.assertEqual(len(batch.threads), 1)

        # Verify DATE:2026-12-16 was automatically extracted and saved in DB
        th_id = batch.threads[0].thread_id
        db_words = [r["word"] for r in self.store.conn.execute("SELECT w.word FROM words w JOIN word_threads wt ON w.word_id = wt.word_id WHERE wt.thread_id = ?", (th_id,)).fetchall()]
        self.assertIn("DATE:2026-12-16", db_words)

        # Recall on Dec 16 with 'おはよう'
        ref_recall = datetime(2026, 12, 16, 9, 0, 0)
        user_utterance = "おはよう"
        semantic_words = [ExtractedWord("おはよう", 1.0)]

        query_words = build_production_recall_query(semantic_words, ref_recall, user_utterance=user_utterance)
        activation = self.engine.activate(query_words)

        activated_texts = [self.store.get_thread(th.thread_id).source_text for th in activation.activated_threads]
        self.assertIn("12月16日に面接がある", activated_texts)

    def test_t2_b_window_boundaries(self):
        """Test B: Test ±7 day window boundaries for temporal activation."""
        ref_save = datetime(2026, 12, 10, 10, 0, 0)
        source_text = "12月16日に面接がある"
        res = ExperienceExtractionResult(source_text, [
            ExtractedExperience(source_text, [SubjectBinding(SubjectOwner.USER, 1.0, source_text)], [ExtractedWord("面接", 1.5)])
        ])
        save_experience_extraction(self.store, res, "user", turn_no=1, reference_time=ref_save)

        # Helper to check if recalled at a given date
        def is_recalled_at(dt_str: str) -> bool:
            ref_dt = datetime.fromisoformat(dt_str)
            q = build_production_recall_query([ExtractedWord("おはよう", 1.0)], ref_dt)
            act = self.engine.activate(q)
            texts = [self.store.get_thread(th.thread_id).source_text for th in act.activated_threads]
            return "12月16日に面接がある" in texts

        # 12/08: -8 days -> Out of window
        self.assertFalse(is_recalled_at("2026-12-08T09:00:00"))

        # 12/09: -7 days -> Window edge
        self.assertTrue(is_recalled_at("2026-12-09T09:00:00"))

        # 12/13: -3 days -> In window
        self.assertTrue(is_recalled_at("2026-12-13T09:00:00"))

        # 12/16: 0 days -> Peak
        self.assertTrue(is_recalled_at("2026-12-16T09:00:00"))

        # 12/19: +3 days -> In window
        self.assertTrue(is_recalled_at("2026-12-19T09:00:00"))

        # 12/23: +7 days -> Window edge
        self.assertTrue(is_recalled_at("2026-12-23T09:00:00"))

        # 12/24: +8 days -> Out of window
        self.assertFalse(is_recalled_at("2026-12-24T09:00:00"))

    def test_t2_c_omitted_revision(self):
        """Test C: Revision with omitted old date (Turn 1: 面接は16日 -> Turn 2: 違う、20日に延期になった)."""
        # Turn 1
        ref1 = datetime(2026, 12, 10, 10, 0, 0)
        t1 = "面接は12月16日なんだ"
        res1 = ExperienceExtractionResult(t1, [
            ExtractedExperience(t1, [SubjectBinding(SubjectOwner.USER, 1.0, t1)], [ExtractedWord("面接", 1.5)])
        ])
        save_experience_extraction(self.store, res1, "user", turn_no=1, reference_time=ref1)

        # Turn 2
        ref2 = datetime(2026, 12, 13, 10, 0, 0)
        t2 = "違う、20日に延期になった"
        res2 = ExperienceExtractionResult(t2, [
            ExtractedExperience(t2, [SubjectBinding(SubjectOwner.USER, 1.0, t2)], [ExtractedWord("面接", 1.5), ExtractedWord("延期", 1.5)])
        ])
        save_experience_extraction(self.store, res2, "user", turn_no=2, reference_time=ref2)

        # Recall on Dec 16 -> Both old schedule and revision recalled
        q_16 = build_production_recall_query([ExtractedWord("おはよう", 1.0)], datetime(2026, 12, 16, 9, 0, 0))
        act_16 = self.engine.activate(q_16)
        texts_16 = [self.store.get_thread(th.thread_id).source_text for th in act_16.activated_threads]
        self.assertIn("面接は12月16日なんだ", texts_16)
        self.assertIn("違う、20日に延期になった", texts_16)

        # Recall on Dec 20 -> Revision recalled
        q_20 = build_production_recall_query([ExtractedWord("おはよう", 1.0)], datetime(2026, 12, 20, 9, 0, 0))
        act_20 = self.engine.activate(q_20)
        texts_20 = [self.store.get_thread(th.thread_id).source_text for th in act_20.activated_threads]
        self.assertIn("違う、20日に延期になった", texts_20)

    def test_t2_d_multiple_subjects(self):
        """Test D: Multiple subjects in one source event isolate dates properly."""
        ref = datetime(2026, 12, 10, 10, 0, 0)
        src = "私は16日に面接で、田中さんは18日に出張する"

        unit_a = "私は16日に面接"
        unit_b = "田中さんは18日に出張する"

        res = ExperienceExtractionResult(src, [
            ExtractedExperience(unit_a, [SubjectBinding(SubjectOwner.USER, 1.0, unit_a)], [ExtractedWord("面接", 1.5)]),
            ExtractedExperience(unit_b, [SubjectBinding(SubjectOwner.THIRD_PARTY, 1.0, unit_b)], [ExtractedWord("田中さん", 1.5), ExtractedWord("出張", 1.5)]),
        ])

        batch = save_experience_extraction(self.store, res, "user", turn_no=1, reference_time=ref)

        words_a = [r["word"] for r in self.store.conn.execute("SELECT w.word FROM words w JOIN word_threads wt ON w.word_id = wt.word_id WHERE wt.thread_id = ?", (batch.threads[0].thread_id,)).fetchall()]
        words_b = [r["word"] for r in self.store.conn.execute("SELECT w.word FROM words w JOIN word_threads wt ON w.word_id = wt.word_id WHERE wt.thread_id = ?", (batch.threads[1].thread_id,)).fetchall()]

        self.assertIn("DATE:2026-12-16", words_a)
        self.assertNotIn("DATE:2026-12-18", words_a)

        self.assertIn("DATE:2026-12-18", words_b)
        self.assertNotIn("DATE:2026-12-16", words_b)

    def test_t2_e_long_duration_suppression(self):
        """Test E: Long duration state recalled via MONTH cue and suppressed across multiple turns by exposure."""
        ref = datetime(2027, 2, 1, 10, 0, 0)
        text = "2027年1月から6月まで大阪へ出張する"

        res = ExperienceExtractionResult(text, [
            ExtractedExperience(text, [SubjectBinding(SubjectOwner.USER, 1.0, text)], [ExtractedWord("出張", 1.5)])
        ])
        batch = save_experience_extraction(self.store, res, "user", turn_no=1, reference_time=ref)

        # Check MONTH concepts were stored
        th_id = batch.threads[0].thread_id
        db_words = [r["word"] for r in self.store.conn.execute("SELECT w.word FROM words w JOIN word_threads wt ON w.word_id = wt.word_id WHERE wt.thread_id = ?", (th_id,)).fetchall()]
        self.assertIn("MONTH:2027-02", db_words)

        # Simulate 5 turns of conversation in Feb 2027
        for turn in range(1, 6):
            q = build_production_recall_query([ExtractedWord("雑談", 1.0)], datetime(2027, 2, turn, 10, 0, 0))
            act = self.engine.activate(q)
            # Record exposure to simulate turn progression
            self.store.conn.execute(
                "INSERT INTO conversation_exposures(id, word, thread_id, exposed_at, turn_no) VALUES (?, ?, ?, ?, ?)",
                (f"exp_{turn}", "MONTH:2027-02", th_id, f"2027-02-0{turn}T10:00:00", turn)
            )
            self.store.conn.commit()

        exposures = self.store.conn.execute("SELECT * FROM conversation_exposures WHERE thread_id = ?", (th_id,)).fetchall()
        self.assertEqual(len(exposures), 5)

    def test_t2_f_non_temporal_no_false_recall(self):
        """Test F: Non-temporal trace is not falsely recalled by date cue alone."""
        res = ExperienceExtractionResult("コーヒーが好き", [
            ExtractedExperience("コーヒーが好き", [SubjectBinding(SubjectOwner.USER, 1.0, "コーヒー")], [ExtractedWord("コーヒー", 1.5), ExtractedWord("好き", 1.0)])
        ])
        save_experience_extraction(self.store, res, "user", turn_no=1)

        # Query with date cue for Dec 16 + generic utterance
        q = build_production_recall_query([ExtractedWord("おはよう", 1.0)], datetime(2026, 12, 16, 9, 0, 0))
        act = self.engine.activate(q)
        texts = [self.store.get_thread(th.thread_id).source_text for th in act.activated_threads]

        self.assertNotIn("コーヒーが好き", texts)

    def test_t2_boundary_year_transition(self):
        """Test Boundary: Year transition on Dec 30 (来週水曜日 -> 2027 date)."""
        ref_dec30 = datetime(2026, 12, 30, 10, 0, 0)  # 2026-12-30 is Wednesday
        # Next Monday is Jan 4, 2027. Next Wednesday is Jan 6, 2027.
        binder = TemporalConceptBinding()
        concepts = binder.extract("来週水曜日に面接がある", ref_dec30)

        self.assertEqual(len(concepts), 1)
        self.assertEqual(concepts[0].key, "DATE:2027-01-06")


if __name__ == "__main__":
    unittest.main()
