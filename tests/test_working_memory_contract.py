import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from threaded_concept_memory_probe import ThreadedConceptMemoryStore,ActivationEngine,ActivationGate
from trace_recall.experience_metadata import ensure_experience_metadata_schema
from trace_recall.experience_save import save_experience_extraction
from trace_recall.experience_units import ExperienceExtractionResult,ExtractedExperience,SubjectBinding,SubjectOwner
from trace_recall.extractors.base import ExtractedWord
from trace_recall.working_memory_contract import build_working_memory_contract,render_working_memory

class WorkingMemoryContractTests(unittest.TestCase):
 def test_query_and_recalled_subjects_remain_distinct(self):
  with tempfile.TemporaryDirectory() as d:
   store=ThreadedConceptMemoryStore(str(Path(d)/'db.sqlite')); ensure_experience_metadata_schema(store)
   saved=ExperienceExtractionResult('私はコーヒーが好きだが、のりこは紅茶が好き',[
    ExtractedExperience('私はコーヒーが好き',[SubjectBinding(SubjectOwner.USER,1,'私')],[ExtractedWord('コーヒー',1.5),ExtractedWord('好き',.8)]),
    ExtractedExperience('のりこは紅茶が好き',[SubjectBinding(SubjectOwner.SELF,1,'のりこ')],[ExtractedWord('紅茶',1.5),ExtractedWord('好き',.8)])])
   save_experience_extraction(store,saved,'user',turn_no=1,source_event_id='event_drinks')
   query=ExperienceExtractionResult('私が好きな飲み物って何だった？',[ExtractedExperience('私が好きな飲み物って何だった？',[SubjectBinding(SubjectOwner.USER,.99,'私')],[ExtractedWord('好き',1.0)])])
   act=ActivationEngine(store).activate([ExtractedWord('好き',1.0)],top_words=20,top_threads=8); gated=ActivationGate(store=store).gate(act)
   contract=build_working_memory_contract(store,query.source_text,query,gated)
   self.assertEqual([x.owner for x in contract.query.subjects],[SubjectOwner.USER])
   owners={b.owner for e in contract.recalled_experiences for b in e.subjects}; self.assertEqual(owners,{SubjectOwner.USER,SubjectOwner.SELF})
   text=render_working_memory(contract)
   self.assertIn('Question subject: USER',text); self.assertIn('subject: SELF',text); self.assertIn('subject: USER',text)
   self.assertIn('recorded speaker: user',text); self.assertNotIn('source_event_id',text)
   store.conn.close()
 def test_empty_recall_is_explicit(self):
  q=ExperienceExtractionResult('質問',[ExtractedExperience('質問',[SubjectBinding(SubjectOwner.UNKNOWN,0,None)],[ExtractedWord('質問',1)])])
  class G: threads=[]
  with tempfile.TemporaryDirectory() as d:
   store=ThreadedConceptMemoryStore(str(Path(d)/'db.sqlite'))
   text=render_working_memory(build_working_memory_contract(store,'質問',q,G()))
   self.assertIn('Question subject: UNKNOWN',text); self.assertIn('- none',text); store.conn.close()
if __name__=='__main__': unittest.main()
