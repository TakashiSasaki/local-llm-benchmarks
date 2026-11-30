# tufa15のローカル埋め込みとOpenAI APIの比較

第10期。共通の256トークン入力でローカル4構成を計測した。OpenAIの品質評価はBatch API、速度は同期APIで測る。[ローカル4構成の結果](reports/LOCAL_RESULTS.md) · [実験計画](PLAN.md) · [ローカル計時結果](reports/LOCAL_TIMING_20261130.md) · [ローカル品質の途中集計](reports/LOCAL_QUALITY_CHECKPOINT_20261130.md) · [runマニフェスト](../../runs/period-010-matched-embeddings-20261130/manifest.json)

## ローカル対照の再現

`benchmarks/embedding_study/matched_inputs.py` に第9期の入力キャッシュ・入力指紋・モデルとランタイムの所在地を渡す。別の作業フォルダに共通入力を生成する。試験時は第9期のPythonに隔離した `tiktoken 0.14.0` を追加し、`cl100k_base` を使用した。生成した入力群のSHA-256はrunの `configs/matched-inputs.json` と照合する。

`benchmarks/embedding_study/matched_local.py timing` は第9期と同じ質問・文書IDの順序を照合してから計時する。`matched_local.py quality` は第9期の入力とベクトルの指紋を検証し、成形後の文字列に変更がある位置だけ再埋め込みする。保存する行列は元のID順。CLIの引数は各スクリプトの `--help` で参照できる。計時と品質測定は同じrunに保存し、計時を先に行う。
