# tufa15でのQwen3.6とGemma 4 E4B 2構成の解答精度比較

第8期。第7期に速度とメモリを測った3構成について、コード生成、関数呼び出し、算数、長文照合の正答率を比較する。HumanEval+とBFCLを主評価にする。実験条件、試験件数、ゴール文、再測定と完了の判定を計画に記載した。[実験計画とゴール文](PLAN.md)／[第7期の速度とメモリ](../period-007/RESULTS.md)

測定前に必要なHumanEval+データとオフライン採点環境があることを確認し、固定BFCLの4カテゴリ各20問を読み込んだ。GSM8Kの32問と日本語照合用の4文書を保存した。第8期の計画登録時点では新規推論は未開始。[比較条件](configs/comparison.json)／[固定データとライセンス](../../datasets/tufa15-matched-quality/v1/README.md)

## 予備試験

2026年11月28日、3構成とも65,536トークン・1スロットで起動し、指定した思考OFF／ONと返された推論チャンネルを照合した。3構成で各9件を収録し、合計27件がHTTP 200、使用した入力キャッシュは0だった。BFCLは4カテゴリから1件ずつ、3構成すべてで採点できた。

約60Kの予備質問で、Qwenの実入力は59,899トークン、従来版Gemmaと5L-FT12はそれぞれ60,615トークンだった。両GemmaでMTP草案の採用を観測した。ネットワーク機器のないDebian 12 VMで、各構成が出力したHumanEval/0の応答からEvalPlusの抽出器で関数を抽出し、3件とも構文を確認した。予備試験の回答は本測定の948件の集計から外す。[予備推論](../../runs/period-008-matched-quality-preflight-20261128/summary.json)／[隔離VMの抽出試験](../../runs/period-008-matched-quality-pilot-sanitize-20261128/summary.json)

## 本測定

3構成で各316件を収録し、計948件の採点が完了した。HumanEval+、BFCL、算数、短縮／約60K文書の得点と、問題ごとの合否・応答時間・出力上限をまとめた。試験用サーバーと採点VMの終了を確認した。[比較結果と再集計手順](RESULTS.md)／[問題別データ](reports/comparison.json)／[終了時のサービス状態](environment/final-service-state.json)
