# CPU・GPUの速度とメモリ

2026年11月29日、tufa15で7条件を3回ずつ独立に起動し、全21回の計時が成功した。各回で10件を予熱し、日本語FAQから固定した128問を単件で、256文書を8件ずつで送った。入力上限は各モデルの特殊トークン込みで256。HTTPの要求送信からベクトル受信と検証までを同じクライアントで計った。CPUは8スレッド、GPUはCUDA0を使用した。

| 構成 | 実行先 | 単件p50 ms | 単件p95 ms | 文書/秒 | ピークRSS MiB | 専用VRAM増分ピーク MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| MiniCPM5-1B Q4_K_M | CPU | 42.79 | 126.65 | 8.01 | 1103.30 | 0.00 |
| MiniCPM5-1B Q4_K_M | GPU | 7.79 | 12.76 | 103.88 | 1064.07 | 946.71 |
| EmbeddingGemma 2 Q8_0 | CPU | 26.89 | 81.77 | 15.47 | 642.04 | 0.00 |
| EmbeddingGemma 2 Q8_0 | GPU | 11.25 | 15.35 | 302.63 | 976.27 | 542.71 |
| MiniLM・Sentence Transformers | CPU | 10.69 | 18.86 | 54.36 | 805.34 | 0.00 |
| MiniLM・Sentence Transformers | GPU | 5.72 | 10.11 | 586.87 | 1109.39 | 316.71 |
| MiniLM・FastEmbed | CPU | 4.18 | 10.05 | 68.29 | 316.40 | 0.00 |

表は試行別の指標の中央値。RSSは計測対象と子プロセスのworking setの合計、専用VRAMはGPU全体の起動前からの増分。ピークは各回の約100 ms間隔のサンプルから取った。起動前の専用VRAMは240 MiB。各回の最大値と絶対VRAM、プロセスのprivate bytes、利用可能な物理RAMも保存した。

MiniLMをCPUで使った場合、FastEmbedの一括処理量はSentence Transformersの1.26倍、単件p50は39%、ピークRSSは39%だった。先行の日本語FAQでは、MiniLMの2構成はnDCG@10が同じで、全2,048問の上位10件の集合も一致した。[日本語FAQの比較](FAQ_CHECKPOINT_20261129.md)

計時対象のIDと順番、全3,360要求の実測値とメモリサンプル、使用コマンド、集計結果は[第9期のrun](../../../runs/period-009-embedding-20261129/manifest.json)で確認できる。[再現手順](../REPRODUCE.md)
