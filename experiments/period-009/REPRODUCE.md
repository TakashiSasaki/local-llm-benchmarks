# 第9期の再現手順

構成、固定リビジョン、入力上限と採点手法は[実験計画](PLAN.md)に記載した。ランナーは `benchmarks/embedding_study/` にある。実験用のPython環境、配布データ、成形後の入力、埋め込み行列は別途保存する。バイナリや大きなファイルを復元するときはrunの資産マニフェストとSHA-256を照合する。

## 採点を再集計する

Python環境の版と依存関係はrunの `configs/environment.json` を参照する。集計に使う入力は、採点対象ID・正例グレード・クラスタIDを持つ `raw/relevance.jsonl.gz`、上位100件の文書IDと得点を持つ `raw/ranks/`、JSTSのペアID・人手ラベル・コサイン類似度を持つ `raw/sts/`、各試行の個別計時とメモリサンプルを持つ `raw/timing/`。計時入力の順序は `configs/timing_selection.json` と照合する。

```powershell
$EmbeddingPython = ".local/period-009/venv/Scripts/python.exe"
$EmbeddingRun = "runs/period-009-embedding-20261129"
& $EmbeddingPython -B -X utf8 benchmarks/embedding_study/scoring.py aggregate --run $EmbeddingRun
```

`summaries/aggregate.json` に各データセット・言語条件のスコア、95%区間、速度とメモリの反復別結果が出る。区間は10,000回の対応ありブートストラップで、nDCG@10とSpearman順位相関の差を評価する。Belebeleの同じ段落に由来する質問は段落単位で再標本化する。同点では文書IDの昇順を採る。nDCGの利得は関連度ラベルの値を使う。

## 推論から再収集する

新しいrun IDを用意し、`scripts/new_run.py` に `--period period-009 --benchmark embedding --config configs/period009-embedding.json` を指定する。モデルは `assets.py` の固定リビジョンから取得する。既存のsafetensorsを使うときも、同じ取得マニフェストに含めて照合する。

`provenance.py` ではモデル・データの取得マニフェストを現物と照合し、Python実行ファイル、PyTorchのCUDAオーバーレイ、ONNX Runtimeと依存パッケージのインストール記録やネイティブライブラリを指紋付きで記録する。llama.cppのバイナリ指紋はrunの `configs/environment.json` にある。

`collect.py all` に実行バイナリのディレクトリ、モデルのディレクトリ、MiniLMのローカルスナップショット、入力キャッシュ、取得マニフェスト、作業ディレクトリ、runとPyTorch CUDAのオーバーレイを指定する。`--help` に引数を記載した。`prepare`、`timing`、`quality` は個別に実行できる。計時は入力準備と品質収集のプロセスが終了してから行う。入力条件と取得済みベクトルが一致する品質グループは同じrun内で再利用できる。日本語FAQ以降のMiniLMの品質収集ではパディングを減らすため入力をトークン数順にまとめ、ベクトルを元のデータセット順で保存する。

ベクトル収集後は `scoring.py all --run <run> --work <work> --data <data>` で順位を保存して集計する。`evidence.py --run <run> --work <work>` は保存データから再度集計し、入力・ベクトルのハッシュ、全条件の行数・指標を照合して比較表を生成する。順位表の文書ID、MIRACLの候補集合、JSTSと検索の正解ラベルも固定版データと照合する。計時は固定seedで入力抽出を再実行し、各要求のID・順序・トークン数、全反復の計時とメモリサンプルを検証する。データを別の場所に置いた場合は `--data` を使う。

`evidence.py --run <run> --work <work> --inputs-only --data <data>` は各行のID・順番と共通の長さに切り詰めた原文を固定版データと照合し、成形済みテキスト・トークン数・ファイル指紋を検証する。最終照合では `configs/prepared_inputs.json` と実際に各モデルが使用した入力の指紋を照合する。

計時の完了後、残りの品質用ベクトルはCPUとGPUで各1構成ずつ並行収集する。品質収集の設定では実行デバイスと同時に使ったデバイスを記録する。

品質収集では入力群を切り替える際に接続を張り直す。要求中にTCP接続が切れた場合は、保存位置を進める前に同じ入力を1回再送する。収集を再開する場合は、すでに完成した入力群のベクトルと指紋を利用する。
