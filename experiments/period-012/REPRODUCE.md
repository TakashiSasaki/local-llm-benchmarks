# 第12期の再現手順

以下はリポジトリのルートで実行する。保存済み run は変更しない。新たな測定を行うときは別のIDを採る。表のオフライン検算とモデルの再実行を分けた。

## 保存済みの結果を検算する

Python 3.12.16、NumPy 2.5.5 を使用した。11本の run（測定9本と再解析2本）は [検算用スクリプト](../../scripts/verify_path_sets.py) から順に読み込む。単独の CPU 環境でも実行できる。外部API、MCP へのアクセス、モデルのロードは行わない。生の配列は pickle を無効にして読む。

```powershell
python -B scripts/verify_path_sets.py
python -B scripts/verify_path_sets.py --only masks
python -B scripts/export_path_example.py --check
python -B benchmarks/embedding_study/path_tables.py --check
python -B -m unittest tests.test_path_sets tests.test_sequence_triples -v
```

最初のコマンドは固定入力の SHA-256、各runにあるソーススナップショットのハッシュ、保存された生データ、再計算したCSVと要約の一致を検査する。モデルのチェックポイントそのもののハッシュは新規推論の起動時に確認する。再採点は同じ NumPy と線形代数ライブラリでの同一性を検査するため、別のビルドやCPUでは下位ビットの差で一致しないことがある。マスクの単体テストには PyTorch と Transformers も必要。

この端末の実行環境は `.local/period-009/venv/Scripts/python.exe`。以下のCLI例で環境を有効化していない場合は、先頭の python をそのインタープリターに置き換える。

## 小さな入力で自分のベクトルを得る

モデルファイルはリポジトリ外。ローカルの Google EmbeddingGemma 2 のテキストバックボーンを使う。モデルの固定リビジョンは `f9972ac22e696a105c482202646979e33e4b5a1e`。[ファイル別のハッシュ](configs/paths.json) と [実行時の設定](../../runs/period-012-paths-20261221/configs/runtime.json) を参照。

```powershell
$ModelDirectory = "../models/embeddinggemma-2-hf-f9972ac"
$Examples = "datasets/path-sets/examples-v1"
python -B benchmarks/embedding_study/path_encoder.py --model-dir $ModelDirectory --kind words --method lower-06 --input "$Examples/words.json"
python -B benchmarks/embedding_study/path_encoder.py --model-dir $ModelDirectory --kind path --method parent-13 --input "$Examples/paths.json"
python -B benchmarks/embedding_study/path_association.py --model-dir $ModelDirectory --input "$Examples/paths.json"
python -B benchmarks/embedding_study/hierarchy_embedding.py --model-dir $ModelDirectory --input "$Examples/paths.json" --include-stems
python -B benchmarks/embedding_study/triple_study.py --model-dir $ModelDirectory --input "$Examples/triples.json"
```

- JSON は空でない文字列の配列を複数持つ配列。例は [語列](../../datasets/path-sets/examples-v1/words.json) と [パス](../../datasets/path-sets/examples-v1/paths.json)。文字列はファイル内容や実在性を調べずに使う。成分に区切り文字を含めない。ファイル名の先頭から拡張子直前までを切り出す統合版は、トークン境界と一致しない場合に明示的に停止する。
- `path_encoder.py` は768次元のパス別等重みと全トークン平均を同じ出力から得る。`closed`、`open`、`lower-06`、`upper-13`、`balanced-06`、パス専用の `parent-24` などが使える。数は開くブロックの数であり、層番号ではない。
- `path_association.py` は各パスと個別成分を全閉で独立にまとめて処理する。`hierarchy_embedding.py` は同じ親の中で全層を開き、個別成分だけは全閉。後者で `--include-stems` を付けると各ファイル名の文脈つき表現を返す。パスの平均、所属を表す対応、両者の結合は別々に保存する。対応に使える分岐がない場合は対応部分だけがゼロになる。異なる方式や異なる次元のベクトル間で直接コサインを取らない。
- `triple_study.py` は[三つ組の集合](../../datasets/path-sets/examples-v1/triples.json)に対応する。各列を3項目に固定し、列の平均・二項の全3対・三項・列平均と三項の結合を返す。組の全列で同じ値しか取らない位置がある場合は三項部分がゼロになり得る。
- 1集合につきモデル本体を1回呼ぶ。上限は合計8,192トークンで、実際の測定範囲は各runの summary に記録する。上限内でも長い入力ではメモリ消費が大きくなる。CPU・4スレッド・eager・FP32、評価モードで実行。測定用コレクターでは重みの勾配も無効にした。

