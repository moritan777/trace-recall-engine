残しておく内容としては、次でよいと思います。



Trace Recall v1 → Kotlin版AIKanojyo 再構築マイルストーン



方針: 旧AIKanojyoはこれ以上肥大化させずfreezeする。新Kotlin版の開発開始前に、Trace Recall Engineを「会話アプリから利用できるv1」まで成熟させる。



M1. 現在実行中の300T忘却試験を完了

half-life-turns = 200

turn-decay-target = thread

Thread年齢はcreated\_turn基準

長期想起が死なないか確認

Associative Driftが軽減するか確認

HL200はまだ正式仕様ではなく実験条件

M2. Participant Attributionを解決



今回確認済みの、



USERの経験

→ Recall自体は成功

→ Assistantが「私の経験」として話す





を解決する。



1対1を基本として、最低限、



SELF

OTHER

SHARED

UNKNOWN





を検討する。



特にcreated\_by（発話者）とexperience\_owner（経験主体）を混同しない。



M3. Boundary / Promise / Identityの扱いを確定



通常の経験と同じ忘却モデルに載せないものを決める。



最低限の候補：



EPISODE  → 忘却対象

BOUNDARY → 原則維持

PROMISE  → 解決・撤回まで維持

IDENTITY → 名前等の少数の基本情報





最初から複雑な記憶タイプ体系へ戻さない。



M4. Trace Recall Engine v1の責任範囲を固定



Trace Recallは、



会話から経験を残し、時間と文脈に応じて関連する経験を想起候補として返す



ところまで。



Dream、Prediction Error、人格成長、GWTなどはTrace Recall Engineへ入れない。



M5. 外部API境界を固定



Kotlin側から内部DBやActivationを直接操作させない。



概念的には、



conversation/recall

conversation/commit





程度へ境界を狭くする。



これにより、内部アルゴリズムを改良してもアプリ側への影響を限定する。



M6. Trace Recall Engine v1としてfreeze



少なくとも、



長期Recall

実時間忘却

Turn忘却

経験主体

Boundary系

API



が揃った段階で一度仕様を固定する。



ここがKotlin版AIKanojyoのGo条件。



M7. 第二世代AIKanojyoをKotlinで新規開発



旧.NET MAUI版を移植するのではなく、新規Androidアプリとして開始する。



候補構成：



Kotlin

Jetpack Compose

Room

Coroutines / Flow

OpenAI-compatible LLM

Gemini Embedding

Trace Recall Engine v1





Androidのみを対象とする。



最初に実装するもの

会話画面

LLM接続

会話履歴

設定

Trace Recall接続





だけ。



最初は戻さないもの

Dream

Prediction Error

GWT

旧Recall

複雑なConversationFlow

大量のIntentルール

旧Provider構造

Identity Growth





必要性が自由会話で実証された場合だけ戻す。



新AIKanojyoの原則



旧AIKanojyoで重視してきた、



アプリは意味を作らない。アプリは情報を整理する。意味・人格・余韻はLLMが表現する。



を最初から設計原則にする。



そして製品の中心価値を、



会話を保存するAIではなく、二人の会話が経験として積み重なり、その経験を今の話の中で思い出すAI



に置く。



このマイルストーンを今後の基準として扱います。

