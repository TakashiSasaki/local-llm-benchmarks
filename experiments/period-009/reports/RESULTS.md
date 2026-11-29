# tufa15でのテキスト埋め込み比較

2026年11月29日〜30日。MiniCPM5-1B Q4_K_M、EmbeddingGemma 2 Q8_0、all-MiniLM-L6-v2のSentence Transformers版とFastEmbed版を比較した。検索・再順位付けはnDCG@10、文間類似度はSpearman順位相関を用いた。[実験計画](../PLAN.md) · [比較表とBelebeleの全9方向](../../../runs/period-009-embedding-20261129/summaries/tables.md)

## tufa15での使い分け

- **日本語のFAQ・知識QA、日英中の言語間検索、日本語の文間類似度。** EmbeddingGemma 2 Q8_0の768次元を採用する。品質を優先してGPUを使える場合はCUDA0に全層配置する。GPU測定の単件p50／p95は11.25／15.35 ms、8文書の一括処理で302.63文書/秒、ピークRSSは976.27 MiB、専用VRAMの増分は542.71 MiBだった。CPUで運用する場合は26.89／81.77 ms、15.47文書/秒、642.04 MiB。品質用のベクトルを得た実行先はGPU。
- **英語中心でCPU常駐の負荷を抑える検索。** 英語MIRACLのnDCG@10 0.4454で足りる場合はMiniLMのFastEmbed版を使う。EmbeddingGemma 2は同じ候補で0.5871、得点差は+0.1417（95%信頼区間 +0.1220〜+0.1614）。同じMiniLMをCPUで使う場合、FastEmbedの単件p50／p95は4.18／10.05 ms、68.29文書/秒、ピークRSSは316.40 MiB。Sentence Transformers版は10.69／18.86 ms、54.36文書/秒、805.34 MiBで、FastEmbedは一括処理量が1.26倍、単件p50とRSSは約39%だった。速度は日本語FAQの固定負荷で測定した値。
- **MiniLMで文書を一括登録する場合。** GPUを使えるならSentence Transformers版で586.87文書/秒を測定した。ピークRSSは1,109.39 MiB、専用VRAM増分は316.71 MiB。単件応答の速さを優先するCPU常駐には、同じ負荷でp50が4.18 msだったFastEmbedが向く。
- **保存領域に余裕が少ない日英中の索引。** EmbeddingGemma 2の先頭256次元を再正規化して使う。float32の生ベクトルは1件3,072バイトから1,024バイトへ減る。768次元に比べ、nDCG@10はJAQKETで0.0226、MIRACLの3言語平均で0.0160、Belebeleの言語間6方向平均で0.0177低下した。256次元は収集済みベクトルからの後処理であり、速度・実行時メモリの測定値は768次元の出力に対するもの。

## 品質差

同一の質問または文ペアを対応させ、固定seedで10,000回再標本化した95%信頼区間を付けた。Belebeleは同一段落に由来する質問をまとめ、言語をまたいで同じ段落IDを再標本化した。以下は主な比較。全構成の組み合わせ別の差・区間、補助指標、同点数は[再集計結果](../../../runs/period-009-embedding-20261129/summaries/aggregate.json)にある。

EmbeddingGemma 2の768次元は、文字2-gram BM25より日本語FAQで+0.0214（95%信頼区間 +0.0061〜+0.0361）、JAQKETで+0.0817（+0.0593〜+0.1039）、MIRACLの3言語平均で+0.3327（+0.3145〜+0.3509）だった。JSTSは0.8579。MiniCPMの `last` pooling構成は、JAQKETで0.0014、MIRACLの3言語平均で0.0647、Belebeleの言語間6方向平均で0.0181だった。EmbeddingGemma 2とMiniCPMの言語間平均差は+0.9052（+0.8908〜+0.9188）。

