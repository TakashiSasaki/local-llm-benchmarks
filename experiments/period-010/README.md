# tufa15のローカル埋め込みとOpenAI APIの比較

第10期。共通の256トークン入力で、ローカル4構成とOpenAIの埋め込み2モデルを比較した。OpenAIの品質はBatch API、速度は通常APIで測定した。[最終結果](reports/RESULTS.md) · [全比較表](../../runs/period-010-matched-embeddings-20261130/summaries/tables.md) · [実験計画](PLAN.md) · [ローカル4構成の結果](reports/LOCAL_RESULTS.md) · [runマニフェスト](../../runs/period-010-matched-embeddings-20261130/manifest.json)

## ローカル対照の再現

`benchmarks/embedding_study/matched_inputs.py` に第9期の入力キャッシュ・入力指紋・モデルとランタイムの所在地を渡す。別の作業フォルダに共通入力を生成する。試験時は第9期のPythonに隔離した `tiktoken 0.14.0` を追加し、`cl100k_base` を使用した。生成した入力群のSHA-256はrunの `configs/matched-inputs.json` と照合する。

`benchmarks/embedding_study/matched_local.py timing` は第9期と同じ質問・文書IDの順序を照合してから計時する。`matched_local.py quality` は第9期の入力とベクトルの指紋を検証し、成形後の文字列に変更がある位置だけ再埋め込みする。保存する行列は元のID順。CLIの引数は各スクリプトの `--help` で参照できる。計時と品質測定は同じrunに保存し、計時を先に行う。

## OpenAI側の収集と保存

`benchmarks/embedding_study/openai_study.py prepare` は入力18群のSHA-256と評価IDの対応を再照合し、重複除去した入力をSHA-256順に並べて送信ファイルを作る。`measure` は全入力のうち先頭32件をモデルごとにBatch APIへ先行送信し、同期計時を行う。試験ジョブの応答モデル、既定次元、件数、使用量を照合できたモデルから残りのジョブを投入する。送信入力とベクトルはローカル作業領域に、各送信ファイルのハッシュ、ジョブの時刻・状態とリクエストごとの使用量はrunに保存する。`batch` は保存済みジョブの続きから処理し、返却ベクトルが揃ったら `materialize` で元の入力順に戻す。[Batch入力の検証記録](../../runs/period-010-matched-embeddings-20261130/configs/openai-batch-inputs.json)

同期計時はモデルごとに3試行。試行ごとに接続を作り、ウォームアップ後は同一HTTPSセッションを再利用する。要求の送信・応答受信・JSONとbase64のデコードを計時に含める。試行中のRAMは要求間にクライアントのRSSをサンプリングする。依存バージョンと生データはrunに保存する。[通常APIの予定入力](../../runs/period-010-matched-embeddings-20261130/configs/openai-timing-input-accounting.json)

6試行の計時960要求とウォームアップ60要求を固定ID・予定トークン数と照合した。両モデルとも1モデル当たり153,639トークンで、HTTPエラーや再試行はなかった。[同期計時の検証記録](../../runs/period-010-matched-embeddings-20261130/summaries/openai-timing-audit.json)

`benchmarks/embedding_study/scoring.py aggregate` には保存された順位、JSTS、正解ラベル、計時ログを渡す。`openai_evidence.py` は固定データに対する順位とラベルの照合、リクエスト別使用量からの料金再計算に使う。
