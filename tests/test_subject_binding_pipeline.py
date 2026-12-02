import sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from threaded_concept_memory_probe import ThreadedConceptMemoryStore,ActivationEngine,ActivationGate
from trace_recall.experience_metadata import ensure_experience_metadata_schema,save_thread_subject_bindings
from trace_recall.experience_units import SubjectBinding,SubjectOwner
from trace_recall.extractors.base import ExtractedWord
class SubjectBindingPipelineTests(unittest.TestCase):
 def test_multiple_subjects_survive_thread_activation_gate_group(self):
  with tempfile.TemporaryDirectory() as d:
   store=ThreadedConceptMemoryStore(str(Path(d)/'db.sqlite')); ensure_experience_metadata_schema(store)
   tid=store.create_thread([ExtractedWord('映画',1.4)],'私とのりこは違う映画が好き',created_by='user',turn_no=1)
   save_thread_subject_bindings(store,tid,[SubjectBinding(SubjectOwner.USER,.99,'私'),SubjectBinding(SubjectOwner.SELF,.99,'のりこ')])
   loaded=store.get_thread(tid); self.assertEqual([x.owner for x in loaded.subject_bindings],[SubjectOwner.USER,SubjectOwner.SELF])
   act=ActivationEngine(store).activate([ExtractedWord('映画',1.4)],top_words=20,top_threads=8)
   at=next(x for x in act.activated_threads if x.thread_id==tid); self.assertEqual([x.owner for x in at.subject_bindings],[SubjectOwner.USER,SubjectOwner.SELF])
   gated=ActivationGate(store=store).gate(act); group=next(g for g in gated.threads if tid in g.member_thread_ids)
   self.assertEqual([x.owner for x in group.subject_bindings_by_thread[tid]],[SubjectOwner.USER,SubjectOwner.SELF]); store.conn.close()
 def test_old_schema_without_native_subject_table_uses_empty_bindings(self):
  with tempfile.TemporaryDirectory() as d:
   store=ThreadedConceptMemoryStore(str(Path(d)/'old.sqlite')); tid=store.create_thread([ExtractedWord('既存',1)],'既存')
   self.assertEqual(store.get_thread(tid).subject_bindings,[]); store.conn.close()
if __name__=='__main__': unittest.main()
