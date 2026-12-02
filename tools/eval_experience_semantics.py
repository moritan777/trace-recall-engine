from __future__ import annotations
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT/'src'))
from threaded_concept_memory_probe import call_openai_compatible_chat,normalize_llm_base_url
from trace_recall.experience_units import ParticipantContext
from trace_recall.extractors.llm import LLMTraceExtractor
def main():
 p=argparse.ArgumentParser(); p.add_argument('--base-url',default='http://127.0.0.1:8081/v1'); p.add_argument('--model',default='local-model'); p.add_argument('--timeout',type=float,default=120.0); a=p.parse_args()
 fixtures=json.loads((ROOT/'tests'/'fixtures'/'experience_semantics.json').read_text(encoding='utf-8')); ex=LLMTraceExtractor(base_url=a.base_url,model=a.model,timeout_sec=a.timeout,chat_client=call_openai_compatible_chat,normalize_base_url=normalize_llm_base_url); passed=0
 for r in fixtures:
  result=ex.extract_experiences(r['text'],created_by=r['speaker'],participants=ParticipantContext(self_display_name=r['participants']['self'],user_display_name=r['participants']['user']))
  actual=[[s.owner.value for s in u.subjects] for u in result.experiences]; ok=len(result.experiences)==r['expected_units'] and actual==r['expected_subjects']; passed+=int(ok)
  print('='*76); print(f"{r['id']}: {'PASS' if ok else 'REVIEW'}"); print('INPUT:',r['text']); print('EXPECTED:',r['expected_units'],r['expected_subjects']); print('ACTUAL:',len(result.experiences),actual)
  for i,u in enumerate(result.experiences,1): print(f"  UNIT {i}: {u.text}\n    subjects="+', '.join(f'{s.owner.value}:{s.confidence:.2f}:{s.evidence!r}' for s in u.subjects)+"\n    words="+', '.join(f'{w.word}:{w.weight:.2f}' for w in u.words))
 print('='*76); print(f'SUMMARY: {passed}/{len(fixtures)} exact fixture matches'); return 0 if passed==len(fixtures) else 2
if __name__=='__main__': raise SystemExit(main())
