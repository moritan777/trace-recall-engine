"""Unit tests for Phase T1 Temporal Concept Binding and Prototype Recall."""

from __future__ import annotations

from datetime import datetime, timedelta
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from threaded_concept_memory_probe import ThreadedConceptMemoryStore
from trace_recall.temporal_concept import TemporalConceptBinding, TemporalCueGenerator, TemporalConcept
from trace_recall.experience_units import ExperienceExtractionResult, ExtractedExperience, SubjectBinding, SubjectOwner
from trace_recall.experience_save import save_experience_extraction
from trace_recall.extractors.base import ExtractedWord


class TemporalConceptPrototypeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ThreadedConceptMemoryStore(str(Path(self.tmp.name) / "temporal.sqlite"))
        self.binding = TemporalConceptBinding()
        self.cue_gen = TemporalCueGenerator()

    def tearDown(self):
        self.store.conn.close()
        self.tmp.cleanup()

    def test_t1_01_tomorrow(self):
        ref = datetime(2026, 12, 5, 10, 0, 0)
        concepts = self.binding.extract("明日面接がある", ref)
        self.assertEqual(len(concepts), 1)
        self.assertEqual(concepts[0].key, "DATE:2026-12-06")

    def test_t1_02_yesterday(self):
        ref = datetime(2026, 12, 10, 10, 0, 0)
        concepts = self.binding.extract("昨日奥多摩へ行った", ref)
        self.assertEqual(len(concepts), 1)
        self.assertEqual(concepts[0].key, "DATE:2026-12-09")

    def test_t1_03_explicit_date(self):
        ref = datetime(2026, 12, 10, 10, 0, 0)
        concepts = self.binding.extract("12月16日に面接がある", ref)
        self.assertTrue(any(c.key == "DATE:2026-12-16" for c in concepts))

    def test_t1_04_next_week_weekday(self):
        ref = datetime(2026, 12, 5, 10, 0, 0)
        concepts = self.binding.extract("来週水曜日に面接がある", ref)
        self.assertTrue(any(c.key == "DATE:2026-12-09" for c in concepts))

    def test_t1_05_non_temporal(self):
        ref = datetime(2026, 12, 5, 10, 0, 0)
        concepts = self.binding.extract("コーヒーが好き", ref)
        self.assertEqual(len(concepts), 0)

    def test_t1_06_same_day_recall(self):
        ref_save = datetime(2026, 12, 5, 10, 0, 0)
        text = "明日面接がある"
        temporal_concepts = self.binding.extract(text, ref_save)

        words = [ExtractedWord("面接", 1.5)] + [ExtractedWord(c.key, c.weight) for c in temporal_concepts]
        result = ExperienceExtractionResult(text, [
            ExtractedExperience(text, [SubjectBinding(SubjectOwner.USER, 1.0, text)], words)
        ])
        batch = save_experience_extraction(self.store, result, "user", turn_no=1, created_at="2026-12-05T10:00:00")

        ref_recall = datetime(2026, 12, 6, 9, 0, 0)
        cues = self.cue_gen.generate(ref_recall, window_days=7)
        exact_cue = next(c for c in cues if c.key == "DATE:2026-12-06")

        thread_id = batch.threads[0].thread_id
        words_in_thread = [row["word"] for row in self.store.conn.execute(
            "SELECT w.word FROM words w JOIN word_threads wt ON w.word_id = wt.word_id WHERE wt.thread_id = ?",
            (thread_id,)
        ).fetchall()]
        self.assertIn("DATE:2026-12-06", words_in_thread)

    def test_t1_07_out_of_window(self):
        ref_save = datetime(2026, 12, 5, 10, 0, 0)
        text = "1月10日に面接がある"
        concepts = self.binding.extract(text, ref_save)
        self.assertTrue(any("2027-01-10" in c.key for c in concepts))

        cues = self.cue_gen.generate(ref_save, window_days=7)
        self.assertFalse(any("2027-01-10" in c.key for c in cues))

    def test_t1_08_multiple_subjects(self):
        ref = datetime(2026, 12, 10, 10, 0, 0)
        text_user = "私は16日に面接"
        text_other = "田中さんは18日に出張"
        c_user = self.binding.extract(text_user, ref)
        c_other = self.binding.extract(text_other, ref)
        self.assertEqual(c_user[0].key, "DATE:2026-12-16")
        self.assertEqual(c_other[0].key, "DATE:2026-12-18")

    def test_t1_09_correction_revision(self):
        ref1 = datetime(2026, 12, 10, 10, 0, 0)
        text1 = "16日に面接"
        c1 = self.binding.extract(text1, ref1)
        res1 = ExperienceExtractionResult(text1, [
            ExtractedExperience(text1, [SubjectBinding(SubjectOwner.USER, 1.0, text1)], [ExtractedWord("面接", 1.0)] + [ExtractedWord(c1[0].key, 1.0)])
        ])
        b1 = save_experience_extraction(self.store, res1, "user", turn_no=1)

        ref2 = datetime(2026, 12, 13, 10, 0, 0)
        text2 = "面接は20日に延期になった"
        c2 = self.binding.extract(text2, ref2)
        res2 = ExperienceExtractionResult(text2, [
            ExtractedExperience(text2, [SubjectBinding(SubjectOwner.USER, 1.0, text2)], [ExtractedWord("面接", 1.0), ExtractedWord("延期", 1.0)] + [ExtractedWord(c2[0].key, 1.0)])
        ])
        b2 = save_experience_extraction(self.store, res2, "user", turn_no=2)

        all_threads = self.store.conn.execute("SELECT thread_id FROM threads").fetchall()
        self.assertEqual(len(all_threads), 2)

    def test_t1_10_long_duration_months(self):
        ref = datetime(2026, 12, 10, 10, 0, 0)
        text = "2027年1月から6月まで大阪へ出張する"
        concepts = self.binding.extract(text, ref)
        month_keys = [c.key for c in concepts if c.granularity == "MONTH"]
        self.assertEqual(len(month_keys), 6)
        self.assertIn("MONTH:2027-01", month_keys)
        self.assertIn("MONTH:2027-06", month_keys)

    def test_t1_11_repetition_exposure(self):
        thread_id = self.store.create_thread([ExtractedWord("DATE:2026-12-16", 1.0)], "面接")
        self.store.conn.execute(
            "INSERT INTO conversation_exposures(id, word, thread_id, exposed_at, turn_no) VALUES (?, ?, ?, ?, ?)",
            ("exp_1", "DATE:2026-12-16", thread_id, "2026-12-16T10:00:00", 1)
        )
        self.store.conn.commit()
        exposures = self.store.conn.execute("SELECT * FROM conversation_exposures WHERE thread_id = ?", (thread_id,)).fetchall()
        self.assertEqual(len(exposures), 1)

    def test_t1_12_explicit_user_date_cue(self):
        ref = datetime(2026, 12, 10, 10, 0, 0)
        text = "16日は何かあったっけ？"
        concepts = self.binding.extract(text, ref)
        self.assertTrue(any(c.key == "DATE:2026-12-16" for c in concepts))


if __name__ == "__main__":
    unittest.main()
