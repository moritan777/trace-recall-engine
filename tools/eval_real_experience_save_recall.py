"""Read/write integration evaluation against a temporary SQLite database only."""
from __future__ import annotations
import argparse,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT/'src'))
from threaded_concept_memory_probe import ThreadedConceptMemoryStore,ActivationEngine,ActivationGate,call_openai_compatible_chat,normalize_llm_base_url
from trace_recall.experience_integration import extract_and_save_experiences,recall_experiences
from trace_recall.experience_units import ParticipantContext
from trace_recall.extractors.llm import LLMTraceExtractor

def main():
 p=argparse.ArgumentParser(); p.add_argument('--base-url',default='http://127.0.0.1:8081/v1'); p.add_argument('--model',default='local-model'); p.add_argument('--timeout',type=float,default=120); a=p.parse_args()
 participants=ParticipantContext('のりこ','雅行')
 extractor=LLMTraceExtractor(base_url=a.base_url,model=a.model,timeout_sec=a.timeout,chat_client=call_openai_compatible_chat,normalize_base_url=normalize_llm_base_url)
 with tempfile.TemporaryDirectory() as d:
  db=Path(d)/'integration.sqlite'; store=ThreadedConceptMemoryStore(str(db))
  batch=extract_and_save_experiences(store,extractor,'私はコーヒーが好きだが、のりこは紅茶が好き','user',participants=participants,source_event_id='event_real_integration')
  print('SAVED EVENT:',batch.source_event_id,'TURN:',batch.turn_no,'THREADS:',len(batch.threads))
  for item in batch.threads:
   th=store.get_thread(item.thread_id); print(' ',th.thread_id,th.source_text,th.source_event_id,[b.owner.value for b in th.subject_bindings],th.words)
  engine=ActivationEngine(store); gate=ActivationGate(store=store)
  for query in ('私が好きな飲み物って何だった？','のりこが好きな飲み物って何だった？'):
   result=recall_experiences(store,extractor,engine,gate,query,'user',participants=participants)
   print('\nQUERY:',query)
   print('QUERY WORDS:',[(w.word,w.weight) for w in result.activation.input_words])
   for group in result.gated.threads:
    print(' GROUP:',group.representative_thread_id,'events=',group.source_event_ids,'subjects=',{k:[b.owner.value for b in v] for k,v in group.subject_bindings_by_thread.items()},'sources=',group.source_texts)
  store.conn.close()
 return 0
if __name__=='__main__': raise SystemExit(main())
