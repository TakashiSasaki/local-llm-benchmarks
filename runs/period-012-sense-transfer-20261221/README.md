# 100本に入れた新しい24語で語義を再検証する

[事前の比較条件](../../experiments/period-012/TRANSFER_PLAN.md)　·　[新しい24語](../../datasets/path-sets/transfer-v1/senses.json)　·　[親内での条件選択](../period-012-sibling-depth-20261221/README.md)

各語に2個の意味と、各4個の具体的なファイル名、各3文の参照文を用意した。対象は常に赤の親に固定し、手がかりだけを青の親と入れ替える。別の枝の90本は同じ。1集合につき1回の推論で、英語24語×2文脈×10条件＝480回。判定には対象語の射影後ベクトルを使う。比較用に参照文144文と、語ごとの基準用に単独パス24本を別に埋めた。

## データと採点

- [設定](manifest.json)・[実行環境](configs/runtime.json)・[入力](raw/inputs.json)・[収集台帳](configs/blocks.json)。各NPZの ids が入力の samples を参照し、内部の ids が strings の各パスを参照する。1ブロック12集合同一条件。パスの平均と全トークン平均を sets の0番・1番に、対象語を targets に、24層の末尾での対象スパン平均を layers に保存した。tokens と calls でトークン数と推論回数を照合する。
- [参照文と単独パス](raw/references.npz) は ref_ と layers_ が3文ずつ、single_ と single_layers_ が対象1本の出力。末尾に語を付けたキーで取り出す。補正は単独の値を引くので、既知の語とその参照を必要とする。
- [無補正と単独補正の比較](summaries/summary.csv) の both は両方向正解の語数、directions は48問の正解数、shift はAの手がかりの方がBの手がかりより相対的にAへ近づいた語数。[語ごとの値](summaries/thresholds.csv) と [変わった語](summaries/changes.csv) から、改善と悪化を個別に追える。
- [各層](summaries/layers.csv) には同じ層の参照に対するコサイン差、[対照](summaries/controls.csv) には全閉時の単独出力との距離および開く前の差を保存した。

## 観測結果

前の12語で条件を選んだ上14層では単独パスの値を引くと両文脈正解は5/24語から16/24語になった。上21層の無補正は12/24語、上23層の単独補正は18/24語。全条件を横断した最高値は上21層の補正ありで19/24語だった。結果を見た後の最高値と、事前に指定した組み合わせの結果を分ける。

外部文脈を許す前の層では両側の状態が一致した。対象語の全閉と単独パスの差は最大1.17×10⁻⁶以下だった。処理した100本は1,170～1,177トークン。正解数は集合ベクトルの検索精度とは異なる。

## オフラインでの検算

リポジトリのルートで実行する。新たにモデルを動かす場合は[再現手順](../../experiments/period-012/REPRODUCE.md)に従い別のIDを使う。

```powershell
python -B scripts/verify_path_sets.py --only transfer
```
