# 第12期　順序のある列を要素とする集合の埋め込み

100本のファイルパスをまとめたとき、一覧の順序は捨てたい。一方で、ディレクトリ名の順番や、どの名前がどのファイルに結び付いていたかは残したい。さらに、同じ名前でも近くにあるファイルによって異なる意味を持ち得る。この三つを別々に測り、最後に同じ100本で同時に検査した。

**[実測結果と図](reports/RESULTS.md)**　·　[全方式の数値表](reports/TABLES.md)　·　[表現の定義と仕組み](reports/REPRESENTATION.md)　·　[再現とCLI](REPRODUCE.md)

**[Embedding MCP の検証](reports/EMBEDDING_MCP.md)**　·　[実装担当者へ渡せる改善依頼](EMBEDDING_MCP_PROMPT.md)

実在の名前を使った一例をモデルなしで開ける。[100パスの入力](reports/examples/paths.json)・[全閉の768次元ベクトル](reports/examples/embedding.json)・[5条件の比較](reports/examples/comparisons.json)

## どう調べたか

| 検査 | 何を変えたか | 計画 | データ |
|---|---|---|---|
| 位置とマスク | 4～100本の外順、内部順、所属、語義、主題。語列の主客も比較 | [主計画](PLAN.md) | [ローカル測定](../../runs/period-012-paths-20261221/README.md) |
| MCP | 件数・規則数、語義、親グループ、手動マスク | [主計画](PLAN.md) | [初回](../../runs/period-012-embedding-mcp-paths-20261221/README.md)・[エンジン変更後](../../runs/period-012-embedding-mcp-recheck-20261221/README.md) |
| 遠い成分の対応 | 共通の中間階層と98本の背景を加える | [追加計画](RELATION_PLAN.md) | [英語・日本語](../../runs/period-012-component-binding-20261221/README.md) |
| 一括処理の検算 | 完全パスと成分を1回で処理して単独入力と照合。同じ親への参照を全層で許可する対照も検査 | [検算計画](ONE_PASS_PLAN.md) | [ローカル測定](../../runs/period-012-association-one-pass-20261221/README.md) |
| 多数の所属の検索 | 256候補、1対だけ違う25択、別の入力群での事前補正 | [検索計画](RETRIEVAL_PLAN.md)・[追試](QUERY_PLAN.md) | [独立ベクトルの再解析](../../runs/period-012-path-retrieval-20261221/README.md) |
| 一つのベクトルでの両立 | 100本の中で語義の手がかりと末尾の所属を独立に反転し、4択で検索 | [統合計画](JOINT_PLAN.md) | [ローカル測定](../../runs/period-012-joint-paths-20261221/README.md) |
| 語義の読み出し | 既知の場所について、集合ベクトル1本だけで語義を選ぶ。対象語を単独語に置換する対照つき | [読み出し計画](READOUT_PLAN.md) | [統合検証の再解析](../../runs/period-012-set-readout-20261221/README.md) |
| 語列の高次の対応 | 全位置のペア数が等しい三つ組。英日24組を含む100列で検索 | [三つ組の計画](TRIPLE_PLAN.md) | [ローカル測定](../../runs/period-012-sequence-triples-20261221/README.md) |
| 同じ親の中での深さ | 上下48通りの語義判定と別の手がかり。100本での照合と語ごとの判定基準も検査 | [親内の計画](SIBLING_PLAN.md) | [ローカル測定](../../runs/period-012-sibling-depth-20261221/README.md) |
| 新しい多義語24語 | 親内の12語で選んだ条件と語ごとの補正を、判定対象を変えて100本で再検証 | [転移の計画](TRANSFER_PLAN.md) | [ローカル測定](../../runs/period-012-sense-transfer-20261221/README.md) |

主計画は収集前に固定した。後続の追加計画は前の測定から得た仮説の探索である。意味の異なる語の組を標本として扱い、順列や乱数シードの反復を独立例として水増ししない。生成した例は [datasets/path-sets](../../datasets/path-sets/README.md) を参照。

[第11期](../period-011/README.md) の `focused` は要素を一つずつ中心にして複数回推論する。今回の主要な方法は各集合を1回で処理する。前回の短い句と今回のパスで、入力形式や採点用の例が違うので、数値の単純な順位付けは行わない。ローカルの Google EmbeddingGemma 2 は前回と同じ重みを固定し、CPU、FP32、4スレッド、プロンプトなしで使用した。別実装であるMCPとは別集計した。