### 親の中だけ上21層を開き、jaguar の意味を調べる

下の Python 例はリポジトリのルートで実行する。配布した12本の例の先頭は `/data/red/jaguar.txt`。判定のための語義参照と単独時の基準は使い回せる。 `parent_depth` には完全重複を除いた成分列を渡し、判定対象を先頭行の `<単語>.txt` にする。各集合のモデル本体の呼び出しは1回。異なる2文脈の測定にはそれぞれ1回かかる。

```python
from pathlib import Path
import sys, json, numpy as np, torch
sys.path.insert(0, "benchmarks/embedding_study")
from path_encoder import PathEncoder
from path_metrics import unit
from set_encoder import SetEncoder
from sibling_study import parent_depth

torch.set_num_threads(4)
encoder = PathEncoder(SetEncoder(Path("../models/embeddinggemma-2-hf-f9972ac")))
encoder.backbone.requires_grad_(False)
items = json.loads(Path("datasets/path-sets/examples-v1/paths.json").read_bytes())
rows = [tuple(x) for x in items]
with np.load("runs/period-012-paths-20261221/raw/references.npz", allow_pickle=False) as refs:
    car, animal = unit(unit(refs["ref_jaguar"]).mean(axis=1))
alone = encoder.encode(rows[:1], "closed", target=(0, "jaguar"))
offset = unit(alone.target.numpy()) @ (car - animal)

result = parent_depth(encoder, rows, "jaguar", "upper", 21)
group = result.vectors[0].numpy()
score = unit(result.target.numpy()) @ (car - animal)
print(group.shape, float(score), float(score - offset))

other = list(rows)
for i in [1, 2, 3, 4, 6, 7, 8, 9]:
    a, b, t = rows[i]
    other[i] = (a, "blue" if b == "red" else "red", t)
new = parent_depth(encoder, other, "jaguar", "upper", 21)
print(float(unit(new.target.numpy()) @ (car - animal) - offset))
```

`group` がパスを等重みで合成した768次元の集合表現。語義には `result.target` を使う。この例では元の車名のとき、車と動物のコサイン差は +0.02948、単独基準からの差は +0.06577。手がかりだけを入れ替え、動物名を赤に移すと基準からの差は −0.02636 になる。上下の比較は `"upper", 21` を `"lower", 6` などに変えて行う。

### 実在名の100本を試す

Transformers 5.24.1 のパッケージで50ディレクトリから選んだ100ファイルについて、[100列の入力](reports/examples/paths.json)、[1本の768次元ベクトル](reports/examples/embedding.json)、[順序・所属を変えた比較用のベクトルと距離](reports/examples/comparisons.json)を用意した。元の測定からFP32の値をそのまま取り出しており、足し合わせ直した値を使っていない。先頭はパッケージ内のルートを表す。実ファイルもモデルも不要で内容を確認できる。

```powershell
python -B scripts/export_path_example.py --check
python -B scripts/export_path_example.py --output .local/period-012-example
python -B benchmarks/embedding_study/path_encoder.py --model-dir $ModelDirectory --kind path --method closed --input experiments/period-012/reports/examples/paths.json
```

