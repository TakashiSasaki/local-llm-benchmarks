# tufa15での埋め込み品質・速度比較

2026年11月29日。tufa15で3モデル・4構成の埋め込みを比較する。日本語FAQと知識QAの検索、日本語の文間類似度、日本語・英語・中国語（簡体字）の文書検索を測る。1件ずつの質問と文書の一括登録を想定し、応答時間、処理量、必要なRAM・VRAMも測る。

## ゴール

tufa15でMiniCPM5-1B Q4_K_M、EmbeddingGemma 2 Q8_0、all-MiniLM-L6-v2のSentence Transformers版とFastEmbed版を、同じ原文と256トークンの共通上限で比較する。日本語FAQ・知識QA検索、JSTSの文間類似度、MIRACLの同言語再順位付け、Belebeleの日・英・中（簡体字）9方向の検索で品質を測る。検索はnDCG@10、類似度はSpearman順位相関を主指標とし、品質差の95%信頼区間を出す。CPUと対応するGPU条件で、単件応答時間のp50・p95、一括処理の文書数/秒、ピークRAM・VRAMを測る。同じMiniLMの2構成では、FastEmbedを使ったときのCPU速度と検索品質の変化を確かめる。

用途ごとに、品質・速度・メモリの実測値からtufa15で採用する構成を判断する。順位表と計時結果を揃え、差が不確かな箇所や測定できなかった条件には根拠を添える。モデル・データ・ランタイムの版と指紋、実行設定、検索順位と計時の生データ、再集計スクリプト、結論を第9期に保存する。保存データから比較表を再集計できることを確認し、実験記録をコミットした時点で完了とする。

## 評価指標の根拠

| 用途 | 研究で使われる指標と測るもの |
| --- | --- |
| コーパスからの検索 | nDCG@10は上位10件の順位と関連度を評価する。Recall@Kは上位K件に含まれた正解文書の割合、MRR@Kは最初の正解の逆順位の平均で、圏外は0とする。MTEBはnDCG@10を主指標にし、MIRACLはRecall@100も公式指標に使う。 |
| 既定候補の再順位付け | MTEBの初版はMAPを主指標とする。個々の正解が現れた順位までの適合率を平均する指標。今回採用するMIRACLRerankingでは公開タスク定義に合わせてnDCG@10を主指標とする。 |
| 文間類似度 | コサイン類似度と人手ラベルのSpearman順位相関を主に使う。 |
| 分類・クラスタリング・対訳文探索 | それぞれaccuracyやF1、V-measure、F1などを使う。 |

