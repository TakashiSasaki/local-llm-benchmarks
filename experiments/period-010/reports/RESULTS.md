# 第10期の埋め込み比較結果

2026年11月30日、tufa15で `text-embedding-3-small` と `text-embedding-3-large` を、第9期のローカル4構成と比較した。主比較は原文範囲を揃えて各トークナイザーで256トークン以内にした入力を使う。第9期の公表値は当時の原文範囲での参考値として参照できる。[第9期の結果](../../period-009/reports/RESULTS.md) · [第10期の全比較表と95%信頼区間](../../../runs/period-010-matched-embeddings-20261130/summaries/tables.md)

## 用途別の判断

- **日本語FAQ・知識検索の品質を優先する場合はlarge。** nDCG@10はFAQで0.7135、JAQKETで0.6562。EmbeddingGemma 2との差はFAQで+0.0965（対応あり95%信頼区間 +0.0836〜+0.1096）、JAQKETで+0.0702（+0.0506〜+0.0892）だった。通常APIの単件p50は147.10 msで、EmbeddingGemma 2 GPUは11.00 msだった。
- **多言語検索と文間類似度をtufa15で処理する場合はEmbeddingGemma 2 GPU。** MIRACLの3言語平均とBelebeleの同言語・言語間平均におけるlargeとの差の95%信頼区間はいずれも0を含んだ。JSTSではEmbeddingGemma 2が0.8579、largeが0.8377で、差は+0.0202（+0.0096〜+0.0316）だった。GPUでの8文書バッチは315.20文書/秒、専用VRAMの増分は542.71 MiBだった。
- **クラウドでFAQ検索を運用し、料金を抑える場合はsmallも候補。** 同一入力での料金はlargeの約15%で、FAQは0.6344。JAQKETとMIRACLも重視するなら、smallとlargeの品質差を考慮する。本計測の8文書バッチはsmall 48.21文書/秒、large 36.31文書/秒だった。

## 収集条件と使用量

品質は各モデル13ジョブのBatch APIで収集した。試験用の32件を本収集の件数に含め、全282,461件をモデルごとに一度ずつ送信した。応答の既定次元はsmallが1,536、largeが3,072。重複除去前の298,194評価行への対応をハッシュで照合した。最初のジョブ投入から最後のジョブの完了まで、smallは36分15秒、largeは27分26秒だった。この経過時間には投入順序、キュー待ちと処理時間が含まれる。[Batch入力の証跡](../../../runs/period-010-matched-embeddings-20261130/configs/openai-batch-inputs.json) · [行順・ベクトルの検証](../../../runs/period-010-matched-embeddings-20261130/summaries/openai-vector-audit.json)

速度は通常APIで測定した。各モデル3試行で質問128件を1件ずつ、文書256件を8件ずつ処理し、各試行の冒頭に10件をウォームアップした。tufa15のHTTPS通信、応答受信、JSONとbase64のデコードを含めた。測定要求960件とウォームアップ60件はすべて成功した。品質のBatch応答8,838要求にも再送はなかった。[同期計時の検証](../../../runs/period-010-matched-embeddings-20261130/summaries/openai-timing-audit.json)

API返却使用量は各モデルでBatch 50,014,869、通常API 153,639入力トークンだった。公開単価による合計は3.774161 USD。金額は税とクレジット適用前で、請求明細と照合する場合はプロジェクトの課金記録を参照する。[使用量と料金の再集計](../../../runs/period-010-matched-embeddings-20261130/summaries/openai-api-usage.json)

## 採点と再集計

FAQ・JAQKET・MIRACL・Belebeleの順位と、JSTSの正解スコアとコサイン類似度を保存した。検索はnDCG@10、JSTSはSpearman順位相関。モデル間の差に10,000回の対応ありブートストラップで95%信頼区間を付けた。Belebeleは共通段落IDで再標本化した。[指標・全方向のスコア・対応差](../../../runs/period-010-matched-embeddings-20261130/summaries/aggregate.json)

順位86,440行、関連度ラベル13,120行、JSTS 8,742行を固定データと照合した。保存済みの順位・ラベル・計時・使用量だけで、スコアと料金のJSONをバイト単位で再現した。送信前の原文と返却ベクトルの行列はローカル作業領域に保管し、Gitには入力群・取得・ベクトルの指紋を収録した。[照合結果](../../../runs/period-010-matched-embeddings-20261130/summaries/openai-score-audit.json) · [独立再集計の結果](../../../runs/period-010-matched-embeddings-20261130/summaries/openai-reaggregation-audit.json)
