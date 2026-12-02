import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from threaded_concept_memory_probe import ThreadedConceptMemoryStore
from trace_recall.experience_metadata import (
    create_source_event, ensure_experience_metadata_schema, get_source_event,
    get_thread_source_event_id, get_thread_subject_bindings,
    link_thread_to_source_event, save_thread_subject_bindings,
)
from trace_recall.experience_units import SubjectBinding, SubjectOwner
from trace_recall.extractors.base import ExtractedWord

class ExperienceMetadataTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ThreadedConceptMemoryStore(str(Path(self.tmp.name) / "trace.sqlite"))
    def tearDown(self):
        self.store.conn.close(); self.tmp.cleanup()
    def test_schema_is_opt_in_and_idempotent(self):
        self.assertNotIn("source_event_id", {r["name"] for r in self.store.conn.execute("PRAGMA table_info(threads)")})
        ensure_experience_metadata_schema(self.store); ensure_experience_metadata_schema(self.store)
        self.assertIn("source_event_id", {r["name"] for r in self.store.conn.execute("PRAGMA table_info(threads)")})
        tables={r["name"] for r in self.store.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"source_events","thread_subject_bindings"} <= tables)
    def test_source_event_thread_link_and_multiple_subjects_round_trip(self):
        ensure_experience_metadata_schema(self.store)
        event=create_source_event(self.store,"私はコーヒーが好きだが、のりこは紅茶が好き","user",51,"2026-12-02T00:00:00",source_event_id="event_test")
        thread_id=self.store.create_thread([ExtractedWord("映画",1.0)],"私とのりこは違う映画が好き",created_by="user",turn_no=51)
        link_thread_to_source_event(self.store,thread_id,event.source_event_id)
        save_thread_subject_bindings(self.store,thread_id,[SubjectBinding(SubjectOwner.USER,.99,"私"),SubjectBinding(SubjectOwner.SELF,.99,"のりこ")])
        self.assertEqual(get_thread_source_event_id(self.store,thread_id),"event_test")
        self.assertEqual(get_source_event(self.store,"event_test").turn_no,51)
        self.assertEqual([x.owner for x in get_thread_subject_bindings(self.store,thread_id)],[SubjectOwner.USER,SubjectOwner.SELF])
    def test_existing_thread_without_native_metadata_remains_unlinked(self):
        thread_id=self.store.create_thread([ExtractedWord("既存",1.0)],"既存発話")
        ensure_experience_metadata_schema(self.store)
        self.assertIsNone(get_thread_source_event_id(self.store,thread_id))
        self.assertEqual(get_thread_subject_bindings(self.store,thread_id),[])
if __name__ == "__main__": unittest.main()
