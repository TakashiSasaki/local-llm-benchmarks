# ローカル品質の初回集計

2026年11月30日。第10期の共通256トークン入力で、MiniCPM5-1B Q4_K_M（GPU）とMiniLMのSentence Transformers版（CPU）の日本語FAQとBelebeleを採点した。表はnDCG@10。Belebeleは質問から対応段落を探し、同言語3方向と異言語6方向を等重みで集計した。

| 構成 | 日本語FAQ | Belebele 同言語 | Belebele 言語間 |
| --- | ---: | ---: | ---: |
| MiniCPM5-1B Q4_K_M | 0.0769 | 0.0774 | 0.0186 |
| MiniLM・Sentence Transformers | 0.1130 | 0.4124 | 0.1140 |

MiniLMからMiniCPMを引いた差は、日本語FAQが+0.0361（対応あり95%信頼区間 +0.0226〜+0.0497）、Belebele同言語が+0.3349（+0.3178〜+0.3524）、言語間が+0.0954（+0.0818〜+0.1094）。Belebeleの区間は同じ段落IDをまとめて再標本化した。

両構成のFAQ・Belebele各8入力群で、入力とベクトルのSHA-256、元の行順、再埋め込みした行と再利用した行の数値を照合した。順位20,296行と関連度ラベル13,120行を、固定データのID・候補・正例と照合した。この記録は最初に揃った2構成の途中集計。[順位の生データ](../../../runs/period-010-matched-embeddings-20261130/raw/ranks) · [ベクトルの照合結果](../../../runs/period-010-matched-embeddings-20261130/summaries/local-vector-checkpoint-audit.json)

## 文字2-gram BM25の対照

共通入力の同言語8条件に第9期と同じBM25を適用した。nDCG@10は日本語FAQで0.5956、JAQKETで0.4885、MIRACLの3言語平均で0.2366、Belebeleの同言語3方向平均で0.7688だった。日本語FAQのBM25とMiniLMの差は+0.4826（対応あり95%信頼区間 +0.4637〜+0.5016）。BM25の7,720行を加え、全28,016順位行を固定候補・ID・正例と再照合した。[BM25の順位](../../../runs/period-010-matched-embeddings-20261130/raw/ranks/bm25)

## JAQKET・JSTSとMIRACL英語

両構成で、JAQKET文書65,802件のうち63,964件とMIRACL英語の文書行78,700件のうち710行を再埋め込みした。対象の質問とJSTSの文面は第9期から変わらなかったため、ベクトルを照合して再利用した。

| 構成 | JAQKET nDCG@10 | JSTS Spearman ρ | MIRACL英語 nDCG@10 |
| --- | ---: | ---: | ---: |
| MiniCPM5-1B Q4_K_M | 0.0004 | 0.5467 | 0.0718 |
| MiniLM・Sentence Transformers | 0.0091 | 0.6265 | 0.4453 |
| 文字2-gram BM25 | 0.4885 | — | 0.2301 |

MiniLMからMiniCPMを引いた差は、JAQKETが+0.0087（対応あり95%信頼区間 +0.0040〜+0.0140）、JSTSが+0.0798（+0.0418〜+0.1178）、MIRACL英語が+0.3735（+0.3490〜+0.3982）。この段階の順位31,584行、JSTS 2,914行、関連度ラベル13,120行を固定データと照合した。[ベクトルの照合結果](../../../runs/period-010-matched-embeddings-20261130/summaries/local-jaqket-checkpoint-audit.json)

## MiniCPMの全条件

MiniCPMのMIRACL nDCG@10は、日本語0.0436、英語0.0718、中国語0.0696、3言語平均0.0617だった。同じ候補に対するBM25の3言語平均は0.2366で、MiniCPMとの差は+0.1750（対応あり95%信頼区間 +0.1600〜+0.1897）。MiniCPMの全18入力群で共通入力、再計算した位置、再利用した位置とベクトルを照合した。確定済み順位は32,772行になった。[MiniCPM全入力群の照合](../../../runs/period-010-matched-embeddings-20261130/summaries/local-minicpm-audit.json)

## Sentence Transformersの全条件とEmbeddingGemma 2の初回集計

Sentence Transformers版MiniLMのMIRACL nDCG@10は、日本語0.0499、英語0.4453、中国語0.0617、3言語平均0.1856だった。MiniCPMとの差は+0.1240（対応あり95%信頼区間 +0.1130〜+0.1349）。

EmbeddingGemma 2 Q8_0（GPU、768次元）は、日本語FAQが0.6171、Belebeleの同言語3方向平均が0.9408、言語間6方向平均が0.9218だった。FAQではBM25より+0.0215（+0.0065〜+0.0362）、Belebele言語間平均ではSentence Transformers版MiniLMより+0.8078（+0.7901〜+0.8252）だった。

Sentence Transformers版MiniLMの全18入力群とEmbeddingGemma 2のFAQ・Belebeleの8入力群でベクトルの行順と値を照合した。順位44,108行とJSTS 2,914行を固定データと照合した。[ベクトルの照合結果](../../../runs/period-010-matched-embeddings-20261130/summaries/local-minilm-gemma-checkpoint-audit.json)

## EmbeddingGemma 2の全条件とFastEmbedの初回集計

EmbeddingGemma 2のJAQKETはnDCG@10が0.5861、JSTSはSpearman順位相関が0.8579だった。MIRACLのnDCG@10は日本語0.6127、英語0.5873、中国語0.5108で、3言語平均は0.5703だった。BM25との差はJAQKETで+0.0976（対応あり95%信頼区間 +0.0752〜+0.1197）、MIRACLの3言語平均で+0.3336（+0.3158〜+0.3516）。

FastEmbed版MiniLMのnDCG@10は、日本語FAQが0.1130、Belebeleの同言語3方向平均が0.4124、言語間6方向平均が0.1140だった。これら3指標のSentence Transformers版との差はいずれも0。ここまでの10,148問分のうち、上位10件の文書集合は10,147問分、並び順は10,145問分で一致した。

EmbeddingGemma 2の全18入力群とFastEmbedのFAQ・Belebeleの8入力群でベクトルの行順と値を照合した。順位57,228行、JSTS 4,371行、関連度ラベル13,120行を固定データと照合した。[ベクトルの照合結果](../../../runs/period-010-matched-embeddings-20261130/summaries/local-gemma-fastembed-checkpoint-audit.json)
