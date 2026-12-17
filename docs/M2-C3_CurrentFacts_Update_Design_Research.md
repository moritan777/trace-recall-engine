# Phase M2-C3: Current Facts 更新判断の設計調査レポート

## 1. 調査対象と確認したコード

本調査では、公式 TRE (`D:\dev\trace-recall-engine`) の既存コードベースを直接閲覧し、Current Facts の保存基盤および Fact 候補抽出機構の現状を確認しました。

- **確認した主要ファイル**:
  - `src/trace_recall/experience_metadata.py`: Current Facts の SQLite スキーマおよび CRUD API (`save_current_fact`, `get_current_fact`, `get_active_facts`, `get_fact_history`, `supersede_fact`)
  - `src/trace_recall/experience_units.py`: `FactStatus` (`ACTIVE`, `SUPERSEDED`, `UNCERTAIN`), `SubjectOwner`, `FactCandidate`, `ExperienceExtractionResult`
  - `src/trace_recall/extractors/llm.py`: `LLMTraceExtractor._extract_experiences_with_llm()` および `_parse_experience_response()` (同時抽出ロジック)

---

## 2. Current Facts 既存実装の一覧

Phase M2-B および M2-C2 で実装された基盤項目の実装状況は以下の通りです。

| 確認項目 | 状態 | 実装箇所 (ファイル名 / クラス名 / メソッド名) |
| :--- | :---: | :--- |
| Current Fact データモデル | **実装済み** | `src/trace_recall/experience_metadata.py` / `CurrentFact` dataclass |
| 保存先 (SQLite Table) | **実装済み** | `src/trace_recall/experience_metadata.py` / `current_facts` table |
| 主キー (`fact_id`) | **実装済み** | `current_facts.fact_id` |
| Subject 情報 (`subject_owner`) | **実装済み** | `current_facts.subject_owner` (`SubjectOwner` enum) |
| Attribute 情報 (`attribute`) | **実装済み** | `current_facts.attribute` (例: `preferred_drink`) |
| Fact 本文 (`fact_text`) | **実装済み** | `current_facts.fact_text` |
| Evidence (`evidence`) | **実装済み** | `source_events` 経由で原文参照 (`source_event_id`) |
| Confidence (`confidence`) | **実装済み** | `current_facts.confidence` (REAL) |
| 作成日時 (`created_at`) | **実装済み** | `current_facts.created_at` (ISO timestamp) |
| 更新日時 (`updated_at`) | **実装済み** | `current_facts.updated_at` (ISO timestamp) |
| 履歴管理 (`supersedes_fact_id`) | **実装済み** | `current_facts.supersedes_fact_id` & `supersede_fact()` |
| 有効/無効状態 (`status`) | **実装済み** | `FactStatus` (`ACTIVE`, `SUPERSEDED`, `UNCERTAIN`) |
| 重複管理 (同一属性の世代管理) | **実装済み** | `save_current_fact()` 内での旧ファクト自動 `SUPERSEDED` 遷移 |
| 既存 Fact の検索方法 | **未実装** | 属性名や類似度による既存アクティブファクトの検索・照合クエリ |

---

## 3. FactCandidate との接続状況

- **接続状態**: **未接続 (Unconnected)**
- **詳細**: `LLMTraceExtractor` は 1 回の LLM 呼び出しで `ExperienceExtractionResult` 内に `fact_candidates`（`FactCandidate` リスト）を同時に返却できるようになっていますが、プロダクションの保存・検索パイプライン (`experience_integration.py` / `trace_recall_adapter.py`) では、これらを `current_facts` テーブルへ自動登録する処理はまだ接続されていません（Phase M2-C3 設計フェーズのため意図的な未接続状態）。

---

## 4. 更新判断に必要な情報

Current Facts における更新判断（新規登録、更新、保留、保存しない）の分類整理です。

### A：新規登録 (ADD)
- **入力**: 新規抽出された `FactCandidate`
- **参照する既存情報**: 同一 `subject_owner` および同一 `attribute` を持つアクティブな既存ファクトがゼロ件であること
- **判断結果**: 新規ファクトとして `ACTIVE` または `UNCERTAIN` で登録
- **保存動作**: `save_current_fact(..., status=..., supersedes_fact_id=None)`

