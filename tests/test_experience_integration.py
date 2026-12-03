import sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from threaded_concept_memory_probe import ThreadedConceptMemoryStore,ActivationEngine,ActivationGate
from trace_recall.experience_integration import extract_and_save_experiences,recall_experiences
from trace_recall.experience_units import ExperienceExtractionResult,ExtractedExperience,ParticipantContext,SubjectBinding,SubjectOwner
from trace_recall.extractors.base import ExtractedWord

class FakeExtractor:
 def extract_experiences(self,text,created_by,participants=None,context=None):
  if 'コーヒーが好きだが' in text:
   return ExperienceExtractionResult(text,[
    ExtractedExperience('私はコーヒーが好き',[SubjectBinding(SubjectOwner.USER,1,'私はコーヒーが好き')],[ExtractedWord('コーヒー',1.5),ExtractedWord('好き',.8)]),
    ExtractedExperience('のりこは紅茶が好き',[SubjectBinding(SubjectOwner.SELF,1,'のりこは紅茶が好き')],[ExtractedWord('紅茶',1.5),ExtractedWord('好き',.8)])])
  if '私が好きな飲み物' in text:
   return ExperienceExtractionResult(text,[ExtractedExperience(text,[SubjectBinding(SubjectOwner.USER,.99,'私')],[ExtractedWord('コーヒー',1.5),ExtractedWord('飲み物',1.0)])])
  return ExperienceExtractionResult(text,[ExtractedExperience(text,[SubjectBinding(SubjectOwner.SELF,.99,'のりこ')],[ExtractedWord('紅茶',1.5),ExtractedWord('飲み物',1.0)])])

class ExperienceIntegrationTests(unittest.TestCase):
 def test_extract_save_and_independent_recall_preserve_native_metadata(self):
  with tempfile.TemporaryDirectory() as d:
   store=ThreadedConceptMemoryStore(str(Path(d)/'db.sqlite')); ex=FakeExtractor(); participants=ParticipantContext('のりこ','雅行')
   batch=extract_and_save_experiences(store,ex,'私はコーヒーが好きだが、のりこは紅茶が好き','user',participants=participants,turn_no=51,source_event_id='event_drinks')
   self.assertEqual(len(batch.threads),2)
   engine=ActivationEngine(store); gate=ActivationGate(store=store)
   user=recall_experiences(store,ex,engine,gate,'私が好きな飲み物って何だった？','user',participants=participants)
   self.assertTrue(any('event_drinks' in g.source_event_ids for g in user.gated.threads))
   user_subjects=[b.owner for g in user.gated.threads for vals in g.subject_bindings_by_thread.values() for b in vals]
   self.assertIn(SubjectOwner.USER,user_subjects)
   self_=recall_experiences(store,ex,engine,gate,'のりこが好きな飲み物って何だった？','user',participants=participants)
   self_subjects=[b.owner for g in self_.gated.threads for vals in g.subject_bindings_by_thread.values() for b in vals]
   self.assertIn(SubjectOwner.SELF,self_subjects)
   store.conn.close()
if __name__=='__main__': unittest.main()
