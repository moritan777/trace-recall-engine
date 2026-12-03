"""Real-model evaluation: LLM extraction -> temp DB -> recall -> WM -> final answer."""
from __future__ import annotations

import argparse
import tempfile
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from threaded_concept_memory_probe import (
    ActivationEngine,
    ActivationGate,
    ThreadedConceptMemoryStore,
    call_openai_compatible_chat,
    normalize_llm_base_url,
)
from trace_recall.experience_integration import extract_and_save_experiences, recall_experiences
from trace_recall.experience_units import ParticipantContext
from trace_recall.extractors.llm import LLMTraceExtractor
from trace_recall.working_memory_contract import build_working_memory_contract, render_working_memory


def final_answer(base_url: str, model: str, timeout: float, question: str, memory_block: str) -> str:
    system = (
        "あなたはユーザーと親しい会話相手の『のりこ』です。\n"
        "Memory contextにあるsubjectを使って、USERとSELFを混同しないでください。\n"
        "質問された主体に対応する記憶を優先して意味を解釈してください。\n"
        "候補の順位だけを根拠に主体を入れ替えないでください。\n"
        "UNKNOWNは発話者だけから主体を補完しないでください。\n"
        "回答は短く自然な日本語にしてください。内部の記憶システム用語は説明しないでください。"
    )
    user = f"{memory_block}\n\n[USER]\n{question}"
    return call_openai_compatible_chat(
        base_url=base_url,
        api_key="",
        model=model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=0.0,
        max_tokens=128,
        timeout_sec=timeout,
    )


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--base-url", default="http://127.0.0.1:8081/v1")
    p.add_argument("--model", default="local-model")
    p.add_argument("--timeout", type=float, default=120.0)
    args = p.parse_args()

    participants = ParticipantContext(self_display_name="のりこ", user_display_name="雅行")
    extractor = LLMTraceExtractor(
        base_url=args.base_url,
        model=args.model,
        timeout_sec=args.timeout,
        chat_client=call_openai_compatible_chat,
        normalize_base_url=normalize_llm_base_url,
    )

    with tempfile.TemporaryDirectory() as d:
        db_path = Path(d) / "working_memory_answer.sqlite"
        store = ThreadedConceptMemoryStore(str(db_path))
        batch = extract_and_save_experiences(
            store,
            extractor,
            "私はコーヒーが好きだが、のりこは紅茶が好き",
            "user",
            participants=participants,
            source_event_id="event_final_answer_eval",
        )
        print(f"SAVED event={batch.source_event_id} turn={batch.turn_no} threads={len(batch.threads)}")
        for item in batch.threads:
            th = store.get_thread(item.thread_id)
            print(f"  {th.thread_id} subject={[b.owner.value for b in th.subject_bindings]} source={th.source_text!r}")

        engine = ActivationEngine(store)
        gate = ActivationGate(store=store)
        cases = [
            ("USER", "私が好きな飲み物って何だった？", "コーヒー"),
            ("SELF", "のりこが好きな飲み物って何だった？", "紅茶"),
        ]
        passed = 0
        for label, question, expected in cases:
            recall = recall_experiences(
                store, extractor, engine, gate, question, "user", participants=participants
            )
            contract = build_working_memory_contract(
                store, question, recall.query_extraction, recall.gated
            )
            block = render_working_memory(contract)
            answer = final_answer(args.base_url, args.model, args.timeout, question, block)
            ok = expected in answer
            passed += int(ok)
            print("=" * 78)
            print(f"CASE {label}: {'PASS' if ok else 'REVIEW'}")
            print("QUESTION:", question)
            print("QUERY SUBJECTS:", [b.owner.value for b in contract.query.subjects])
            print("WORKING MEMORY:")
            print(block)
            print("FINAL ANSWER:", answer)
            print("EXPECTED KEYWORD:", expected)

        print("=" * 78)
        print(f"SUMMARY: {passed}/{len(cases)} final answers matched expected subject")
        store.conn.close()
        return 0 if passed == len(cases) else 2


if __name__ == "__main__":
    raise SystemExit(main())