### B：更新 (UPDATE / SUPERSEDE)
- **入力**: 新規抽出された `FactCandidate`
- **参照する既存情報**: 同一 `subject_owner` および同一 `attribute` を持つアクティブな既存ファクトが存在し、その内容が新しい情報へ発展・変更していること
- **判断結果**: 既存ファクトを `SUPERSEDED` にし、新ファクトを `ACTIVE` として登録
- **保存動作**: `save_current_fact(..., supersedes_fact_id=old_fact.fact_id)`

### C：保留 (HOLD / UNCERTAIN)
- **入力**: 新規抽出された `FactCandidate`（「かも」「かもしれない」等を含む不確実な表現）
- **参照する既存情報**: 既存ファクトの有無に関わらず、発話の確信度が低い、あるいは既存ファクトと矛盾するが断定できない場合
- **判断結果**: `UNCERTAIN` ステータスとして登録、または既存ファクトを維持しつつ候補として保持
- **保存動作**: `save_current_fact(..., status=FactStatus.UNCERTAIN)`

### D：保存しない (DISCARD / IGNORE)
- **入力**: 新規抽出された `FactCandidate` または一時的発話
- **参照する既存情報**: 特になし
- **判断結果**: 一過性の出来事（「今日ラーメンを食べた」）、質問（「趣味は何？」）、または Current Facts に不適切な情報
- **保存動作**: `current_facts` テーブルへ保存しない（Episodes（`threads`）としては保存）

---

## 5. 具体例による 8ケースの検討結果

| ケース | 概要 | 望ましい判断 | 補足・複数案の検討 |
| :--- | :--- | :--- | :--- |
| **Case 1** | 新規情報（既存なし、パズルゲーム好き） | **A：新規登録** | アクティブファクトなし。`attribute="favorite_game"` で新規 `ACTIVE` 登録。 |
| **Case 2** | 好みの変化（コーヒー → 紅茶かも） | **B：更新 (UNCERTAIN)** | 既存「コーヒー」に対し「紅茶かも（不確実）」。「かも」のニュアンスを保持するため `UNCERTAIN` で新ファクト登録、または旧ファクト保持。 |
| **Case 3** | 同じ情報の再登場（やっぱり紅茶） | **C：保留 / KEEP** | 既存ファクトと内容が一致・同等。重複登録を避け、既存 `ACTIVE` ファクトを維持（必要に応じて `seen_count` やタイムスタンプ更新）。 |
| **Case 4** | 一時的な出来事（今日抹茶ラテを飲んだ） | **D：保存しない** | 永続的な好みではなく一時的出来事。Current Facts には入れず、Episodes（`threads`）としてのみ保持。 |
| **Case 5** | 主体の矛盾（名前：みつき → のりこ） | **B / Review** | ユーザー名（`user.name`）の書き換え、または ParticipantContext との矛盾。LLM/Python による厳格な属性上書き確認または REVIEW。 |
| **Case 6** | 明示的な訂正（大阪 → 東京） | **B：更新 (ACTIVE)** | 「大阪ではなく、今は東京」という明確な訂正。旧「大阪」を `SUPERSEDED` にし、新「東京」を `ACTIVE` で登録。 |
| **Case 7** | 主体不明（誰の経験か不明） | **D：保存しない** | Subject Owner が `UNKNOWN` のファクト候補は、Current Facts として昇格させない（誤ったユーザープロファイル汚染を防ぐ）。 |
| **Case 8** | 古い情報への言及（昔はコーヒーだったが今は紅茶） | **B：更新** | 過去の事実を回想しつつ現在の好みを表明。現在の好み（紅茶）を `ACTIVE` にし、過去（コーヒー）を `SUPERSEDED` または履歴として保持。 |

---

## 6. LLM と機械処理の責務分担

- **① LLM が担当すべき内容**:
  - 発話の意味解釈、持久的属性（Fact）か一時的イベント（Episode）かの判定
  - 属性名（`attribute`）の正規化（例: `preferred_drink`）
  - 「かも」「らしい」などの不確実性の検出
  - 既存ファクト候補と新候補の意味的同等性・矛盾・訂正の判定
- **② Python が担当すべき内容**:
  - `current_facts` テーブルに対するトランザクション制御、主キー生成、タイムスタンプ管理
  - ステータス遷移（`ACTIVE` → `SUPERSEDED`）および履歴リンク（`supersedes_fact_id`）の厳格な結合
  - `UNKNOWN` 主体や根拠（Evidence）の機械的検証（不整合データの排除）