最後の1行だけは再推論する。出力の `set` が embedding.json の内容に対応する。トークンは合計1,892。comparisons.json の base は元の入力、reverse は一覧を逆順にしたもの、pair は先頭2件の末尾を交換、rotate は全件の末尾を循環移動、inside は各列の第2・第3成分を交換した例。書き換えた後のパスの実在性は問わない。block と0始まりの row が元のNPZでの保存位置を示す。

## ローカル測定を新しいrunでやり直す

Windows 上では実行中の二重起動を防ぐためバイト範囲のロックを使う。6回の収集は一つずつ実行する。例は第12期が open の間のもの。閉じた後は新しい期とIDを使う。

```powershell
$ModelDirectory = "../models/embeddinggemma-2-hf-f9972ac"
$Config = "experiments/period-012/configs"
$Scripts = "benchmarks/embedding_study"
$Stamp = Get-Date -Format yyyyMMdd-HHmmss
$Run = "period-012-paths-repeat-$Stamp"
python -B scripts/new_run.py --period period-012 --id $Run --benchmark path-sets --harness transformers --type benchmark --name "Path sets repeat" --config "$Config/paths.json"
python -B "$Scripts/path_study.py" --run $Run --model-dir $ModelDirectory
python -B "$Scripts/path_analysis.py" --run $Run --mode score
python -B "$Scripts/path_analysis.py" --run $Run --mode verify
python -B "$Scripts/path_analysis.py" --run $Run --mode finalize
```

次の3本は主測定の保存済み参照を再利用する。既定では配布済みの主測定の references.npz を固定しており、同じチェックポイントか、同じバイト列かを検査する。完全に新規の参照を使うときは設定ファイルをコピーし、reference_run と reference_sha256 をその測定に合わせる。圧縮コンテナーのハッシュだけが違う場合でも配列と実行条件を確認する。

```powershell
$Packed = "period-012-packed-repeat-$Stamp"
python -B scripts/new_run.py --period period-012 --id $Packed --benchmark path-relations --harness transformers --type benchmark --name "Path component packing repeat" --config "$Config/one-pass.json"
python -B "$Scripts/one_pass_study.py" --run $Packed --model-dir $ModelDirectory
python -B "$Scripts/one_pass_analysis.py" --run $Packed --mode score
python -B "$Scripts/one_pass_analysis.py" --run $Packed --mode verify
python -B "$Scripts/one_pass_analysis.py" --run $Packed --mode finalize

$Joint = "period-012-joint-repeat-$Stamp"
python -B scripts/new_run.py --period period-012 --id $Joint --benchmark path-joint --harness transformers --type benchmark --name "Joint path context repeat" --config "$Config/joint.json"
python -B "$Scripts/one_pass_study.py" --run $Joint --model-dir $ModelDirectory
python -B "$Scripts/joint_analysis.py" --run $Joint --mode score
python -B "$Scripts/joint_analysis.py" --run $Joint --mode verify
python -B "$Scripts/joint_analysis.py" --run $Joint --mode finalize

$Sibling = "period-012-sibling-repeat-$Stamp"
python -B scripts/new_run.py --period period-012 --id $Sibling --benchmark sibling-depth --harness transformers --type benchmark --name "Sibling depth repeat" --config "$Config/sibling.json"
python -B "$Scripts/sibling_study.py" --run $Sibling --model-dir $ModelDirectory
python -B "$Scripts/sibling_analysis.py" --run $Sibling --mode score
python -B "$Scripts/sibling_analysis.py" --run $Sibling --mode verify
python -B "$Scripts/sibling_analysis.py" --run $Sibling --mode finalize

$Transfer = "period-012-transfer-repeat-$Stamp"
python -B scripts/new_run.py --period period-012 --id $Transfer --benchmark sense-transfer --harness transformers --type benchmark --name "New English targets" --config "$Config/transfer.json"
python -B "$Scripts/transfer_study.py" --run $Transfer --model-dir $ModelDirectory
python -B "$Scripts/transfer_analysis.py" --run $Transfer --mode score
python -B "$Scripts/transfer_analysis.py" --run $Transfer --mode verify
python -B "$Scripts/transfer_analysis.py" --run $Transfer --mode finalize
```

