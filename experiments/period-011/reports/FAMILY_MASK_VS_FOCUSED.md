# 句内マスクと focused の比較 ― jaguar の語義と色・動物の言い換え

`toyota, jaguar, ford` と `dog, jaguar, cat` を入力すると、句内マスクは両方で `jaguar` を動物と判定した。`focused` は前者で車、後者で動物と判定した。色と動物の対応を保存した言い換えが近くなったのは、両方式とも2組中1組だった。 [今回の測定値](../../../runs/period-011-family-mask-vs-focused-20261130/summary.json)

## jaguar はどの語義に近いか

車と動物について `jaguar` で始まる英文を各3文用意した。各文の `jaguar` に当たるトークンを平均・正規化し、語義ごとに3ベクトルを平均・再正規化したものを参照ベクトルとした。表は集合内の `jaguar` の本文トークンだけを取り出し、各参照ベクトルとのコサイン類似度を計算した結果。各集合は6通りの並べ方の平均を示す。判定は6通りすべてで一致した。 [参照文と入力](../../../datasets/set-semantics/v1/probes.json) · [参照ベクトル](../../../runs/period-011-family-mask-vs-focused-20261130/raw/anchors.npz)

| 方式 | 入力 | 車の語義 | 動物の語義 | 車 − 動物 | 近い語義 |
|---|---|---:|---:|---:|---|
| 通常のテキスト | `jaguar` 単独 | 0.931750 | 0.966241 | −0.034491 | 動物 |
| 句内マスク | `toyota, jaguar, ford` | 0.918885 | 0.949134 | −0.030249 | 動物 |
| 句内マスク | `dog, jaguar, cat` | 0.918044 | 0.954475 | −0.036431 | 動物 |
| focused | `toyota, jaguar, ford` | 0.973216 | 0.903545 | +0.069670 | 車 |
| focused | `dog, jaguar, cat` | 0.890979 | 0.964227 | −0.073248 | 動物 |

単独の `jaguar` はもともと動物寄りだった。句内マスクでは「車 − 動物」が単独語に比べて車文脈で +0.004242、動物文脈で −0.001940 だけ動いた。文脈の効果は期待した向きだが、車文脈でも順位を逆転させる大きさには達しなかった。また、車文脈で車への類似度、動物文脈で動物への類似度はいずれも単独時より低かった。`focused` で動物文脈の識別差が広がったのも、主に車への類似度が下がったためだった。 [単独語のベクトル](../../../runs/period-011-family-mask-vs-focused-20261130/raw/standalone-jaguar.json)

## 色と動物の対応を言い換えても照合できるか

元の集合は `white dog / black cat / yellow jaguar`。白と黒に対応する動物を入れ替えた集合は `white cat / black dog / yellow jaguar`。同じ二つの言い換え候補を各集合に照合した。

| 候補 | 集合全体の言い換え |
|---|---|
| 白い犬・黒い猫に対応 | `a pale canine / a dark feline / a golden jaguar` |
| 白い猫・黒い犬に対応 | `a pale feline / a dark canine / a golden jaguar` |

前回と同じ列挙順で集合全体の768次元ベクトルを比較した。表の差は「入力と同じ対応を保つ候補」へのコサイン類似度から「対応を入れ替えた候補」への類似度を引いた値。入力を組み替えると正解候補も逆になる。事前の判定基準は差が +0.000010 を超えること。 [前回の設定](../configs/focused-pilot.json) · [今回の設定](../configs/family-mask-vs-focused.json)

| 方式 | 入力の対応 | 同じ対応 | 入れ替えた対応 | 差 | 選ばれた対応 |
|---|---|---:|---:|---:|---|
| 句内マスク | 白い犬・黒い猫 | 0.855825 | 0.861201 | −0.005376 | 白い猫・黒い犬 |
| 句内マスク | 白い猫・黒い犬 | 0.860913 | 0.855247 | +0.005667 | 白い猫・黒い犬 |
| focused | 白い犬・黒い猫 | 0.928939 | 0.929023 | −0.000084 | 白い猫・黒い犬 |
| focused | 白い猫・黒い犬 | 0.930075 | 0.929854 | +0.000221 | 白い猫・黒い犬 |

どちらも両入力で `a pale feline / a dark canine / a golden jaguar` に近かった。白い猫・黒い犬の入力に切り替えると、この候補の優位幅は句内マスクで 0.000291、`focused` で 0.000137 増した。元の実験で句内マスクは色を組み替えた集合同士を区別できたが、この言い換え対で正しい対応を両方向に照合するには至らなかった。結果の範囲は今回の英語表現に限られる。 [組み替えだけを調べた実験](FAMILY_GEOMETRY.md)

## 測定条件と再採点

2026年11月30日に Google の `embeddinggemma-2` の同じ重みで、両方式をローカルで再推論した。CPU・FP32、4スレッド、eager attention、タスクプロンプトなし。`family_mask` は句ごとに位置番号を振り直し、20局所層で句の所属をマスクに反映し、4全域層で全句が互いを参照する。`focused` は各要素を順番に中心にして埋め込む。今回の `focused` の全14配列と参照ベクトルの全3配列は前回の保存値と要素単位で完全一致した。 [実行環境](../../../runs/period-011-family-mask-vs-focused-20261130/configs/runtime.json) · [前回の結果](../../../runs/period-011-focused-set-20261130/summary.json)

リポジトリのルートから次のコマンドで、保存したベクトルを再採点できる。単独語の追加対照は `--method text` に `jaguar` を1件渡して取得した。同じ語義参照ベクトルに対し、保存した `members.jaguar` のコサインを計算した。 [句内マスクのベクトル](../../../runs/period-011-family-mask-vs-focused-20261130/raw/family_mask.npz) · [focused のベクトル](../../../runs/period-011-family-mask-vs-focused-20261130/raw/focused.npz)

```powershell
.local/period-009/venv/Scripts/python.exe -B benchmarks/embedding_study/set_pilot.py --run period-011-family-mask-vs-focused-20261130 --rescore
```
