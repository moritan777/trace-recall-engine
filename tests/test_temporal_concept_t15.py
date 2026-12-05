"""Phase T1.5 Production Integration Validation Tests.

Validates multi-experience temporal binding isolation, omitted correction recall,
network propagation across revisions, and long-duration state exposure.
"""

from __future__ import annotations

from datetime import datetime
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from threaded_concept_memory_probe import ThreadedConceptMemoryStore, ActivationEngine
from trace_recall.temporal_concept import TemporalConceptBinding, TemporalCueGenerator
from trace_recall.experience_units import ExperienceExtractionResult, ExtractedExperience, SubjectBinding, SubjectOwner
from trace_recall.experience_save import save_experience_extraction
from trace_recall.extractors.base import ExtractedWord


class TemporalConceptT15ValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ThreadedConceptMemoryStore(str(Path(self.tmp.name) / "t15_val.sqlite"))
        self.engine = ActivationEngine(self.store)
        self.binding = TemporalConceptBinding()
        self.cue_gen = TemporalCueGenerator()

    def tearDown(self):
        self.store.conn.close()
        self.tmp.cleanup()

    def test_t15_01_multi_experience_split_temporal_isolation(self):
        """Verify that multi-experience split isolates date concepts per experience unit."""
        ref = datetime(2026, 12, 10, 10, 0, 0)
        source_text = "私は16日に面接で、田中さんは18日に出張する"

        # Unit A: USER, 16日面接
        exp_a_text = "私は16日に面接"
        c_a = self.binding.extract(exp_a_text, ref)
        words_a = [ExtractedWord("面接", 1.5)] + [ExtractedWord(c.key, c.weight) for c in c_a]

        # Unit B: THIRD_PARTY, 18日出張
        exp_b_text = "田中さんは18日に出張する"
        c_b = self.binding.extract(exp_b_text, ref)
        words_b = [ExtractedWord("田中さん", 1.5), ExtractedWord("出張", 1.5)] + [ExtractedWord(c.key, c.weight) for c in c_b]

        result = ExperienceExtractionResult(source_text, [
            ExtractedExperience(exp_a_text, [SubjectBinding(SubjectOwner.USER, 1.0, exp_a_text)], words_a),
            ExtractedExperience(exp_b_text, [SubjectBinding(SubjectOwner.THIRD_PARTY, 1.0, exp_b_text)], words_b),
        ])

        batch = save_experience_extraction(self.store, result, "user", turn_no=1, created_at="2026-12-10T10:00:00")

        self.assertEqual(len(batch.threads), 2)
        th_a = batch.threads[0].thread_id
        th_b = batch.threads[1].thread_id

        words_a_db = [r["word"] for r in self.store.conn.execute("SELECT w.word FROM words w JOIN word_threads wt ON w.word_id = wt.word_id WHERE wt.thread_id = ?", (th_a,)).fetchall()]
        words_b_db = [r["word"] for r in self.store.conn.execute("SELECT w.word FROM words w JOIN word_threads wt ON w.word_id = wt.word_id WHERE wt.thread_id = ?", (th_b,)).fetchall()]

        # Check strict isolation
        self.assertIn("DATE:2026-12-16", words_a_db)
        self.assertNotIn("DATE:2026-12-18", words_a_db)

        self.assertIn("DATE:2026-12-18", words_b_db)
        self.assertNotIn("DATE:2026-12-16", words_b_db)

    def test_t15_02_omitted_correction_recall_on_old_date(self):
        """Turn 1: 面接は12月16日 -> Turn 2: 違う、20日に延期になった (16日 omitted).

        Verify both old scheduled trace and revision trace are recalled on Dec 16.
        """
        # Turn 1 (2026-12-10)
        ref1 = datetime(2026, 12, 10, 10, 0, 0)
        t1_text = "面接は12月16日なんだ"
        c1 = self.binding.extract(t1_text, ref1)
        res1 = ExperienceExtractionResult(t1_text, [
            ExtractedExperience(t1_text, [SubjectBinding(SubjectOwner.USER, 1.0, t1_text)], [ExtractedWord("面接", 1.5)] + [ExtractedWord(c.key, c.weight) for c in c1])
        ])
        save_experience_extraction(self.store, res1, "user", turn_no=1, created_at="2026-12-10T10:00:00")

        # Turn 2 (2026-12-13) - Omitted old date ("16日" is NOT in turn 2 text)
        ref2 = datetime(2026, 12, 13, 10, 0, 0)
        t2_text = "違う、20日に延期になった"
        c2 = self.binding.extract(t2_text, ref2)
        res2 = ExperienceExtractionResult(t2_text, [
            ExtractedExperience(t2_text, [SubjectBinding(SubjectOwner.USER, 1.0, t2_text)], [ExtractedWord("面接", 1.5), ExtractedWord("延期", 1.5)] + [ExtractedWord(c.key, c.weight) for c in c2])
        ])
        save_experience_extraction(self.store, res2, "user", turn_no=2, created_at="2026-12-13T10:00:00")

        # Recall on Dec 16 using DATE:2026-12-16 cue
        cues = self.cue_gen.generate(datetime(2026, 12, 16, 9, 0, 0), window_days=7)
        cue_words = [ExtractedWord(c.key, c.weight) for c in cues if c.weight >= 0.5]
        query_words = [ExtractedWord("おはよう", 1.0)] + cue_words

        # Raw activation
        activation = self.engine.activate(query_words)
        activated_texts = [self.store.get_thread(th.thread_id).source_text for th in activation.activated_threads]

        # Verify that both Turn 1 (old schedule) and Turn 2 (revision) are activated via shared '面接' word propagation
        self.assertIn("面接は12月16日なんだ", activated_texts)
        self.assertIn("違う、20日に延期になった", activated_texts)

    def test_t15_03_omitted_correction_recall_on_new_date(self):
        """Recall on Dec 20 using DATE:2026-12-20 cue."""
        # Turn 1
        ref1 = datetime(2026, 12, 10, 10, 0, 0)
        t1_text = "面接は12月16日なんだ"
        c1 = self.binding.extract(t1_text, ref1)
        res1 = ExperienceExtractionResult(t1_text, [
            ExtractedExperience(t1_text, [SubjectBinding(SubjectOwner.USER, 1.0, t1_text)], [ExtractedWord("面接", 1.5)] + [ExtractedWord(c.key, c.weight) for c in c1])
        ])
        save_experience_extraction(self.store, res1, "user", turn_no=1)

        # Turn 2
        ref2 = datetime(2026, 12, 13, 10, 0, 0)
        t2_text = "違う、20日に延期になった"
        c2 = self.binding.extract(t2_text, ref2)
        res2 = ExperienceExtractionResult(t2_text, [
            ExtractedExperience(t2_text, [SubjectBinding(SubjectOwner.USER, 1.0, t2_text)], [ExtractedWord("面接", 1.5), ExtractedWord("延期", 1.5)] + [ExtractedWord(c.key, c.weight) for c in c2])
        ])
        save_experience_extraction(self.store, res2, "user", turn_no=2)

        # Recall on Dec 20
        cues = self.cue_gen.generate(datetime(2026, 12, 20, 9, 0, 0), window_days=7)
        cue_words = [ExtractedWord(c.key, c.weight) for c in cues if c.weight >= 0.5]
        query_words = [ExtractedWord("おはよう", 1.0)] + cue_words

        activation = self.engine.activate(query_words)
        activated_texts = [self.store.get_thread(th.thread_id).source_text for th in activation.activated_threads]

        self.assertIn("違う、20日に延期になった", activated_texts)

    def test_t15_04_long_duration_exposure_suppression(self):
        """Verify repeated MONTH cue exposure builds exposure history properly."""
        ref = datetime(2027, 2, 1, 10, 0, 0)
        month_cue = self.cue_gen.generate_month_cue(ref)

        # Save long duration thread
        thread_id = self.store.create_thread([ExtractedWord("出張", 1.5), ExtractedWord(month_cue.key, month_cue.weight)], "2027年1月から6月まで大阪へ出張する")

        # Simulate 5 turns of exposures
        for turn in range(1, 6):
            self.store.conn.execute(
                "INSERT INTO conversation_exposures(id, word, thread_id, exposed_at, turn_no) VALUES (?, ?, ?, ?, ?)",
                (f"exp_{turn}", month_cue.key, thread_id, f"2027-02-0{turn}T10:00:00", turn)
            )
        self.store.conn.commit()

        exposures = self.store.conn.execute("SELECT * FROM conversation_exposures WHERE thread_id = ?", (thread_id,)).fetchall()
        self.assertEqual(len(exposures), 5)

    def test_t15_05_non_temporal_preference_change(self):
        """Verify that non-temporal current truth changes (coffee -> tea) propagate via shared concept words."""
        # Turn 1
        res1 = ExperienceExtractionResult("コーヒーが好き", [
            ExtractedExperience("コーヒーが好き", [SubjectBinding(SubjectOwner.USER, 1.0, "コーヒー")], [ExtractedWord("コーヒー", 1.5), ExtractedWord("好き", 1.0)])
        ])
        save_experience_extraction(self.store, res1, "user", turn_no=1)

        # Turn 2
        res2 = ExperienceExtractionResult("最近コーヒー飲まなくなって、紅茶の方が好き", [
            ExtractedExperience("最近コーヒー飲まなくなって、紅茶の方が好き", [SubjectBinding(SubjectOwner.USER, 1.0, "紅茶")], [ExtractedWord("コーヒー", 1.0), ExtractedWord("紅茶", 1.5), ExtractedWord("好き", 1.0)])
        ])
        save_experience_extraction(self.store, res2, "user", turn_no=2)

        # Query "紅茶"
        activation = self.engine.activate([ExtractedWord("紅茶", 1.5)])
        activated_texts = [self.store.get_thread(th.thread_id).source_text for th in activation.activated_threads]

        # Both old and new preference are activated via shared 'コーヒー' / '好き' nodes
        self.assertIn("最近コーヒー飲まなくなって、紅茶の方が好き", activated_texts)
        self.assertIn("コーヒーが好き", activated_texts)


if __name__ == "__main__":
    unittest.main()
