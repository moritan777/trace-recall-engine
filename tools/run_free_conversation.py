#!/usr/bin/env python3
"""Autonomous free-conversation harness for Trace Recall Engine.

The user-simulator LLM receives the natural dialogue only. Trace Recall Engine
is exercised through its existing `chat` command, one turn per subprocess,
using the same SQLite DB across turns. No Trace Recall core code is modified.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.request
import os
from datetime import datetime, timezone
from pathlib import Path


USER_SIMULATOR_SYSTEM = """あなたは長期間チャットしている普通のユーザーです。
目的は相手の記憶力をテストすることではなく、自然な会話そのものを続けることです。

ルール:
- 相手の直前の返答を読み、それに自然に反応して次の発話を1つだけ返す。
- 日常の出来事、予定、好み、人間関係、最近考えたことなどを自然に話してよい。
- 過去の話題へ戻るのは、普通の会話として自然な場合だけにする。
- ときどき予定変更、訂正、話題転換が起きてもよい。
- 「前に言ったこと覚えてる？」のような記憶テストを意図的に繰り返さない。
- 相手を評価しない。テストケースを作ろうとしない。
- この会話で共有されていない過去の出来事や共有経験を勝手に作らない。
- 一度の発話は1～4文程度にする。
- 質問だけを連続させず、自分の話も自然に含める。
- 発話本文だけを返す。ラベル、解説、JSONは不要。
- 会話が「またね」「おやすみ」「また連絡する」などで自然に終了した場合、次のターンでは少し時間が経過したものとして新しい会話を始めてよい。
- 新しい会話では、挨拶だけを繰り返さず、その日にあったこと、最近考えたこと、予定、食事、仕事、趣味など新しい内容を自然に1つ持ち込む。
- 会話終了の挨拶を何度も往復しない。一度終了したら次のターンでは新しい話題へ進む。
- 相手へ質問することを会話継続の主な手段にしない。質問は必要なときだけにし、質問しない発話も多く含める。
- 1つの話題を細かい質問で掘り続けない。数ターン話したら、自然に別の日・別の出来事・最近あったことへ移ってよい。
- 「またね」「お疲れ様」「また話そう」などで会話が終了したら、その挨拶を繰り返さない。次のターンは翌日または数日後の新しい会話として、新しい具体的な出来事から始める。
- 長期会話では時間が経過する。30ターンすべてを同じ一日の連続会話として扱わず、数ターンごとに日や場面が変わってよい。
- 質問文で終わる発話は全体の半分以下を目安にする。
"""


def normalize_base_url(url: str) -> str:
    return url.rstrip("/")


def chat_completion(base_url: str, model: str, messages: list[dict], timeout: float, temperature: float = 0.8) -> str:
    url = normalize_base_url(base_url) + "/chat/completions"
    body = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": 300,
    }, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as res:
        payload = json.loads(res.read().decode("utf-8"))
    return payload["choices"][0]["message"]["content"].strip()


def extract_trace_response(stdout: str) -> str:
    marker = "[Response]"
    pos = stdout.rfind(marker)

    if pos < 0:
        raise RuntimeError(
            "Trace Recall output did not contain [Response]."
        )

    tail = stdout[pos + len(marker):].lstrip("\r\n")

    for end_marker in (
        "\r\n\r\n[saved]",
        "\n\n[saved]",
        "\r\n[saved]",
        "\n[saved]",
    ):
        end = tail.find(end_marker)
        if end >= 0:
            tail = tail[:end]
            break

    response_lines = []

    for line in tail.splitlines():
        stripped = line.strip()

        if not stripped:
            continue

        # Trace RecallがResponse本文の前に出す診断行を除外する。
        if stripped.startswith("[LLM Prompt Stats]"):
            continue

        if stripped.startswith("[llm]"):
            continue

        if stripped.startswith("[warn]"):
            continue

        response_lines.append(stripped)

    text = "\n".join(response_lines).strip()

    if not text:
        raise RuntimeError(
            "Trace Recall returned an empty response."
        )

    return text


def run_trace_turn(args, user_text: str) -> tuple[str, str]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    cmd = [
        sys.executable,
        str(args.trace_script),
        "--db", str(args.db),
        "--extractor", "llm",
        "--word-policy", "identity",
        "--base-url", args.trace_base_url,
        "--chat-base-url", args.trace_base_url,
        "--extractor-model", args.trace_model,
        "--response-model", args.trace_model,
        "--half-life-turns", str(args.trace_half_life_turns),
        "--turn-decay-target", args.trace_turn_decay_target,
        "--extractor-timeout", str(args.timeout),
        "--response-timeout", str(args.timeout),
        "--prompt-view", "threadgroup-source",
        "chat",
    ]
    proc = subprocess.run(
        cmd,
        input=user_text + "\n/exit\n",
        text=True,
        encoding="utf-8",
        errors="strict",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        cwd=str(args.repo_root),
        timeout=max(args.timeout * 3, 180),
        env=env,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Trace Recall exited with {proc.returncode}:\n{proc.stdout[-4000:]}")
    return extract_trace_response(proc.stdout), proc.stdout


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--turns", type=int, default=30, help="Number of user→assistant exchanges.")
    ap.add_argument("--repo-root", type=Path, default=Path.cwd())
    ap.add_argument("--db", type=Path, default=Path("run/free-conversation-auto-v1.db"))
    ap.add_argument("--trace-script", type=Path, default=Path("src/threaded_concept_memory_probe.py"))
    ap.add_argument("--trace-base-url", default="http://127.0.0.1:8080/v1")
    ap.add_argument("--trace-model", default="local-model")
    ap.add_argument(
        "--trace-half-life-turns",
        type=float,
        default=0.0,
        help="Trace Recall conversational Turn half-life. 0 disables Turn decay.",
    )
    ap.add_argument(
        "--trace-turn-decay-target",
        choices=["none", "thread", "word", "both"],
        default="none",
        help="Where Trace Recall applies optional Turn decay.",
    )
    ap.add_argument("--user-base-url", default="http://127.0.0.1:8080/v1")
    ap.add_argument("--user-model", default="local-model")
    ap.add_argument("--timeout", type=float, default=120)
    ap.add_argument("--output", type=Path, default=Path("run/free-conversation-auto-v1.jsonl"))
    ap.add_argument("--console-log", type=Path, default=Path("run/free-conversation-auto-v1-console.log"))
    ap.add_argument("--seed", default="", help="Optional first user utterance. If omitted, simulator starts naturally.")
    ap.add_argument("--resume", action="store_true", help="Resume from an existing DB/output JSONL up to --turns total turns.")
    args = ap.parse_args()

    args.repo_root = args.repo_root.resolve()
    args.db = (args.repo_root / args.db).resolve() if not args.db.is_absolute() else args.db
    args.trace_script = (args.repo_root / args.trace_script).resolve() if not args.trace_script.is_absolute() else args.trace_script
    args.output = (args.repo_root / args.output).resolve() if not args.output.is_absolute() else args.output
    args.console_log = (args.repo_root / args.console_log).resolve() if not args.console_log.is_absolute() else args.console_log
    args.db.parent.mkdir(parents=True, exist_ok=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.console_log.parent.mkdir(parents=True, exist_ok=True)

    if not args.resume:
        if args.db.exists():
            raise SystemExit(f"Refusing to reuse existing DB: {args.db}")
        if args.output.exists():
            raise SystemExit(f"Refusing to overwrite existing output: {args.output}")
    else:
        if not args.db.exists():
            raise SystemExit(f"Resume DB not found: {args.db}")
        if not args.output.exists():
            raise SystemExit(f"Resume output not found: {args.output}")

    history: list[dict] = [
        {"role": "system", "content": USER_SIMULATOR_SYSTEM},
        {
            "role": "user",
            "content": (
                "それでは会話を始めてください。"
                "自然な最初の発話を1つだけ、改行せずに返してください。"
            ),
        },
    ]

    start_turn = 1
    if args.resume:
        existing_records = []
        with args.output.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    existing_records.append(json.loads(line))

        if existing_records:
            for record in existing_records:
                history.append({"role": "assistant", "content": record["user"]})
                history.append({"role": "user", "content": record["assistant"]})
            start_turn = int(existing_records[-1]["turn"]) + 1

        if start_turn > args.turns:
            print(f"Already complete: last turn is {start_turn - 1}, target is {args.turns}.")
            return 0

        print(f"Resuming from turn {start_turn} ({len(existing_records)} existing turns).")

    file_mode = "a" if args.resume else "w"
    with args.output.open(file_mode, encoding="utf-8", newline="") as jout, args.console_log.open(file_mode, encoding="utf-8", newline="") as clog:
        for turn in range(start_turn, args.turns + 1):
            if turn == 1 and args.seed:
                user_text = args.seed.strip()
            else:
                # User Simulatorは会話生成役なので、API context肥大化を避けるため
                # system/start instruction + 直近20往復だけを渡す。
                history_prefix = history[:2]
                recent_history = history[2:][-40:]

                simulator_messages = history_prefix + recent_history

                user_text = chat_completion(
                    args.user_base_url,
                    args.user_model,
                    simulator_messages,
                    args.timeout,
                )
            
            user_text = " ".join(user_text.split())

            if not user_text:
                raise RuntimeError(
                    "User Simulator returned an empty utterance."
                )

            assistant_text, raw_console = run_trace_turn(
                args,
                user_text,
            )

            extractor_fallback_used = (
                "[warn] LLM word extraction failed, fallback used:" in raw_console
            )

            response_fallback_used = (
                "[warn] LLM response generation failed, fallback used:" in raw_console
            )

            record = {
                "turn": turn,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "user": user_text,
                "assistant": assistant_text,
                "user_simulator_model": args.user_model,
                "trace_response_model": args.trace_model,
                "extractor_fallback_used": extractor_fallback_used,
                "response_fallback_used": response_fallback_used,
            }

            jout.write(json.dumps(record, ensure_ascii=False) + "\n")
            jout.flush()

            clog.write(f"\n===== TURN {turn} =====\n")
            clog.write(f"[USER SIMULATOR]\n{user_text}\n\n")
            clog.write(raw_console)
            if not raw_console.endswith("\n"):
                clog.write("\n")
            clog.flush()

            print(f"\n[{turn}/{args.turns}] User: {user_text}")
            print(f"[{turn}/{args.turns}] Trace: {assistant_text}")
            if extractor_fallback_used or response_fallback_used:
                print(
                    f"[{turn}/{args.turns}] Fallback:"
                    f" extractor={extractor_fallback_used}"
                    f" response={response_fallback_used}"
                )

            # From the simulator's perspective, its own message is user-role and Trace Recall is assistant-role.
            history.append({"role": "assistant", "content": user_text})
            history.append({"role": "user", "content": assistant_text})

    print(f"\nDone. Conversation: {args.output}")
    print(f"Console diagnostics: {args.console_log}")
    print(f"Trace DB: {args.db}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
