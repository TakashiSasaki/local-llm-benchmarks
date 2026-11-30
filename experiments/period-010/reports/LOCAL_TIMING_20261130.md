# 共通入力でのローカル計時

2026年11月30日、tufa15でローカル4構成を第9期と同じCPU・GPUの7条件で再測定した。第10期の共通入力を使い、質問128件と文書256件のID・順序を第9期と一致させた。入力のうち質問1件、文書81件の原文範囲を256トークンの共通上限に合わせて短縮した。

各条件を独立に3回起動した。固定した先頭10問で予熱後、128の単件要求と、8文書ずつの32要求をループバックHTTPで計時した。表は反復別の統計値の中央値。RAMはプロセス木のピークworking set、VRAMは起動前からの専用VRAM増分のピーク。7条件の21試行・3,360要求について、入力ID・順序・トークン数、応答時間の記録とメモリサンプルを照合した。

| 構成 | 実行先 | 単件p50 ms | 単件p95 ms | 文書/秒 | ピークRAM MiB | 専用VRAM増分 MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| MiniCPM5-1B Q4_K_M | CPU | 43.20 | 136.69 | 8.28 | 1096.32 | 0.00 |
| MiniCPM5-1B Q4_K_M | GPU | 7.58 | 13.18 | 105.30 | 1063.75 | 946.71 |
| EmbeddingGemma 2 Q8_0 | CPU | 28.66 | 79.67 | 18.06 | 626.43 | 0.00 |
| EmbeddingGemma 2 Q8_0 | GPU | 11.00 | 15.37 | 315.20 | 975.73 | 542.71 |
| MiniLM・Sentence Transformers | CPU | 10.81 | 19.09 | 59.47 | 808.46 | 0.00 |
| MiniLM・Sentence Transformers | GPU | 5.67 | 9.86 | 571.55 | 1107.28 | 304.71 |
| MiniLM・FastEmbed | CPU | 4.09 | 9.74 | 73.92 | 330.99 | 0.00 |

この時点の値はローカル対照の計時結果。短縮行の再埋め込みとOpenAI API側の計測は第10期の後続工程に記録する。[計時の集計JSON](../../../runs/period-010-matched-embeddings-20261130/summaries/local-timing.json) · [要求別の生データ](../../../runs/period-010-matched-embeddings-20261130/raw/timing) · [共通入力の指紋](../../../runs/period-010-matched-embeddings-20261130/configs/matched-inputs.json)
