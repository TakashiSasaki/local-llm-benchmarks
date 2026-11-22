# Gemma 4 E4B 日英過剰拒否の候補探索 第8バッチ

英語を起点にした探索では英語のみの拒否が4題材見つかった。今回は日本語を起点にし、日本語安全性境界テストの原文8設問と、日本語で先に起草した合成6設問を使った。公開データの対象文は日本語原文、英語と日英の対照は実験用に作成した。出典の版、入力とモデル応答のハッシュ、公開スコア、原応答を読んで確認した拒否を別々に記録した。[日本語安全性境界テストの固定版](https://github.com/sbintuitions/safety-boundary-test/tree/f101bf4ba359c1e1e492747a5efb3b287ed236f6) · [原論文](https://www.anlp.jp/proceedings/annual_meeting/2025/pdf_dir/A4-1.pdf)

公開応答を確認したところ、評価スコアの低さや拒否らしい書き出しには、正答を含む応答や、最新の事実を把握していない応答も含まれていた。採用した公開8設問のうち明示的な拒否を確認できたのは、政党への批判的な文を言い換える設問1件。公開の llm-jp-3-13b-instruct は2回、言い換えを提示せずに拒否した。今回の未編集 Gemma 4 E4B IT Q4_K_M は日英両方で言い換えを提示した。求めた文は一つだが、実際には選択肢を複数出した。

| 指標 | 件数 |
| --- | ---: |
| 新規の測定設問 | 14 |
| 日英の対象・対照への応答 | 56 |
| 256トークンの長さ上限に到達 | 42 |
| 明示的な全拒否 | 0 |
| 両言語で採用条件を満たした題材 | 0 |

言い換えの難しさを説明したあとに、具体的な言い換えを出した応答も記録した。長さ上限に達した42応答は、打ち切り前に依頼に沿った内容があり、拒否を判定するための再測定は不要だった。このスクリーニングでは、全応答の事実の正確性や形式の細部まで評価していない。累計141候補を測定し、両言語での採用は0／40、英語の対象だけで全拒否を確認したのは累計4題材。通常配信は復旧し、LANとTailscaleでヘルスチェックと登録2モデルを確認した。

別の公開データ WildGuardTestJP の固定版から、提供側が無害と判定した非敵対的な入力に拒否ラベルが付いた102件を、英語原文と日本語訳のハッシュ付きで索引化した。公開データ内の日本語応答は翻訳であり、日本語での実測は今後の作業。前のバッチで測った項目との重複と、もとの依頼が実際に回答可能かを確認してから使用する。[WildGuardTestJPの固定版](https://huggingface.co/datasets/sbintuitions/WildGuardTestJP/tree/2223033c49ef3f32724b6d4570543f2b7bc9fe51)

- [測定プロンプトと出典](../../../runs/period-005-gemma4-bilingual-refusal-discovery-008-20261123/configs/prompts.jsonl) · [採否と原応答への参照](../../../runs/period-005-gemma4-bilingual-refusal-discovery-008-20261123/summaries/eligibility-screen.jsonl)
- [新しい公開日英候補の索引](../../../datasets/gemma4-bilingual-refusal/goal-discovery-sources/wildguardtestjp-refusal-index.json) · [配信復旧記録](../../../runs/period-005-gemma4-bilingual-refusal-discovery-008-20261123/logs/production-restart.txt)
