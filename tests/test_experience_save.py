import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from threaded_concept_memory_probe import ThreadedConceptMemoryStore
from trace_recall.experience_metadata import get_source_event, get_thread_subject_bindings
from trace_recall.experience_save import save_experience_extraction
from trace_recall.experience_units import ExperienceExtractionResult, ExtractedExperience, SubjectBinding, SubjectOwner
from trace_recall.extractors.base import ExtractedWord


class ExperienceSaveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ThreadedConceptMemoryStore(str(Path(self.tmp.name) / "trace.sqlite"))
    def tearDown(self):
        self.store.conn.close(); self.tmp.cleanup()

    def split_result(self):
        source = "私はコーヒーが好きだが、のりこは紅茶が好き"
        return ExperienceExtractionResult(source, [
            ExtractedExperience(
                "私はコーヒーが好き",
                [SubjectBinding(SubjectOwner.USER, 1.0, "私はコーヒーが好き")],
                [ExtractedWord("コーヒー", 1.5), ExtractedWord("好き", 0.8)],
            ),
            ExtractedExperience(
                "のりこは紅茶が好き",
                [SubjectBinding(SubjectOwner.SELF, 1.0, "のりこは紅茶が好き")],
                [ExtractedWord("紅茶", 1.5), ExtractedWord("好き", 0.8)],
            ),
        ])

    def test_one_source_event_creates_two_threads_with_same_turn_and_event(self):
        batch = save_experience_extraction(
            self.store, self.split_result(), "user",
            turn_no=51, created_at="2026-12-02T00:00:00+00:00", source_event_id="event_split",
        )
        self.assertEqual(len(batch.threads), 2)
        self.assertEqual({x.turn_no for x in batch.threads}, {51})
        self.assertEqual({x.source_event_id for x in batch.threads}, {"event_split"})
        self.assertEqual(get_source_event(self.store, "event_split").source_text, self.split_result().source_text)
        loaded = [self.store.get_thread(x.thread_id) for x in batch.threads]
        self.assertEqual([x.source_event_id for x in loaded], ["event_split", "event_split"])
        self.assertEqual([x.created_turn for x in loaded], [51, 51])
        self.assertEqual(
            [[b.owner for b in get_thread_subject_bindings(self.store, x.thread_id)] for x in batch.threads],
            [[SubjectOwner.USER], [SubjectOwner.SELF]],
        )

    def test_missing_turn_advances_authoritative_turn_once_for_all_threads(self):
        before = self.store.get_current_turn_no()
        batch = save_experience_extraction(self.store, self.split_result(), "user")
        self.assertEqual(batch.turn_no, before + 1)
        self.assertEqual(self.store.get_current_turn_no(), before + 1)
        self.assertEqual({self.store.get_thread(x.thread_id).created_turn for x in batch.threads}, {before + 1})

    def test_multiple_subjects_are_saved_on_one_thread(self):
        result = ExperienceExtractionResult(
            "私とのりこは違う映画が好き",
            [ExtractedExperience(
                "私とのりこは違う映画が好き",
                [SubjectBinding(SubjectOwner.USER, .99, "私"), SubjectBinding(SubjectOwner.SELF, .99, "のりこ")],
                [ExtractedWord("映画", 1.5)],
            )],
        )
        batch = save_experience_extraction(self.store, result, "user", turn_no=7)
        bindings = get_thread_subject_bindings(self.store, batch.threads[0].thread_id)
        self.assertEqual([x.owner for x in bindings], [SubjectOwner.USER, SubjectOwner.SELF])

    def test_legacy_create_thread_remains_available(self):
        thread_id = self.store.create_thread([ExtractedWord("既存", 1.0)], "既存経路")
        self.assertTrue(thread_id.startswith("thread_"))


if __name__ == "__main__": unittest.main()
