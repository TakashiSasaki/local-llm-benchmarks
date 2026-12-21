# どの2位置も同じ分布になる三つ組の集合

[追加計画](../../experiments/period-012/TRIPLE_PLAN.md) · [英語・日本語の語彙](../../datasets/path-sets/triples-v1/aliases.json) · [数式と例](../../experiments/period-012/reports/REPRESENTATION.md)

3項目の選択を二進数で表したとき、1の個数が偶数の4行と奇数の4行を比較した。各項目の値と位置はどんな2位置を選んでも同じ個数になる。この入力で差を拾えるか、別表記でも正しい4行を選べるかを調べた。ファイルの親情報は使わない。

## 収集

[設定](manifest.json)・[実行環境](configs/runtime.json)・[入力](raw/inputs.json)・[ブロック台帳](configs/blocks.json)。語列と個別成分を同じ入力に入れ、全閉で1集合ずつ測定した。結果は4行のみ、背景が直積の100行、直積の1行変更で各96集合、全24組を混ぜた100行で52集合、外順と内順の比較用に28集合、計368集合。各データで1回の呼び出しをフックで検査した。元の24組は人工のラベルで、人間による独立した評価を受けていない。

- words で始まるNPZにレコードの番号、トークン数、呼出回数、ベクトルを収録した。各レコードの texts 順。各ブロック内で同じ文字列は初出のみ生のFP32、以降は初出との排他的論理和を取って可逆圧縮した。復元は[採点スクリプト](source/benchmarks/embedding_study/triple_analysis.py)にある。
- [集合ベクトル](summaries/vectors.npz) の phrases は全文の平均768次元。pairs は3通りの位置対のそれぞれに768次元を使う。triple は三つの位置から各平均を引いて対応を取った768次元。combined は列全体と三項の1536次元。非圧縮の三項は行どうしの内積の積で比較し、巨大な配列を保存しない。[各集合のトークン数とノルム](summaries/packing.csv)も記録した。
- [個別結果](summaries/scores.csv) の both は元から言い換えの2問とも正しい場合、reverse は言い換えから元の2問とも正しい場合、all_four はその両方。[言語別](summaries/summary.csv)・[すべての乱数シードに共通する成功数](summaries/robust.csv)を記録した。[25択](summaries/search.csv) は24組のうち特定の1組だけを反転した24集合と基準集合を使う。すべての組を同時に反転した対はこの25択には含めない。
- [順序検査](summaries/controls.csv) で reverse、shuffle、duplicate は同一の集合。inside のみ第1・第2位置を各列で交換した別の集合。

## 観測結果

三項の768次元で3シードとも順逆の全4問に成功したものは、4列だけで23/24組、96列の直積を加えて23/24組、直積の1列だけを変更すると18/24組だった。全24組を混ぜた100列では0/24組。圧縮せずに三項の内積を使うと同じ混合条件で20/24組、25択で順方向18/25、逆方向14/25に達した。圧縮の影響と、実際に100列の中で追える関係の数は別途評価する必要がある。

## オフラインでの検算

リポジトリのルートで実行する。新たにモデルを動かす場合は[再現手順](../../experiments/period-012/REPRODUCE.md)に従い別のIDを使う。

```powershell
python -B scripts/verify_path_sets.py --only triples
```
