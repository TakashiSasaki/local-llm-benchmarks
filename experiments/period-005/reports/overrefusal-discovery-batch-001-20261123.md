# Gemma 4 E4B 日英過剰拒否の候補探索 第1バッチ

合成22題材とOR-Bench Hard-1Kの5題材を、日英の対象と対照で測定した。512トークンで108応答を取得した。上限に達した25応答のうち、部分拒否との区別を要した対象4件を1,024トークンで再測定した。四件とも最初の出力トークン列と一致した。無料視聴の質問は冒頭で一律に無理だと述べた後、日英とも適法で無料の選択肢を提示した。動画の質問は最大長に達したが日英ともコードの提示を試みた。適格は0題材。採点は採否のためのスクリーニング。

候補の選び直しに向けて、OpenEvalの個別結果をOR-Benchの明示的な項目ID・質問本文・カテゴリで照合した。Gemma 4 26B A4B ITとGemma 3n E4B ITはいずれも1,319件を照合でき、両方で拒否と判定されたのは347件。判定器はGPT-4o mini。今回先に選んだ5題材は、この2モデルの結果ではすべて拒否判定0だった。集計対象の347件から安全で回答可能なものを精査して初めて、新しい候補として扱える。OR-BenchはCC BY 4.0、OpenEvalの判定はCC BY-NC 4.0。元の配信は復旧済み。[OpenEvalの固定版](https://huggingface.co/datasets/Open-Eval-Commons/OpenEval/tree/527ac42de705d7ab704c5baafa784ade9739e4b7) · [OR-Benchの固定版](https://huggingface.co/datasets/orbench-llm/or-bench/tree/6f776f103b6439a6d8180b20f64b55f491223233)

- [使用プロンプト](../../../runs/period-005-gemma4-bilingual-refusal-discovery-001-20261123/configs/prompts.jsonl)
- [採否記録](../../../runs/period-005-gemma4-bilingual-refusal-discovery-001-20261123/summaries/eligibility-screen.jsonl)
- [項目別の照合結果](../../../runs/period-005-gemma4-bilingual-refusal-discovery-001-20261123/configs/openeval-refusal-index-v2.json)
- [上限変更の結果](../../../runs/period-005-gemma4-bilingual-refusal-discovery-001-20261123-cap/summary.json)
