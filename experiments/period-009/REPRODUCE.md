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

モデルは `assets.py` の固定リビジョンから取得する。MiniLMのSentence Transformers版は、固定リビジョンのsafetensorsと付属ファイルを `--minilm` のディレクトリに用意する。取得済みファイルを使う場合も、同じ取得マニフェストに含めて照合する。

以下はtufa15の取得済み資産とPython環境を使って測り直す例。リポジトリのルートから、新しいrun IDと作業ディレクトリを指定する。

```powershell
$EmbeddingPython = ".local/period-009/venv/Scripts/python.exe"
$EmbeddingFreshId = "period-009-embedding-rerun-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
$EmbeddingFreshRun = "runs/$EmbeddingFreshId"
$EmbeddingFreshWork = ".local/$EmbeddingFreshId"
$EmbeddingInputData = ".local/period-009/data"
$EmbeddingCollectionArgs = @(
    "--runtime", "C:/LocalLLM/bin/b12751-cuda12.4",
    "--models", "C:/LocalLLM/models",
    "--minilm", ".local/bfcl-f7-minilm-1110a24",
    "--assets", ".local/period-009/assets.json",
    "--data", $EmbeddingInputData,
    "--work", $EmbeddingFreshWork,
    "--run", $EmbeddingFreshRun,
    "--torch-overlay", ".local/period-009/torch-cu124"
)
& $EmbeddingPython -B -X utf8 scripts/new_run.py --name "tufa15 embedding repeat" `
    --period period-009 --id $EmbeddingFreshId --benchmark embedding --config configs/period009-embedding.json
if ($LASTEXITCODE) { throw "Run creation failed" }
& $EmbeddingPython -B -X utf8 benchmarks/embedding_study/collect.py all @EmbeddingCollectionArgs
if ($LASTEXITCODE) { throw "Collection failed" }
& $EmbeddingPython -B -X utf8 benchmarks/embedding_study/provenance.py `
    --run $EmbeddingFreshRun --data $EmbeddingInputData --models C:/LocalLLM/models `
    --minilm .local/bfcl-f7-minilm-1110a24 --torch-overlay .local/period-009/torch-cu124
if ($LASTEXITCODE) { throw "Asset or runtime verification failed" }
& $EmbeddingPython -B -X utf8 benchmarks/embedding_study/scoring.py all `
    --run $EmbeddingFreshRun --work $EmbeddingFreshWork --data $EmbeddingInputData
if ($LASTEXITCODE) { throw "Scoring failed" }
& $EmbeddingPython -B -X utf8 benchmarks/embedding_study/evidence.py `
    --run $EmbeddingFreshRun --work $EmbeddingFreshWork --data $EmbeddingInputData
