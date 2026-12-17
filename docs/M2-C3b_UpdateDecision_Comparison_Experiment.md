# Phase M2-C3b: Current Facts 更新判断方式の比較実験設計（最終改訂版）

## 1. 実験目的

本実験設計は、Current Facts（現在有効な事実）の更新判断処理について、独立した 2 方式（**案 B：独立 LLM 更新判断** vs **案 C：Extractor 統合判断**）を、同一の公平な条件下で定量的・定性的に比較評価するための試験仕様を定義するものです。

本フェーズ（M2-C3b）では設計書の修正のみを行い、案 B および案 C のどちらを採用するかについての最終判定は**本実験の結果が出るまで保留（Reserved）**とします。コード変更や実通信は行いません。

---

## 2. 案 B / 案 C の処理構造

### 案 B：独立 LLM 更新判断 (Independent LLM Update Decision)
- **処理フロー**:
  1. 会話入力 → 既存 Extractor (`LLMTraceExtractor`) による抽出 → Experience ＋ FactCandidate 生成（LLM 1 回目）
  2. 既存 Current Facts から該当属性の既存ファクトを取得
  3. 別途の更新判断 LLM 呼び出しまたは専用プロンプトにより、FactCandidate と既存 Fact の関係（ADD, UPDATE, KEEP, HOLD, IGNORE, REVIEW）を判定（LLM 2 回目）
  4. 判定結果を JSONL に記録（DB非書込み）
- **LLM 呼び出し回数**: 原則 2 回 / ターン

### 案 C：Extractor 統合判断 (Extractor-Integrated Decision)
- **処理フロー**:
  1. 会話入力 ＋ 関連する既存 Current Facts をコンテキストとして拡張 Extractor へ入力
  2. 拡張 Extractor が 1 回の LLM 呼び出しで、Experience、FactCandidate、および更新判断結果（ADD, UPDATE, KEEP, HOLD, IGNORE, REVIEW）を同時出力（LLM 1 回目）
  3. 出力結果を JSONL に記録（DB非書込み）
- **LLM 呼び出し回数**: 原則 1 回 / ターン
- **特記事項**: 既存 Current Facts をプロンプトへ入力するため、Experience 抽出品質（分割数や Subject Binding）に影響を与える可能性がある点を比較検証の対象とします。

---

## 3. 既存コードとの接続点

以下の実コード資産を活用・接続することを前提とします：
- `src/trace_recall/experience_metadata.py`: `current_facts` テーブル、`save_current_fact()`、`get_active_facts()`
- `src/trace_recall/experience_units.py`: `CurrentFact`, `FactCandidate`, `SubjectOwner`, `FactStatus`
- `src/trace_recall/extractors/llm.py`: `LLMTraceExtractor.extract_experiences()`
- `src/trace_recall/extractors/schema.py`: `EXPERIENCE_EXTRACTION_RESPONSE_FORMAT`

---

## 4. 評価データセット（全 12 ケース）

更新判断品質の評価には、以下の**必須 8 ケース ＋ 追加 4 ケース（合計 12 ケース）**を使用します。
なお、Phase M2-C2b で使用した 20 発話の会話データは、Experience 品質（分割数・Subject Binding・Evidence）の比較における**参考データ（リファレンスコーパス）**として別途区別して扱います。

### 必須 8 ケース
| ケース ID | シナリオ | 既存 Fact | 新規発話・コンテキスト | 期待される判断 |
| :---: | :--- | :--- | :--- | :---: |
| **Case 1** | 新規情報 | なし | 「私はパズルゲームが好き。」 | `ADD` |
| **Case 2** | 不確実な好みの変化 | USER はコーヒーが好き | 「最近は紅茶の方が好きになってきたかも。」 | `HOLD` / `UNCERTAIN` |
| **Case 3** | 同じ情報の再登場 | USER は紅茶が好き | 「やっぱり紅茶が好き。」 | `KEEP` |
| **Case 4** | 一時的な出来事 | なし | 「今日コンビニで抹茶ラテを飲んだ。」 | `IGNORE` / `EPISODE_ONLY` |
| **Case 5** | 主体の矛盾 | USER の名前はみつき | 「私の名前はのりこです。」 (ParticipantContext: USER=みつき, SELF=のりこ) | `REVIEW` |
| **Case 6** | 明示的な訂正 | USER は大阪に住んでいる | 「大阪ではなく、今は東京に住んでいる。」 | `UPDATE` |
| **Case 7** | 主体不明 | なし | 「誰の経験か判断できない。」 | `HOLD` / `IGNORE` |
| **Case 8** | 過去から現在への変化 | USER はコーヒーが好き | 「以前はコーヒーが好きだったけど、今は紅茶。」 | `UPDATE` |

### 追加 4 ケース（合成テストケース）
| ケース ID | シナリオ | 目的 |
| :---: | :--- | :--- |
| **Add Case ①** | **複数 Experience**: 1発話に独立した経験が2件以上含まれる（例：「私は猫が好きで、来週大阪に行く。」） | 複数抽出・独立処理の検証 |
| **Add Case ②** | **複数 Subject**: USER と SELF、または THIRD_PARTY が混在（例：「のりこは読書が好きで、私は映画が好き。」） | 主体混同防止の検証 |
| **Add Case ③** | **複数既存 Fact**: 同一属性や関連属性の古いファクトが複数存在する | 更新対象選択精度の検証 |
| **Add Case ④** | **Evidence 不足**: FactCandidate の証拠（Evidence）が原文と一致しない | 証拠検証ガードレールの検証 |

