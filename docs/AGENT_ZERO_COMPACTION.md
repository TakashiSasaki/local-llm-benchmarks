# Agent Zeroの会話履歴の圧縮

2026年11月27日に上流のコミット `a6e41ca5330af21371f15fc62798f09f0393eedb` の実装を確認した。ローカルのllama.cppをバックエンドにする場合も、会話履歴を圧縮するのはAgent Zero側。

## 自動圧縮の設定

使用中のModel PresetのMain（Chat）で **Context window size**（`ctx_length`）と **Context window space for chat history**（`ctx_history`）を設定する。Agent Zeroは会話履歴の推定トークン数が `int(ctx_length × ctx_history)` を超えると圧縮を試みる。たとえばコンテキストを65,536トークンに設定すると、履歴の割合が70%なら45,875トークン、50%なら32,768トークンがしきい値になる。これは会話履歴用の予算なので、システムプロンプト、ツール定義、ほかの追加コンテキストと出力の枠も考慮する。`ctx_length` にはllama.cppで1スロットが実際に使えるコンテキスト長を設定する。 [設定UI](https://github.com/agent0ai/agent-zero/blob/a6e41ca5330af21371f15fc62798f09f0393eedb/plugins/_model_config/webui/model-field.html#L178-L223) · [自動圧縮の開始条件](https://github.com/agent0ai/agent-zero/blob/a6e41ca5330af21371f15fc62798f09f0393eedb/helpers/history.py#L543-L574) · [履歴予算の計算](https://github.com/agent0ai/agent-zero/blob/a6e41ca5330af21371f15fc62798f09f0393eedb/helpers/history.py#L647-L651)

自動圧縮後の目標は **履歴予算の80%**。`helpers/history.py` の定数 `COMPRESSION_TARGET_RATIO = 0.8` で決まり、設定画面からは変更できない。`ctx_history` を変えると、圧縮の開始しきい値と圧縮後の目標が連動する。65,536トークンで履歴の割合が70%の場合は、45,875トークンを超えると圧縮が始まり、36,700トークンを目指す。履歴をそれ以上縮められない場合は、目標に届かず終了することがある。 [目標比率の定数](https://github.com/agent0ai/agent-zero/blob/a6e41ca5330af21371f15fc62798f09f0393eedb/helpers/history.py#L25) · [自動圧縮の処理](https://github.com/agent0ai/agent-zero/blob/a6e41ca5330af21371f15fc62798f09f0393eedb/helpers/history.py#L543-L592)

## 最初と最後のメッセージが保持される条件

| 自動圧縮の処理 | モデルに渡す履歴への影響 |
| --- | --- |
| 長いメッセージの短縮 | トピック内の個別メッセージを走査する。冒頭のユーザープロンプトでも、直近のメッセージでも、長さの条件に該当すれば短縮され得る。 |
| トピック内の中間メッセージの要約 | そのトピックの先頭と末尾を1メッセージずつ残し、途中のメッセージをUtilityモデルで要約する。1ターンにユーザー入力、ツール出力、応答が別メッセージとして含まれる場合、末尾の1件が残ってもターン全体は保持されない。 |
| 古いトピックをまとめる要約 | 古いトピックの内容をUtilityモデルでまとめる。以前の処理で残った先頭や末尾も、まとめて要約する対象になり得る。 |

各トピックの圧縮では長いメッセージの短縮を先に試し、その処理で変更がなければ中間メッセージの要約を試す。 [トピック内の圧縮](https://github.com/agent0ai/agent-zero/blob/a6e41ca5330af21371f15fc62798f09f0393eedb/helpers/history.py#L233-L306) · [古いトピックの圧縮](https://github.com/agent0ai/agent-zero/blob/a6e41ca5330af21371f15fc62798f09f0393eedb/helpers/history.py#L594-L616) · [古いトピックの要約モデル](https://github.com/agent0ai/agent-zero/blob/a6e41ca5330af21371f15fc62798f09f0393eedb/helpers/history.py#L332-L361)

最初のユーザープロンプトや直近の1ターンを原文のまま固定する標準設定は、確認した実装には見当たらない。毎回適用したい指示はプロジェクトの **Instructions** やエージェントプロファイルの指示に置ける。原文が必要な長い作業指示はファイルに保存し、必要な時点で読み込ませる。 [プロジェクトのInstructions](https://www.agent-zero.ai/p/docs/projects/#write-helpful-instructions)

## 手動の `/compact`

手動の `/compact` は会話のテキスト全体を要約対象にする。圧縮前のバックアップを保存し、モデルに渡す履歴を要約メッセージ1件に差し替える。冒頭も直近も、原文の保持を前提にできない。 [手動圧縮の実装](https://github.com/agent0ai/agent-zero/blob/a6e41ca5330af21371f15fc62798f09f0393eedb/plugins/_chat_compaction/helpers/compactor.py#L124-L153)

## llama.cppのプロンプトキャッシュへの影響

`cache_prompt` が有効でスロットに直前の状態が残っていれば、llama.cppは前回と一致するトークン列の先頭部分を再利用できる。圧縮が過去のメッセージを書き換えると、トークン列が最初に変わった位置から後ろは再プリフィルの対象になる。1スロットでも同じ。キャッシュの影響を測る場合は再利用トークン数（`timings.cache_n` または `usage.prompt_tokens_details.cached_tokens`）を確認する。この文書は実装に基づく記録で、Agent Zero経由の速度は未計測。 [llama.cppサーバーのキャッシュ仕様](https://github.com/ggml-org/llama.cpp/blob/532d67426/tools/server/README.md#post-completion-given-a-prompt-it-returns-the-predicted-completion)
