# 共通入力でのローカル4構成の比較

2026年11月30日、tufa15でローカル対照の測定と採点を完了した。同じ原文範囲と256トークン上限でOpenAI APIの2モデルを追加するための比較基準。OpenAI側の実測はAPIキーの新規作成の確認待ち。[第10期の計画](../PLAN.md)

| ローカル構成 | 日本語FAQ | JAQKET | JSTS | MIRACL 3言語 | Belebele 同言語 | Belebele 言語間 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| EmbeddingGemma 2 Q8_0 | 0.6171 | 0.5861 | 0.8579 | 0.5703 | 0.9408 | 0.9218 |
| MiniCPM5-1B Q4_K_M | 0.0769 | 0.0004 | 0.5467 | 0.0617 | 0.0774 | 0.0186 |
| MiniLM・Sentence Transformers | 0.1130 | 0.0091 | 0.6265 | 0.1856 | 0.4124 | 0.1140 |
| MiniLM・FastEmbed | 0.1130 | 0.0091 | 0.6265 | 0.1856 | 0.4124 | 0.1140 |
| 文字2-gram BM25 | 0.5956 | 0.4885 | — | 0.2366 | 0.7688 | — |

検索の値はnDCG@10、JSTSはSpearman順位相関。MIRACLの3言語とBelebeleの同言語3方向・言語間6方向は等重み平均。項目別・方向別の全スコアと95%信頼区間も保存した。[集計JSON](../../../runs/period-010-matched-embeddings-20261130/summaries/aggregate.json)

## 用途別のローカル対照

- **日本語・多言語検索の品質を優先する場合。** EmbeddingGemma 2が、測定したローカル4構成で最も高い得点を得た。JAQKETではBM25より+0.0976（対応あり95%信頼区間 +0.0752〜+0.1197）、Belebeleの言語間平均ではFastEmbed版MiniLMより+0.8078（+0.7901〜+0.8252）。GPUでの単件p50／p95は11.00／15.37 ms、8文書バッチは315.20文書/秒、専用VRAMの増分は542.71 MiBだった。
- **MiniLMの品質で足りるCPU常駐用途。** FastEmbedとSentence TransformersのnDCG@10は検索14条件すべてで一致した。JSTSの差は−0.0000021（95%信頼区間 −0.0000226〜+0.0000114）。FastEmbedは単件p50／p95 4.09／9.74 ms、73.92文書/秒、ピークRAM 330.99 MiB。Sentence TransformersのCPU条件は10.81／19.09 ms、59.47文書/秒、808.46 MiBだった。
- **MiniLMでGPU一括登録を優先する場合。** Sentence Transformersで571.55文書/秒、ピークRAM 1,107.28 MiB、専用VRAM増分304.71 MiBを測定した。

速度・メモリは固定した日本語FAQの質問・文書で測った。品質用のベクトルはGGUFの2構成がGPU、MiniLMの2構成がCPUで収集した。[7条件の計時結果](LOCAL_TIMING_20261130.md)

## 照合と再集計

298,194行分の入力を4構成で揃え、各構成で文面が変わった106,810行を再埋め込みした。全72ベクトル群の入力指紋、行順、再利用した値と再埋め込み値を照合した。順位60,200行、関連度ラベル13,120行、JSTS 5,828行を固定データと照合した。計時は21試行・3,360要求を検証した。[ベクトル監査](../../../runs/period-010-matched-embeddings-20261130/summaries/local-vector-audit.json) · [順位・ラベル監査](../../../runs/period-010-matched-embeddings-20261130/summaries/local-score-audit.json) · [計時と再集計の照合](../../../runs/period-010-matched-embeddings-20261130/summaries/local-reaggregation-audit.json)

保存した採点・計時データだけを別ディレクトリに複製し、`benchmarks/embedding_study/scoring.py aggregate` で同じ集計JSONをバイト単位で再現した。再現には第9期の固定ランタイムと本runの設定を参照する。[再現手順](../README.md)