語列の三つ組の測定はそれ単体で実行できる。

```powershell
$Triple = "period-012-triples-repeat-$Stamp"
python -B scripts/new_run.py --period period-012 --id $Triple --benchmark sequence-triples --harness transformers --type benchmark --name "Three fields repeat" --config "$Config/triples.json"
python -B "$Scripts/triple_study.py" --run $Triple --model-dir $ModelDirectory
python -B "$Scripts/triple_analysis.py" --run $Triple --mode score
python -B "$Scripts/triple_analysis.py" --run $Triple --mode verify
python -B "$Scripts/triple_analysis.py" --run $Triple --mode finalize
```

中断時だけ同じ収集コマンドに `--resume` を加える。既に記録されたブロックは SHA-256 を検査して継続する。入力、コレクター、モデルや実行環境が変わった場合は別の run にする。収集の終了と目的を満たしたかは別で、complete でも outcome が partial の場合がある。

## MCP と再解析

[現行機能の調査](../../runs/period-012-embedding-mcp-paths-20261221/README.md)、[エンジン変更後の照合](../../runs/period-012-embedding-mcp-recheck-20261221/README.md)、[個別成分のジョブ](../../runs/period-012-component-binding-20261221/README.md) に要求の再構成、再取得方法、応答の保存場所を記載した。新しいクライアントで取り直す場合は古い layout_id とジョブIDを使い回さず、エンジンごとに記録する。生ベクトルはリトルエンディアン float32 の Base64。計算は両実装を分ける。

[256候補の再解析](../../runs/period-012-path-retrieval-20261221/README.md) は2本の記録を入力する。別の測定結果を使う場合は `configs/retrieval.json` を複製し source_runs とモデルハッシュを更新する。新規runの benchmark は path-retrieval、harness は offline-numpy。採点時に kind を replay として記録する。`benchmarks/embedding_study/retrieval_analysis.py` の score、verify、finalize を順に実行する。

[集合ベクトル1本からの語義判定](../../runs/period-012-set-readout-20261221/README.md) は統合検証の完了後に行う。下の例は保存済みの統合検証を使う。別の統合検証の出力を使う場合は [設定](configs/readout.json) を複製し、source_run と source_sha256 の全項目を更新してから新規 run を作成する。

```powershell
$Readout = "period-012-readout-repeat-$Stamp"
python -B scripts/new_run.py --period period-012 --id $Readout --benchmark set-readout --harness offline-numpy --type benchmark --name "Read one vector per set" --config "$Config/readout.json"
python -B "$Scripts/readout_analysis.py" --run $Readout --mode score
python -B "$Scripts/readout_analysis.py" --run $Readout --mode verify
python -B "$Scripts/readout_analysis.py" --run $Readout --mode finalize
```

## 表と図の再生成

[数値表](reports/TABLES.md) は各runのCSVと設定から作る。保存済みの表をそのまま残して再生成する場合は以下のとおり。

```powershell
python -B benchmarks/embedding_study/path_tables.py --output .local/period-012-tables.md
```

Matplotlib 3.10.8 と日本語フォントを使用した。以下では別の出力先に書く。

```powershell
python -B benchmarks/embedding_study/path_plot.py --font C:/Windows/Fonts/meiryo.ttc --dest .local/period-012-rebuilt-figures --main runs/period-012-paths-20261221/summaries --one runs/period-012-association-one-pass-20261221/summaries --relation runs/period-012-component-binding-20261221/summaries --retrieval runs/period-012-path-retrieval-20261221/summaries --joint runs/period-012-joint-paths-20261221/summaries --siblings runs/period-012-sibling-depth-20261221/summaries --triples runs/period-012-sequence-triples-20261221/summaries --transfer runs/period-012-sense-transfer-20261221/summaries
```

各図の元になるCSVは同じrun内にある。出力例を含む[結果](reports/RESULTS.md)と[数式・解釈](reports/REPRESENTATION.md)も参照。
