# 日本語の知識QA・類似度・再順位付けの先行評価

2026年11月29日から30日にかけて、tufa15でEmbeddingGemma 2 Q8_0とMiniCPM5-1B Q4_K_MをGPUで、MiniLMのSentence Transformers版とFastEmbed版をCPUで測定した。JAQKETは固定版の997問と65,802文書、JSTSは1,457組。4構成で共通の原文範囲を使い、特殊トークンを含めて各入力を256トークン以下にした。JAQKET文書の63,183件（96.0%）は冒頭の一部を使用した。JAQKETの質問とJSTSの文は全件が上限内に収まった。BM25も同じ原文範囲で採点した。

| 構成 | JAQKET nDCG@10 | JAQKET Recall@20 | JSTS Spearman ρ |
| --- | ---: | ---: | ---: |
| EmbeddingGemma 2・768次元 | 0.5854 | 0.7894 | 0.8579 |
| EmbeddingGemma 2・256次元 | 0.5628 | 0.7643 | 0.8585 |
| MiniCPM5-1B Q4_K_M | 0.0014 | 0.0020 | 0.5467 |
| MiniLM・Sentence Transformers | 0.0051 | 0.0191 | 0.6265 |
| MiniLM・FastEmbed | 0.0051 | 0.0191 | 0.6265 |
| 文字2-gram BM25 | 0.5037 | 0.6790 | — |

JAQKETでは768次元のEmbeddingGemma 2がBM25を0.0817上回った（対応あり95%信頼区間 0.0593〜0.1039）。EmbeddingGemma 2の768次元から256次元への短縮で、JAQKETのnDCG@10は0.0226低下した（95%信頼区間 0.0129〜0.0325）。JSTSの768次元と256次元の差は−0.0006で、95%信頼区間は−0.0029〜0.0016だった。

768次元のEmbeddingGemma 2とMiniLMの差は、JAQKETで+0.5803（95%信頼区間 0.5553〜0.6061）、JSTSで+0.2314（95%信頼区間 0.2049〜0.2603）。MiniLMの成形済みJAQKET入力では、未知トークンの割合が質問で22.2%、文書で22.5%だった。

JAQKETでは、MiniLMの2構成で997問すべての上位10件の文書と順序が一致した。nDCG@10の差と95%区間は0だった。JSTSのFastEmbedからSentence Transformersを引いた差は−0.0000021で、95%信頼区間は−0.0000226〜+0.0000114だった。両構成のJAQKET質問ベクトル997組のコサイン類似度はすべて0.999999999999以上だった。

768次元のEmbeddingGemma 2とMiniCPM5-1Bの差は、JAQKETで+0.5840（95%信頼区間 0.5588〜0.6097）、JSTSで+0.3112（95%信頼区間 0.2774〜0.3463）。JAQKETのMiniCPM5-1BとMiniLMとの差は−0.0037（95%信頼区間 −0.0076〜0.0002）だった。

MiniCPM5-1BのJAQKET文書を保存したあと、入力群の切り替え時にWinError 10053が発生した。65,802文書のベクトルの指紋を照合し、同じGPU実行設定でJAQKETの質問から収集を再開した。[再開時の照合](../../../runs/period-009-embedding-20261129/configs/quality_recovery.json)

## MIRACL日本語の再順位付け

日本語797問の固定候補各100件を再順位付けした。正解文書が候補にない96問はnDCG@10を0として平均に含めた。

| 構成 | nDCG@10 | Recall@20 |
| --- | ---: | ---: |
| EmbeddingGemma 2・768次元 | 0.6157 | 0.8347 |
| EmbeddingGemma 2・256次元 | 0.5943 | 0.8277 |
| MiniCPM5-1B Q4_K_M | 0.0484 | 0.1719 |
| MiniLM・Sentence Transformers | 0.0501 | 0.1533 |
| MiniLM・FastEmbed | 0.0501 | 0.1533 |
| 文字2-gram BM25 | 0.2994 | 0.5690 |

768次元のEmbeddingGemma 2とBM25のnDCG@10の差は+0.3163（95%信頼区間 0.2882〜0.3438）。768次元と256次元の差は+0.0215（95%信頼区間 0.0127〜0.0301）、MiniLMとの差は+0.5656（95%信頼区間 0.5397〜0.5912）だった。

MiniLMの2構成は797問すべてで上位10件の文書と順序が一致した。nDCG@10の差と95%区間は0だった。

MiniLMをCPUで動かし、JAQKETとMIRACL日本語の質問・文書から32件を再埋め込みした。保存済みの行位置とベクトルを突き合わせた最大絶対差は1.42×10⁻⁷だった。[抽出したIDと照合値](../../../runs/period-009-embedding-20261129/summaries/minilm_order_spotcheck.json)

同言語のBM25は、FAQ・JAQKET・MIRACLの3言語・Belebeleの3言語の計8条件で集計した。検索の上位100件、JSTSの全ペアのスコア、入力とベクトルの指紋を[第9期のrun](../../../runs/period-009-embedding-20261129/manifest.json)に保存した。この時点の順位表とラベルを固定版データのID、正解、候補集合と照合した。[全条件の最終結果](RESULTS.md)