- **③ 人間確認が必要なケース**:
  - T1 のような ParticipantContext との発話内矛盾、または重大なアイデンティティ（名前）の変更
- **④ 判断不能時の扱い**:
  - `UNKNOWN` 主体、または意味判断が拮抗する場合は `UNCERTAIN` または保存見送り（Episode のみ）とする
- **⑤ 追加 LLM 呼び出しの必要性**:
  - **追加 LLM 呼び出しは不要（0回）を最優先とする**。M2-C2 で実現した「1回の LLM 呼び出しによる Experience と Fact 候補の同時抽出」をそのまま維持し、抽出された候補と既存ファクトの照合・更新判断ロジックを構成する。

---

## 7. Experience との関係

- **Fact 更新時の Experience への影響**: **なし**。Current Facts が更新・破棄されても、根拠となった過去の Experience（`threads` / `source_events`）は一切変更・削除されず永久保存されます。
- **Fact と元 Experience の関連**: `current_facts.source_event_id` を通じて、どの発話イベント（SourceEvent）からその事実が抽出されたかを辿ることができます。
- **過去 Fact の履歴保持**: `supersedes_fact_id` チェーンおよび `status = 'SUPERSEDED'` により、過去の事実も履歴として参照可能です。
- **現在有効な Fact の識別**: `status = 'ACTIVE'` のレコードを正本として扱います。

---

## 8. 最小実装 3 案の比較

| 比較項目 | 案 A (Python 側ルール照合) | 案 B (同時抽出 ＋ LLM 更新判断) | 案 C (LLM に既存 Fact を渡して一括判定) |
| :--- | :--- | :--- | :--- |
| **判断品質** | 低〜中（厳格なキー一致や正規表現に依存しがち） | **高**（LLM の意味理解と Python の世代管理を分離） | 高（一括で判断できるがプロンプトが複雑化） |
| **追加 LLM 呼び出し回数** | **0 回** | **0 回**（既存の同時抽出を流用） | **0 回**（既存抽出内ですべて処理） |
| **実装複雑度** | 中（ルール定義が複雑になる） | **低〜中**（既存 M2-C2 基盤と M2-B CRUD を直結） | 高（プロンプト肥大化とコンテキスト圧迫） |
| **既存コードへの変更範囲** | 最小 | **最小** | 中〜大（プロンプト・パースの全面改修が必要） |
| **Current Facts 整合性** | 中 | **高** | 高 |
| **ローカル LLM (Gemma) 負荷** | 低 | **低**（既存のまま） | 中（入力長増加） |
| **オンライン LLM (Gemini) 依存** | 低 | **低** | 低 |

---

## 9. 推奨案と理由

- **推奨案**: **案 B（既存 Extractor の同時抽出結果を受け取り、Python 側 CRUD と LLM 抽出時の意味属性を組み合わせた統合更新エンジン）**
- **理由**: 
  1. 新規 LLM 呼び出しを一切追加せず、M2-C2 で確立した 1 回の抽出結果をそのまま活用できるためコストゼロ。
  2. 意味的な同等性・更新・訂正のヒントを LLM に抽出させ、データの永続化・世代管理（`supersedes_fact_id`）を Python 側（M2-B の `save_current_fact`）が確実に担当するため、責務分担が最もクリーンです。

---

## 10. 未解決事項

- 既存アクティブファクト（`current_facts`）の数が多くなった際、新規 Fact 候補がどの既存ファクトとペアになるべきか（attribute マッチング vs 意味的類似度マッチング）の最適化。
- 曖昧な発話における `UNCERTAIN` から `ACTIVE` への昇格条件の定義。

---

## 11. 次の実装フェーズで必要な最小変更案

1. `LLMTraceExtractor` が返す `fact_candidates` を受け取り、既存アクティブファクト（`get_active_facts`）との `attribute` 一致を確認するブリッジ関数の追加。
2. 同一 `attribute` が存在する場合、LLM 抽出された事実の性質（新規・更新・訂正）に基づき `save_current_fact(..., supersedes_fact_id=old_fact.fact_id)` を呼び出す更新ハンドラーの実装。
3. 一時的出来事（Episode のみ）や `UNKNOWN` 主体を Current Facts から除外するガードレールの適用。
