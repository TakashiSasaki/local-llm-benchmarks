# MiniCPM5-1BとEmbeddingGemma 2の埋め込み比較

2026年11月29日。tufa15で日本語の質問から関連文書を検索する用途を主に評価する。**正解文書を上位に置けるか、文の意味の近さを順位づけできるか、質問1件や文書の一括登録に何秒・何バイト使うか**を測る。MTEBでは検索と文間類似度を別のタスクとして扱っており、この比較も用途別の指標で報告する。[MTEB論文](https://aclanthology.org/2023.eacl-main.148/)／[JMTEB論文](https://aclanthology.org/2026.lrec-1.588/)

## 比較する構成

| 構成 | 埋め込みの取り方 |
| --- | --- |
| OpenBMB MiniCPM5-1B Q4_K_M | 公開された因果言語モデルから、llama.cppの `last` poolingで1入力1ベクトルを取り出す構成を試す。質問と文ペアは本文、文書はタイトルがあればタイトルと本文を改行で連結する。実際に使った終端トークン、次元、正規化を記録する。 |
| ggml-org EmbeddingGemma 2 Q8_0 | テキスト用GGUFでモデル既定のpooling・射影を使用し、768次元を確認する。検索はGoogleの質問応答用の質問・文書プレフィックス、JSTSは文類似度プレフィックスを両文に適用する。 |

この主比較は、指定されたMiniCPMの量子化と、同じPCで以前に使ったEmbeddingGemma 2 Q8_0を組み合わせた運用構成の比較。質問・タイトル・本文のデータを共通にし、実際に付けたプレフィックスは構成ごとに記録する。GGUFと量子化、pooling、プレフィックスの組を結果名に含める。[OpenBMBのモデルカード](https://huggingface.co/openbmb/MiniCPM5-1B/blob/ac83f813ba7da263c51a9f3ec37c2072597e54af/README.md)／[Googleのモデルカードと用途別プレフィックス](https://huggingface.co/google/embeddinggemma-2/blob/f9972ac22e696a105c482202646979e33e4b5a1e/README.md)／[tufa15のEmbeddingGemma 2記録](../period-004/reports/GEMMA_EMBEDDING_DUAL_GPU_ROUTER_20261122.md)

EmbeddingGemma 2では質問を `task: question answering | query: {question}`、文書を `title: {title} | text: {passage}` とし、タイトルが空なら `none` を入れる。JSTSは各文を `task: sentence similarity | query: {content}` とする。

配布元で以下のファイル指紋を確認した。標準のモデル置き場と以前の配置先を確認した時点では対象GGUFが見つからなかったため、実測時に一致する手元のファイルを探し、必要な分を固定リビジョンから取得する。

| ファイル | 取得リビジョン | バイト数 | SHA-256 |
| --- | --- | ---: | --- |
| [MiniCPM5-1B-Q4_K_M.gguf](https://huggingface.co/openbmb/MiniCPM5-1B-GGUF/tree/5385560dd3e232bcc3577fd9442c332cad2facbd) | `5385560dd3e232bcc3577fd9442c332cad2facbd` | 688,065,920 | `81b64d05a23b17b34c475f42b3e72fbde62d4b92cc34541f7a8031d0752deafa` |
| [embeddinggemma-2-Q8_0.gguf](https://huggingface.co/ggml-org/embeddinggemma-2-GGUF/tree/6ea3e3a309d12a4779cfda98b8c19800d2d5da71) | `6ea3e3a309d12a4779cfda98b8c19800d2d5da71` | 309,855,456 | `2188ac1deca4b77dffefd603c2776a9d76d9d74ec01841392982ebb840b09135` |

## 評価データと指標

| 用途 | 固定するデータ | 主指標 | 補助指標 |
| --- | --- | --- | --- |
| 日本語FAQ検索 | [JaGovFaqsRetrievalの固定版](https://huggingface.co/datasets/mteb/JaGovFaqsRetrieval/tree/0726b2af53c907628067871e2e7c84e0d8e099c2)。公開testの質問2,048件とコーパス22,794件 | nDCG@10 | Recall@5・@20、MRR@10 |
| 日本語知識QAの文書検索 | [JMTEB-liteの固定版](https://huggingface.co/datasets/sbintuitions/JMTEB-lite/blob/dba1354c379431ce79b42e39df343978046fc032/README.md)のJAQKET。testの質問997件と配布コーパス65,802件 | nDCG@10 | Recall@5・@20、MRR@10 |
| 日本語の文間類似度 | 同じJMTEB-liteのJSTS test、1,457ペア | コサイン類似度と人手評価のSpearman順位相関 | 文ペアごとの類似度、同順位・異常値の件数 |
| tufa15での運用 | 同一の質問128件と文書256件から成る固定の計時セット | 1件の質問のp50・p95応答時間、8文書一括の文書数/秒 | 起動時間、入力トークン数/秒、ピーク専用VRAM、最小空きRAM、ベクトルの次元・保存容量 |

nDCG@10は上位10件で関連度が高い文書ほど上に来たかを測る。Recall@KはK件までに拾えた正解文書の割合、MRR@10は最初の正解が何位だったかを見る。類似度では、人がより似ていると判定した文ペアに高い類似度がつくかを測る。QA検索と類似度の得点を個別に報告する。[MTEBの採点方法](https://aclanthology.org/2023.eacl-main.148.pdf#page=4)／[JSTSの定義](https://github.com/yahoojapan/JGLUE#jsts)

FAQの分母は `mteb/JaGovFaqsRetrieval` 配布版の件数を使う。QA検索は `jaqket-query/test` と `jaqket-corpus/corpus`、文間類似度は `jsts/test` を使う。JMTEB-liteのJAQKETコーパスは難しい負例を含む公開の縮小版。測定前に取得した各スプリットの行数、質問ID、文書ID、関連度ラベル、ファイル指紋を照合する。検索コーパスは合計88,596文書、質問は3,045件。予備試験で文書500件の実測処理量を使い、コーパス全体の処理時間を見積もる。[FAQの配布メタデータ](https://datasets-server.huggingface.co/size?dataset=mteb%2FJaGovFaqsRetrieval)／[JMTEB-liteの作成方法](https://huggingface.co/datasets/sbintuitions/JMTEB-lite/blob/dba1354c379431ce79b42e39df343978046fc032/README.md)

## 実行手順

1. **動作確認。** 同じローカルCUDA版llama.cpp b12751を候補にする。MiniCPMはまず `llama-embedding --pooling last` で日本語のベクトル抽出を試す。llama-serverの文書は埋め込み専用モードを専用モデル向けとしているため、MiniCPMでHTTPを使う場合も単件と配列で別途確認する。両モデルについて、入力順に一定次元の有限・非ゼロベクトルが返ること、同じ文字列の単件と一括でほぼ同じベクトルが得られること、CPU/GPUの実配置とエラー時の応答を確認する。サーバーが両方で成立すれば `/v1/embeddings` を使う。MiniCPMがCLIでのみ成立した場合は、同じllama.cppライブラリの埋め込み経路を両方で確認して共通計時を組む。ビルドの更新が必要なら両方で同じ新しいビルドを検証する。共通経路が成立しなかった条件は単独の動作結果と計時範囲を記録する。[固定llama.cppのサーバー仕様](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/tools/server/README.md)／[llama-embeddingの仕様](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/examples/embedding/README.md)
2. **入力を確定。** 検索の比較には同じ質問、タイトル、本文、候補集合を使う。成形後の特殊トークンを含めて両構成が各512トークン以内になる共通の文字位置で長文を事前に調整する。切り詰めた箇所、件数、影響を受けた正解文書と質問を記録する。llama.cppが実際に使ったトークン数と切り詰めの有無を照合する。予備調整には固定した例とJAQKETのvalidationを使い、testの得点を見る前に入力、pooling、正規化、採点設定を登録する。
3. **品質を測る。** 両方をCUDA0全層で起動して元の次元のベクトルを収録し、L2正規化したfloat32の内積でコーパス全件を検索する。同点は文書ID順。512トークンの入力条件と固定したMTEB採点器の版を併記する。文字2-gramのBM25（NFKC・casefold、k1=1.2、b=0.75）も共通のトリミング済みコーパスと質問で測り、語句が一致する検索の基準を置く。検索のスコア差は同じ質問IDを対応させた10,000回のブートストラップ（seed 20261129）で95%区間を出す。区間が0を含むときは差の方向を未確定と記録する。失敗した検索の上位文書も残す。容量を抑えた場合の参考として、EmbeddingGemma 2は同じベクトルの先頭256次元を取り、再度L2正規化して再採点する。[Googleの次元短縮手順](https://huggingface.co/google/embeddinggemma-2#3-matryoshka-dimension-truncation)
4. **速度とメモリを測る。** CPUのみ・CUDA0全層の2条件を各モデルで別々に起動する。初期候補は1スロット、コンテキスト2,048、CPUスレッド8、論理バッチ2,048、物理バッチ1,024。配列1件の合計が双方で検証した実効バッチ上限内に収まるよう、256文書を同じ8件ずつのグループに固定する。電源設定と両構成の実効引数を照合し、同じテキストと順序で条件ごとに3回独立起動する。各起動で10件予熱し、質問は1件ずつ、文書は32要求×8件を測る。クライアントが要求を出してからベクトルを受け取るまでを計時し、ロード時間と検索時間を別計測する。専用VRAMと空き物理RAMはロード前と実行中に採取。両モデルの元の次元とEmbeddingGemma 2の256次元で、ベクトル容量の実ファイル量とfloat32の理論量を記録する。
5. **保存・照合する。** 起動したバイナリの版とハッシュ、重みの指紋、コーパス・ラベルの版と件数、実入力、計測ログ、問題ごとの上位文書IDとスコア、採点・再集計スクリプトを第9期のrunに保存する。大きなモデル、配布データとベクトル行列の実体はリポジトリ外に置き、入手先または保存先と指紋を記録する。判定に使ったIDと順位から品質集計を再現できることと、試験プロセスの終了を確認してコミットする。

主結果は、検索2セットとJSTSの品質、CPU/GPUの単件・一括の計時を揃えた比較。CPU/GPU間でベクトル差が見つかった場合は固定サンプルで順位とスコアの差も記録する。調査時点で確認したのは公開資料と配布メタデータで、MiniCPMの埋め込み抽出は予備試験で確かめる。