この計画では検索、再順位付け、文間類似度を評価する。各得点にコーパスと関連度ラベルの版を付け、tufa15の計時・メモリ測定値も報告する。[MTEB論文](https://aclanthology.org/2023.eacl-main.148/)／[JMTEB論文](https://aclanthology.org/2026.lrec-1.588/)／[MIRACL論文](https://aclanthology.org/2023.tacl-1.63/)／[MMTEB論文](https://proceedings.iclr.cc/paper_files/paper/2025/hash/fc0e3f908a2116ba529ad0a1530a3675-Abstract-Conference.html)

## 比較する構成

| 構成 | ランタイムと埋め込みの取り方 |
| --- | --- |
| OpenBMB MiniCPM5-1B Q4_K_M | llama.cpp。公開された因果言語モデルに `last` poolingを適用して、1入力1ベクトルを取り出す。質問と文ペアは本文、文書はタイトルがあれば本文の前に改行で連結する。実際に使った終端トークン、次元、正規化を記録する。 |
| ggml-org EmbeddingGemma 2 Q8_0 | llama.cpp。テキスト用GGUFの既定pooling・射影を使い、768次元を確認する。質問は `task: question answering \| query: {question}`、文書は `title: {title} \| text: {passage}` とし、タイトルが空なら `none` を入れる。JSTSは両文を `task: sentence similarity \| query: {content}` とする。 |
| all-MiniLM-L6-v2（Sentence Transformers） | 第4期のBFCLで使用した固定済みsafetensorsを使う。質問・文ペアに接頭辞を付けず、文書はMiniCPMと同じ連結方法。パディングを除く平均poolingとL2正規化で384次元を取り出す。 |
| all-MiniLM-L6-v2（FastEmbed） | QdrantのFastEmbedとONNX Runtimeの `CPUExecutionProvider`。Qdrant配布のONNXとトークナイザーを使う。Sentence Transformersと同じ成形済みテキストを渡し、パディングを除く平均poolingとL2正規化で384次元を取り出す。 |

指定量子化の2構成と、同じMiniLMを選んだ2つの実行構成を比べる。MiniLMは配布元が英語用としている。日本語と中国語では未知トークン率、ベクトルの同順位、順位分布も記録する。MiniLMの2構成は配布形式とトークナイザー一式の指紋を記録し、同一入力に対するベクトルと検索順位を照合する。測定された速度差はモデルファイルとランタイムを含む構成全体の差として解釈する。[OpenBMBのモデルカード](https://huggingface.co/openbmb/MiniCPM5-1B/blob/ac83f813ba7da263c51a9f3ec37c2072597e54af/README.md)／[Googleのモデルカードと用途別プレフィックス](https://huggingface.co/google/embeddinggemma-2/blob/f9972ac22e696a105c482202646979e33e4b5a1e/README.md)／[MiniLMのモデルカード](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/blob/1110a243fdf4706b3f48f1d95db1a4f5529b4d41/README.md)／[FastEmbedの実装](https://github.com/qdrant/fastembed/blob/v0.9.1/fastembed/text/pooled_normalized_embedding.py)

| ファイル | 取得リビジョン | バイト数 | SHA-256 |
| --- | --- | --- | --- |
| [MiniCPM5-1B-Q4_K_M.gguf](https://huggingface.co/openbmb/MiniCPM5-1B-GGUF/tree/5385560dd3e232bcc3577fd9442c332cad2facbd) | `5385560dd3e232bcc3577fd9442c332cad2facbd` | 688,065,920 | `81b64d05a23b17b34c475f42b3e72fbde62d4b92cc34541f7a8031d0752deafa` |
| [embeddinggemma-2-Q8_0.gguf](https://huggingface.co/ggml-org/embeddinggemma-2-GGUF/tree/6ea3e3a309d12a4779cfda98b8c19800d2d5da71) | `6ea3e3a309d12a4779cfda98b8c19800d2d5da71` | 309,855,456 | `2188ac1deca4b77dffefd603c2776a9d76d9d74ec01841392982ebb840b09135` |
| [all-MiniLM-L6-v2のsafetensors](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/1110a243fdf4706b3f48f1d95db1a4f5529b4d41) | `1110a243fdf4706b3f48f1d95db1a4f5529b4d41` | 90,868,376 | `53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db` |
| [Qdrantのall-MiniLM-L6-v2用model.onnx](https://huggingface.co/Qdrant/all-MiniLM-L6-v2-onnx/tree/d13954661f83248295ba75c1ed411eef3b7b936e) | `d13954661f83248295ba75c1ed411eef3b7b936e` | 90,387,630 | `bbd7b466f6d58e646fdc2bd5fd67b2f5e93c0b687011bd4548c420f7bd46f0c5` |

MiniLMのsafetensorsは手元にあり、同じ固定版から384次元のCPUベクトルが得られた第4期の記録がある。計画作成時に確認したGGUFの指紋は配布メタデータの値。実測前に手元のファイルを照合し、必要な分を固定リビジョンから取得する。FastEmbedはWindows x64のPython 3.12、FastEmbed 0.9.1、ONNX Runtime 1.32.0を起動候補にし、依存版を固定する。トークナイザーを含めて同じONNXスナップショットを渡し、実効上限が256トークンであることを確認する。[第4期のMiniLM起動記録](../period-004/BFCL_F7_EXECUTION.md)／[第4期のEmbeddingGemma 2記録](../period-004/reports/GEMMA_EMBEDDING_DUAL_GPU_ROUTER_20261122.md)／[FastEmbedのリリース履歴](https://github.com/qdrant/fastembed/releases)／[ONNX Runtimeの配布ファイル](https://pypi.org/project/onnxruntime/1.32.0/#files)

## 評価データ

| 用途 | 固定するデータ | 主指標 | 補助指標 |
| --- | --- | --- | --- |
| 日本語FAQ検索 | [JaGovFaqsRetrievalの固定版](https://huggingface.co/datasets/mteb/JaGovFaqsRetrieval/tree/0726b2af53c907628067871e2e7c84e0d8e099c2)のtest。質問2,048件、文書22,794件 | nDCG@10 | Recall@5・@20、MRR@10 |
| 日本語知識QAの文書検索 | [JMTEB-liteの固定版](https://huggingface.co/datasets/sbintuitions/JMTEB-lite/blob/dba1354c379431ce79b42e39df343978046fc032/README.md)のJAQKET。testの質問997件、配布コーパス65,802件 | nDCG@10 | Recall@5・@20、MRR@10 |
| 日本語の文間類似度 | 同じJMTEB-liteのJSTS test、1,457ペア | コサイン類似度と人手評価のSpearman順位相関 | ペアごとの類似度、同順位・異常値の件数 |
| 同じ言語での文書再順位付け | [MIRACLRerankingの固定版](https://huggingface.co/datasets/mteb/MIRACLReranking/tree/d11a14c74e8bd448cedab0c1d9a720040535f228)のdev全件。日本語・英語・中国語のそれぞれで、配布の候補集合と人手の関連度ラベルを使う | 言語別nDCG@10、3言語の等重み平均 | MAP@10、MRR@10、Recall@100 |
| 質問と文書の言語を変えた検索 | [Belebeleの固定版](https://huggingface.co/datasets/facebook/belebele/tree/7899cdfa4e1e0d733fd77c848e2c273cb1d32be2)のtest。日本語 `jpn_Jpan`、英語 `eng_Latn`、中国語 `zho_Hans` の各900問と488文書 | 言語の組み合わせ別nDCG@10 | Recall@5・@20、MRR@10、同じ文書言語での得点差 |
| tufa15での運用 | 日本語の質問128件、文書256件を固定 | 1件の質問のp50・p95、8文書一括の文書数/秒 | 起動時間、入力トークン数/秒、ピーク専用VRAM、プロセスのピークRAM、ベクトルの次元・保存容量 |

JAQKETは `jaqket-query/test` と `jaqket-corpus/corpus` を使う。公開の縮小版コーパスは難しい負例を含む。JSTSは `jsts/test` を使う。FAQとJAQKETの検索対象は合計88,596文書、質問は3,045件。測定前に各スプリットの行数、ID、関連度ラベル、ファイル指紋を照合する。[FAQの配布メタデータ](https://datasets-server.huggingface.co/size?dataset=mteb%2FJaGovFaqsRetrieval)／[JMTEB-liteの作成方法](https://huggingface.co/datasets/sbintuitions/JMTEB-lite/blob/dba1354c379431ce79b42e39df343978046fc032/README.md)

### 多言語評価の手順

- **MIRACL。** 母語話者の関連度判定が付いた言語別検索を、MTEBが配布する候補リスト `top_ranked` と `qrels` で再順位付けする。MMTEBが採る候補縮小の考え方を、tufa15で実行可能な固定候補の評価に取り入れる。固定版は日797問・英787問・中391問で各100候補。配布ラベルで正解候補がない日96問・英82問・中121問の指標は0とし、全問で平均する。言語ごとに題材と正解集合が異なるため、同一内容での言語差の検証にはBelebeleを使う。[MIRACL論文](https://aclanthology.org/2023.tacl-1.63/)／[MMTEBの候補縮小手法、付録C.1.2](https://proceedings.iclr.cc/paper_files/paper/2025/file/fc0e3f908a2116ba529ad0a1530a3675-Paper-Conference.pdf#page=44)／[MTEBのタスク定義](https://github.com/embeddings-benchmark/mteb/blob/main/mteb/tasks/reranking/multilingual/miracl_reranking.py)
- **Belebele。** MMTEBの検索タスクにならい、質問から対応する読解用の段落を検索する。MTEBの検索実装と同じく段落を `link` で重複除去し、質問の照合には `(link, question_number)` を使う。固定版から3言語で一致する900質問IDと488文書IDを確認済み。1つの質問言語につき3つの文書言語それぞれを全件検索する。表では質問→文書の順に表し、同じ言語の3条件と異なる言語の6条件のそれぞれで等重み平均を出す。たとえば英語の文書集合を固定して、日本語→英語と英語→英語の差を同じ質問IDで測る。4択の選択肢や正答文字列は埋め込み入力に含めない。3言語9方向での第9期の検索得点として報告する。[Belebele論文](https://aclanthology.org/2024.acl-long.44/)／[MTEBの検索実装](https://github.com/embeddings-benchmark/mteb/blob/main/mteb/tasks/retrieval/multilingual/belebele_retrieval.py)

| Belebeleの配布ファイル | 確認したSHA-256 |
| --- | --- |
| `data/jpn_Jpan.jsonl` | `c5cc2184b7468196ea8a1c37382ab9e80640edd410266a381a42a05cbc0d2605` |
| `data/eng_Latn.jsonl` | `15af884c2b5994fdc71199e79d553a1864b08ce1b31894aa87f6be925a064a31` |
| `data/zho_Hans.jsonl` | `f3b7915eaa27e44225979ffd38708c5beee63d28bea27a91253e5fe68e2fa147` |

## 実行手順

1. **動作確認。** GGUFの2構成はローカルCUDA版llama.cpp b12751を候補にする。MiniCPMはまず `llama-embedding --pooling last` で日本語のベクトル抽出を試し、サーバーの単件と配列も確認する。ビルド更新が必要ならGGUFの両構成で同じ版を検証する。MiniLMの2構成はそれぞれの固定ファイルからローカルで読み込む。全構成で次元・入力順・有限性・非ゼロ、単件と一括での一致、実際のCPU/GPU配置を確認する。MiniLM同士は日・英・中の固定サンプルでトークンID列、ベクトルのコサイン類似度、検索上位10件の一致を確かめる。
2. **入力と採点を確定。** モデル固有のプレフィックスと特殊トークンを含め、各構成で**計256トークン以内**になる共通の文字位置で長文を調整する。根拠はMiniLMの配布設定。原文、使用した範囲、構成ごとの成形後の実トークン数、切り詰められた質問・正解文書の件数を保持する。採点対象の言語別に未知トークンと切り詰めを集計する。予備調整には固定例とJAQKETのvalidationを使い、採点前に候補、pooling、入力、正規化、採点器の版を登録する。[固定llama.cppの埋め込みCLI仕様](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/examples/embedding/README.md)／[llama-server仕様](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/tools/server/README.md)
3. **品質を測る。** GGUFの2構成はCUDA0全層、MiniLMの2構成はCPUを基準にする。全モデルの元の次元のベクトルをL2正規化し、float32内積で候補全件に順位を付ける。同点は文書ID順。日本語検索と多言語の同言語条件は文字2-gramのBM25（NFKC・casefold、k1=1.2、b=0.75）も同じ候補・質問で測る。言語間検索には原文の質問を使用する。EmbeddingGemma 2は容量の参考として先頭256次元を再度L2正規化して採点する。重複する文書・質問は言語と成形済み入力が同じ場合にベクトルを再利用する。取得後に言語ごとの候補数と文書500件の処理量から全体所要時間を見積もる。[Googleの次元短縮手順](https://huggingface.co/google/embeddinggemma-2#3-matryoshka-dimension-truncation)
4. **差と不確かさを出す。** 構成間の得点差は同じ質問IDを対応させ、10,000回のブートストラップ（seed 20261129）で95%区間を出す。MIRACLの平均は言語内で質問を再標本化する。Belebeleは同じ段落に由来する質問をまとめ、全言語・全構成で同一の `link` を再標本化して言語間の得点差を出す。JSTSは同じ文ペアを再標本化する。区間が0を含むときは差の方向を未確定と記録する。失敗時の上位文書と得点も残す。
5. **速度とメモリを測る。** GGUFの2構成とSentence TransformersのMiniLMはCPUのみ・CUDA0全層の2条件を別々に起動する。MiniLMのCUDAが動作しない場合は実行時のエラーを残す。FastEmbedはCPUのみ。CPU条件は8スレッドを指定し、FastEmbedは1プロセスでワーカーを増やさない。llama.cppの初期候補は1スロット・コンテキスト2,048・論理バッチ2,048・物理バッチ1,024。入力配列が実効上限内に収まることを予備試験で確認する。各条件を3回独立起動し、条件の順番は反復ごとに固定seedで変える。電源設定とスレッド数を照合する。各起動で10件予熱し、同じ質問128件を1件ずつ、同じ文書256件を8件ずつ32要求で測る。
6. **計時範囲を揃える。** 入力を送信してからベクトルを受信するまでの時間を、同じループバックHTTPクライアントで測る。llama-serverの `/v1/embeddings` とPythonの同形式のベンチマーク用アダプターを候補にする。共通のHTTP経路が成立しない条件では実際の経路と計時区間を記録する。ロード時間と検索時間は個別に測る。専用VRAMと空き物理RAMはロード前と実行中に採取し、プロセスのピークworking setとprivate bytesを記録する。元の次元とEmbeddingGemma 2の256次元で、ベクトル容量の実ファイル量とfloat32の理論量を記録する。
7. **保存と照合。** バイナリ・Python依存・ONNX providerの版と設定、モデルとトークナイザーの指紋、データとラベルの版、実入力、計時ログ、問題ごとの上位文書IDと得点、再集計スクリプトを第9期のrunに保存する。大きなモデル、配布データ、ベクトル行列はリポジトリ外に置き、入手先または保存先と指紋を記録する。公開用にはデータのライセンスと引用元を明記する。順位とIDから集計を再現できること、試験プロセスの終了を確認してコミットする。

計画の初版では公開資料、配布メタデータ、Belebeleの言語間ID対応と手元のMiniLMの指紋を確認した。

## 予備試験と実測条件

2026年11月29日にtufa15上で、第9期の固定モデルと全データセットを取得、照合した。llama.cppは既設のb12751でMiniCPMとEmbeddingGemma 2がGPUで動作した。MiniCPMの `last` poolingとEmbeddingGemma 2の既定poolingの単件・配列応答から、有限で非ゼロのベクトルを得た。Sentence TransformersとFastEmbedもCPUで384次元を返した。WindowsのCUDA 12.4に対応するPyTorch 2.6.0の構成でSentence TransformersのGPU動作を確認し、今回のCPU・GPU測定の両方に同じPyTorchビルドを使用する。

1スロットの予備試験では配列の各要素を順次処理した。GGUFの速度測定は8文書が同時に処理できる8スロット・総コンテキスト4,096、論理・物理バッチ各2,048で実行する。品質収集は32入力ずつ、32スロット・総コンテキスト16,384、論理・物理バッチ各8,192。両方でプロンプトキャッシュを無効にし、特殊トークン込み256トークンの入力に対するサーバー側の処理トークン数を照合する。全構成で既定の次元のベクトルを返すHTTPの `/v1/embeddings` を使い、FastEmbedとSentence TransformersにはローカルのHTTPアダプターを使用する。