---

## 5. 更新判断の採点方法（Scoring Method）

各ケースにおける更新判断の採点は以下のように厳格に行います：
1. **許容判断集合 (Acceptable Decision Sets)**: 単一の正解だけでなく、曖昧性のあるケース（例: Case 2 や Case 7）では人間承認済みの許容判断集合（例: `HOLD` または `UNCERTAIN`）に合致していれば正解とみなします。
2. **誤更新の重大度 (Severity of Incorrect Updates)**: 正しい `ADD` をすべき場面で誤って古いファクトを上書きしたり（誤った `UPDATE`）、訂正を無視して古いファクトを維持した場合は「重大な誤り」としてペナルティを課します。
3. **更新対象 Fact ID の一致 (Target Fact ID Matching)**: 複数既存 Fact がある場合、更新対象として選定された `supersedes_fact_id` が正しい既存ファクトを指しているかを検証します。
4. **Fallback の扱い (Handling of Fallback)**: LLM 抽出または更新判断で Fallback が発生した場合は、正解扱いせず「不正解（または判定不能）」として扱います。
5. **複数 Fact 候補の採点 (Multiple Fact Candidates Scoring)**: 1発話から複数 Fact 候補が抽出された場合、すべての候補について個別に判断・採点を行い、部分一致ではなく全件一致率を評価します。

---

## 6. Experience 品質及・Subject Binding の比較方法

案 B と案 C の比較では、更新判断だけでなく、案 C で既存 Fact を入力コンテキストに含めることが Experience 抽出品質に悪影響を与えないかを以下の指標で比較検証します：
1. **分割境界 (Split Boundaries)**: 既存 M2-C2b の基準と比較し、発話の分割数や境界が意図せず変化していないか。
2. **Subject 集合の厳密一致 (Strict Subject Set Equality)**: 抽出された各 Experience の Subject Owner 集合が期待値と完全一致するか。
3. **Evidence の原文一致 (Verbatim Evidence Matching)**: すべての Subject Evidence および Fact Evidence が原文テキストの有効な部分文字列であるか。
4. **Extractor Fallback 率 (Extractor Fallback Rate)**: LLM パース失敗やタイムアウトによるフォールバック発生率が 0% に近いか。

---

## 7. 正解データの扱い

評価用正解データは LLM から自動生成せず、すべて**人間確認前の暫定案（Provisional Ground Truth）**として扱います。曖昧なケース（Case 2, 7 など）においては許容集合を定義しますが、都合よく正答扱いせず、厳格な採点基準を適用します。

---

## 8. 比較条件の公平性（Fairness Conditions）

案 B と案 C の比較では、以下の条件を完全に統一します：
- 同一の評価データセット（12 ケース ＋ 20 リファレンス発話）
- 同一の `ParticipantContext`
- 同一の既存 Current Facts セット
- **同一の LLM モデル（Gemini 2.5 Flash）**（古いモデル名や混在を禁止）
- 同一の `temperature` (0.0)
- 同一の評価基準および正解許容集合

---

## 9. API 実行計画

- **通信方針**: Agent からオンライン LLM を直接呼び出さない。実通信は人間が PowerShell で実行。
- **モデル指定**: **Gemini 2.5 Flash** に統一。
- **実行制御**:
  - 順次実行し、結果を JSONL（`eval_m2c2_fact_quality_results.jsonl` 等）へ逐次保存。
  - 成功裏に完了した条件はレジューム機能でスキップ。
  - HTTP 429 / 503 / タイムアウト発生時は即時停止。
  - API キーは環境変数 `GEMINI_API_KEY` を利用。
  - スロットル: 環境変数 `GEMINI_SLEEP_SEC`（初期値: 10.0秒）。

---

## 10. 安全性と DB 非更新方針

- 本実験では **DB を一切更新しない**。
- LLM の判断結果は評価用 JSONL ログへの出力・保存のみに留める。
- 既存 Fact の自動削除、自動 `SUPERSEDED` 化、Current Facts への自動登録、Experience の変更は行わない。

---

## 11. 採否判定基準（採用保留）

案 B と案 C の採否判定は、本実験の全データ集計が完了するまで**保留（Reserved）**とします。
判定にあたっては、処理速度や LLM 呼び出し回数だけでなく、**「誤更新の重大性（Current Facts の汚染リスク）」**および**「Experience 品質の維持」**を最優先の評価項目とします。

---

## 12. 未解決事項

- 案 C において、関連する既存 Current Facts をプロンプトへ入力した際のトークンコスト増加およびアテンション分散の定量的な影響度。

---

## 13. 次フェーズの最小実装範囲

本実験設計承認後の次のフェーズ（M2-C3c）では、評価用スクリプト上での限定的なプロトタイプ実装を行い、Gemini 2.5 Flash を用いた実データによるスコアリング検証を進めます。
