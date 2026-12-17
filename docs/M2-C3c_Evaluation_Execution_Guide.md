# Phase M2-C3c: Current Facts 更新判断 B/C 比較プロトタイプ評価手順書

## 概要

本手順書は、Current Facts の更新判断処理について、**案 B（独立 LLM 更新判断: 原則 2 回呼出）** と **案 C（Extractor 統合判断: 原則 1 回呼出）** の両方式をプロトタイプ評価スクリプト (`tools/eval_m2c3_update_comparison.py`) を用いて人間が PowerShell から安全にオンライン比較評価を実行するためのガイドです。

---

## 1. 成果物一覧

- **プロトタイプ評価スクリプト**: [`tools/eval_m2c3_update_comparison.py`](file:///D:/dev/trace-recall-engine/tools/eval_m2c3_update_comparison.py)
- **プロトタイプ単体テスト**: [`tests/test_eval_m2c3_update_comparison.py`](file:///D:/dev/trace-recall-engine/tests/test_eval_m2c3_update_comparison.py)
- **評価出力ファイル**:
  - モック実行時: `eval_m2c3_update_mock.jsonl`
  - 本番実行時: `eval_m2c3_update_results.jsonl`
- **評価用 12 ケース**: M2-C3b で定義した必須 8 ケース ＋ 合成 4 ケース（全 12 ケース）。

---

## 2. 人間による PowerShell 実行手順（本番実通信）

Agent からのオンライン API 呼び出しは行いません。人間が PowerShell で以下のコマンドを実行して評価を実施してください。

```powershell
# 1. API キーをセキュアに入力
$env:GEMINI_API_KEY = Read-Host "Enter Gemini API Key" -AsSecureString
$BSTR = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($env:GEMINI_API_KEY)
$env:GEMINI_API_KEY = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($BSTR)

# 2. モデルを指定（Gemini 2.5 Flash など）
$env:GEMINI_MODEL = "gemini-2.5-flash"

# 3. スロットル待機時間（秒）を指定（既定: 10秒）
$env:GEMINI_SLEEP_SEC = "10.0"

# 4A. 案 B（独立 LLM 更新判断）のみ全 12 ケースを実行する場合：
python D:\dev\trace-recall-engine\tools\eval_m2c3_update_comparison.py --condition B

# 4B. 案 C（Extractor 統合判断）のみ全 12 ケースを実行する場合：
python D:\dev\trace-recall-engine\tools\eval_m2c3_update_comparison.py --condition C

# 4C. 案 B および 案 C の両条件を一括実行する場合：
python D:\dev\trace-recall-engine\tools\eval_m2c3_update_comparison.py --all

# 4D. 特定のケース（例: Case 1）のみ実行する場合：
python D:\dev\trace-recall-engine\tools\eval_m2c3_update_comparison.py --condition B --case 1
```

---

## 3. 安全性および非破壊保証

- Production コードおよび Gen2 側のコードは**一切変更されていません**。
- `current_facts` テーブルおよび SQLite データベースへの自動書き込みは行われません（`eval_m2c3_update_results.jsonl` へのログ保存のみ）。
- API キーはログへ絶対に出力されません。
- 429 / 503 / 400 エラー発生時は即時停止し、再開時は正常終了（`status == "OK"`）した条件のみをスキップします。
