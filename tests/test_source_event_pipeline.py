import sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from threaded_concept_memory_probe import ThreadedConceptMemoryStore,ActivationEngine,ActivationGate
from trace_recall.experience_metadata import ensure_experience_metadata_schema,create_source_event,link_thread_to_source_event
from trace_recall.extractors.base import ExtractedWord
class SourceEventPipelineTests(unittest.TestCase):
 def test_source_event_id_survives_thread_activation_gate_group(self):
  with tempfile.TemporaryDirectory() as d:
   store=ThreadedConceptMemoryStore(str(Path(d)/'trace.sqlite')); ensure_experience_metadata_schema(store)
   ev=create_source_event(store,'月へ行きたい','user',1,'2026-12-02T00:00:00',source_event_id='event_pipeline')
   tid=store.create_thread([ExtractedWord('月',1.4)],'月へ行きたい',created_by='user',turn_no=1); link_thread_to_source_event(store,tid,ev.source_event_id)
   loaded=store.get_thread(tid); self.assertEqual(loaded.source_event_id,'event_pipeline')
   activation=ActivationEngine(store).activate([ExtractedWord('月',1.4)],top_words=20,top_threads=8)
   activated=next(x for x in activation.activated_threads if x.thread_id==tid); self.assertEqual(activated.source_event_id,'event_pipeline')
   gated=ActivationGate(store=store).gate(activation)
   matching=[g for g in gated.threads if tid in g.member_thread_ids]; self.assertTrue(matching); self.assertIn('event_pipeline',matching[0].source_event_ids)
   store.conn.close()
 def test_old_schema_without_s3a_column_still_reads_thread(self):
  with tempfile.TemporaryDirectory() as d:
   store=ThreadedConceptMemoryStore(str(Path(d)/'old.sqlite'))
   tid=store.create_thread([ExtractedWord('既存',1.0)],'既存発話')
   self.assertIsNone(store.get_thread(tid).source_event_id)
   store.conn.close()
if __name__=='__main__': unittest.main()