Belebeleの言語間6方向平均はEmbeddingGemma 2の768次元が0.9233、MiniLMの両構成が0.1112だった。平均差は+0.8121（95%信頼区間 +0.7944〜+0.8295）。英語同士はそれぞれ0.9467と0.9145だった。

### 同じMiniLMをFastEmbedで動かした場合

FAQ、JAQKET、MIRACLの3言語、Belebeleの9方向を合わせた14条件のすべてで、FastEmbedとSentence TransformersのnDCG@10が一致した。全13,120問分で上位10件の文書集合が一致し、並び順も13,118問分で一致した。順序が異なったのはFAQとBelebeleの英語→中国語で各1問。JSTSのFastEmbedからSentence Transformersを引いた差は−0.0000021（95%信頼区間 −0.0000226〜+0.0000114）だった。速度差は、各モデルの配布ファイルとランタイムを合わせた構成間の差として扱う。[質問ベクトルと上位10件の照合](../../../runs/period-009-embedding-20261129/summaries/minilm_parity.json)

## tufa15の実行条件と読み方

AMD Ryzen 9 7940HS（8コア16スレッド）、約31.2 GiB RAM、NVIDIA GeForce RTX 4070 Laptop GPU（8,188 MiB）、Windowsのバランス電源プランを使用した。GGUFの実行はllama.cpp b12751（コミット `532d67426`、CUDA 12.4）。Sentence TransformersはPyTorch 2.6.0+cu124、FastEmbedはONNX Runtime 1.32.0のCPUExecutionProvider。固定したFastEmbed構成はCPU計時のみ。予定した7条件を3回ずつ実行し、全21試行を測定した。[実行環境と指紋](../../../runs/period-009-embedding-20261129/configs/environment.json) · [速度測定の詳細](TIMING_CHECKPOINT_20261129.md)

速度は日本語FAQから選んだ同じ128問の単件応答と256文書の8件バッチをループバックHTTPで測った。表は各試行の指標の中央値。RAMはプロセス木のピークworking set、VRAMはGPU全体の起動直前からの専用メモリ増分を約100 ms間隔で測った。起動前の専用VRAMは240 MiB。採点時の32件バッチは品質用の設定で、速度の値は8件バッチの条件での実測値。

全構成に同じ原文範囲を渡し、前置きと特殊トークンを含めて256トークン以内とした。JAQKETの65,802文書中63,183文書は冒頭の一部を使用した。MiniLMのMIRACL文書で未知トークンが占める率は日本語22.13%、英語0.01%、中国語56.88%。長い文書の扱いと語彙の適合が異なるデータに結果を適用するときは、これらの入力条件も考慮する。MIRACLは各問100件の固定候補を再順位付けし、候補内に正例がない質問も0として集計した。Belebeleでは質問から該当段落を検索する。[固定入力の指紋と集計](../../../runs/period-009-embedding-20261129/configs/prepared_inputs.json)

MiniCPMの品質収集中にWindowsの接続切断が1件発生した。完成済みのJAQKET文書65,802件のベクトルの指紋を照合し、同じモデル・実行設定でJAQKET質問から再開した。再開後に残りの入力群を収集し、保存済みの全入力群を監査した。[中断と再開の記録](../../../runs/period-009-embedding-20261129/configs/quality_recovery.json)

## 保存データと再現

上位100件の文書IDと得点、関連度ラベル、JSTSのペアごとの類似度と人手評点、各HTTP要求の計時、試行中のメモリサンプルをrunに保存した。順位73,320行、JSTS 7,285行、計時3,360要求を照合した。保存した採点・計時ファイルだけで独立に2回再集計し、95%信頼区間を含む集計JSONがバイト単位で一致することを確認した。モデル・データの版、ランタイムの指紋と起動引数、全入力群の指紋から収集の条件を確認できる。[runマニフェスト](../../../runs/period-009-embedding-20261129/manifest.json) · [再現手順とデータの出典](../REPRODUCE.md)