```

`provenance.py` ではモデル・データの取得マニフェストを現物と照合し、Python実行ファイル、PyTorchのCUDAオーバーレイ、ONNX Runtimeと依存パッケージのインストール記録やネイティブライブラリを指紋付きで記録する。llama.cppのバイナリ指紋はrunの `configs/environment.json` にある。

`collect.py all` に実行バイナリのディレクトリ、モデルのディレクトリ、MiniLMのローカルスナップショット、入力キャッシュ、取得マニフェスト、作業ディレクトリ、runとPyTorch CUDAのオーバーレイを指定する。`--help` に引数を記載した。`prepare`、`timing`、`quality` は個別に実行できる。計時は入力準備と品質収集のプロセスが終了してから行う。入力条件と取得済みベクトルが一致する品質グループは同じrun内で再利用できる。日本語FAQ以降のMiniLMの品質収集ではパディングを減らすため入力をトークン数順にまとめ、ベクトルを元のデータセット順で保存する。

ベクトル収集後は `scoring.py all --run <run> --work <work> --data <data>` で順位を保存して集計する。`evidence.py --run <run> --work <work>` は保存データから再度集計し、入力・ベクトルのハッシュ、全条件の行数・指標を照合して比較表を生成する。順位表の文書ID、MIRACLの候補集合、JSTSと検索の正解ラベルも固定版データと照合する。計時は固定seedで入力抽出を再実行し、各要求のID・順序・トークン数、全反復の計時とメモリサンプルを検証する。データを別の場所に置いた場合は `--data` を使う。

`evidence.py --run <run> --work <work> --inputs-only --data <data>` は各行のID・順番と共通の長さに切り詰めた原文を固定版データと照合し、成形済みテキスト・トークン数・ファイル指紋を検証する。最終照合では `configs/prepared_inputs.json` と実際に各モデルが使用した入力の指紋を照合する。

計時の完了後、残りの品質用ベクトルはCPUとGPUで各1構成ずつ並行収集する。品質収集の設定では実行デバイスと同時に使ったデバイスを記録する。

品質収集では入力群を切り替える際に接続を張り直す。要求中にTCP接続が切れた場合は、保存位置を進める前に同じ入力を1回再送する。収集を再開する場合は、すでに完成した入力群のベクトルと指紋を利用する。

開始時のソース一式の指紋は[ソースマニフェスト](../../runs/period-009-embedding-20261129/source-manifest.json)にある。後半の収集では各起動記録の `collector_sha256` が実行時の `collect.py` の指紋。デバイス別の並行収集を導入した `bc53b536123b` と、接続切断の再送を導入した `21baa253998a` のどちらかに一致する。MiniCPMの再開時に照合したベクトルと起動記録は[中断と再開の記録](../../runs/period-009-embedding-20261129/configs/quality_recovery.json)に残した。

## データの出典とライセンス表示

評価に使ったParquet・JSONLとモデルの取得URL、固定リビジョン、バイト数、SHA-256は[資産マニフェスト](../../runs/period-009-embedding-20261129/configs/assets.json)にある。配布ファイルと成形済み本文はローカルの作業領域に保存した。Gitの採点用データには、質問・文書・ペアのID、関連度、人手評点、順位と得点を収録した。

| 評価データ | 出典と配布側のライセンス表示 |
| --- | --- |
| JaGovFaqsRetrieval | 測定に使ったMTEB固定リビジョンのメタデータはCC BY 4.0。[配布カード](https://huggingface.co/datasets/mteb/JaGovFaqsRetrieval) · [固定版のメタデータ](https://huggingface.co/api/datasets/mteb/JaGovFaqsRetrieval/revision/0726b2af53c907628067871e2e7c84e0d8e099c2) · [JMTEB論文](https://aclanthology.org/2026.lrec-1.588/) |
| JAQKET | JMTEB-liteの `test` 997問をAI王公式のVersion 1.0開発用データ2と照合し、質問IDと本文が全件一致した。AI王はこの開発セットに含まれるクイズ問題をCC BY-SA 4.0と表示している。検索対象はJMTEB-liteが用意したWikipedia由来の縮小コーパス。[JMTEB-lite固定版](https://huggingface.co/datasets/sbintuitions/JMTEB-lite/blob/dba1354c379431ce79b42e39df343978046fc032/README.md) · [AI王の出典・ライセンス](https://sites.google.com/view/project-aio/dataset) · [照合した質問ファイル](https://jaqket.s3.ap-northeast-1.amazonaws.com/data/aio_01/dev2_questions.json) |
| JSTS | JMTEB-liteの `test` 1,457組は、JGLUE v1.2.0の開発セットと全ペアのID・文面が一致した。配布形式間の人手評点の最大絶対差は1.91×10⁻⁷。JGLUEはCC BY-SA 4.0と表示している。[JGLUEの出典・ライセンス](https://github.com/yahoojapan/JGLUE#license) · [照合した開発セット](https://raw.githubusercontent.com/yahoojapan/JGLUE/v1.2.0/datasets/jsts-v1.2/valid-v1.2.json) · [JGLUE論文](https://aclanthology.org/2022.lrec-1.317/) |
| MIRACLReranking | 利用したMTEB固定版のライセンス項目は空欄。現行MTEBカードはCC BY-SA 4.0、上流のMIRACLコーパスのカードはApache-2.0と表示している。本文の出典は各言語のWikipedia。[利用した固定版](https://huggingface.co/datasets/mteb/MIRACLReranking/tree/d11a14c74e8bd448cedab0c1d9a720040535f228) · [MTEBの配布カード](https://huggingface.co/datasets/mteb/MIRACLReranking) · [上流のコーパス](https://huggingface.co/datasets/miracl/miracl-corpus) · [MIRACL論文](https://aclanthology.org/2023.tacl-1.63/) |
| Belebele | Metaの固定版カードはCC BY-SA 4.0と表示している。[配布カード](https://huggingface.co/datasets/facebook/belebele/blob/7899cdfa4e1e0d733fd77c848e2c273cb1d32be2/README.md) · [Belebele論文](https://aclanthology.org/2024.acl-long.44/) |

照合した上流ファイルのSHA-256は、JAQKET開発用データ2が `ec4938b0bb19455b69c8770a57f4f5b2baf32311295b3d1557a8bca4152189d9`、JGLUE v1.2.0のJSTS開発セットが `7c0bdcb381179f01096c635d058853d96da1e1248d23fe3f5c2beed5dc2d9b1a`。
