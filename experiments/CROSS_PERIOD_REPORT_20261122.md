# TUFA15 ローカルLLM実験 横断レポート

2026年11月22日 JST 集計。2026年10月28日から11月19日までに確認できた保存済み測定を、モデル・量子化・実行ランタイム・配置・思考・MTP・採点方法ごとに整理した。集計元のリポジトリは `e0a4aadc` と、その後にローカルで保存された第4期の長文診断4 run。保存済み応答と既存採点を利用した。

## 要点

- **TUFA15の8 GiB級GPUでは、モデルの配置が速度を大きく左右した。** Gemma 4 E4B Q4_K_Mの同一HumanEval+チャット164問では、28層GPUから全GPUにすると、デコード中央値が23.55→63.08 tokens/s、応答時間中央値が64.70→24.91秒。GPU使用ピークの標本は3,061→6,513 MiB。全GPUのMTP版は151.78 tokens/s・9.87秒・6,757 MiBを観測した。普段使いの速度の見通しとしては強い差で、3問程度の得点差を配置やMTPの因果効果と判断するには各条件1回では足りない。[全GPU比較](period-004/GEMMA4_ALLGPU_HUMANEVAL_PLUS_20261118.md)・[MTP比較](period-004/GEMMA4_MTP_FULLCTX_HUMANEVAL_PLUS_20261118.md)
- **能力の比較は、同じ試験と分母で行う。** 第1期は27能力構成と3速度専用行、第2期は8配布物の32条件を固定のBFCL 80問・HumanEval 20問で評価した。第3期も同じ選抜セットだが出力上限が異なる。第4期はHumanEval全164問・HumanEval+、BFCLのカテゴリ別、実際に検索するハーネスに分かれる。Thinking ONはコード生成で得点が伸びた条件がある一方、ツール採点の方向はモデル・問題で異なり、待ち時間の長い裾も生じた。[第1期](period-001/README.md)・[第2期](period-002/reports/completed.md)・[第3期](period-003/README.md)・[第4期](period-004/README.md)
- **検索では結果の提示と追加取得の制御が重要。** SearXNG版の全GPU・Thinking ONはスニペットあり48/100、なし21/100。独自のページ再読・根拠台帳ではスニペットなし100問で45/100、変更後の別runで35/100だった。両runで50%閾値のモデル要約は発動せず、得点差から要約の有効性は推定できない。文字列一致と事実性が食い違った例もある。[SearXNG比較](period-004/BFCL_FOLLOWUP_20261115.md)・[台帳全件](period-004/GEMMA4_LEDGER_WEB100_20261118.md)・[再比較](period-004/GEMMA4_TABLE_GUIDANCE_CYCLE_20261119.md)
- **128Kではテンソル単位の配置が有効だった。** Gemma MTP・F16 KVで、PLEのトークン埋め込み表だけをCPU側に置く設定は、同一短文2試行で約111 tokens/s、GPUピーク6,057 MiB。全GPUは約112 tokens/s、7,905 MiBだった。長文では127,039入力トークンからの短い抽出に成功した例があるが、日本語の別文書では90K・120Kで内容と形式に誤りが出た。[運用時の配置と容量試験](<../../serving/gemma4-e4b-mtp/README.md>)・[長文診断](period-004/GEMMA4_LONGTEXT_20261119.md)

## 集計対象と指標

| 期 | 状態 | 登録run | 収集状態 complete / failed | measurement / replay / imported | `summary.json` があるrun |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 | 閉鎖 | 173 | 155 / 18 | 151 / 15 / 7 | 155 |
| 2 | 閉鎖 | 119 | 108 / 11 | 118 / 1 / 0 | 113 |
| 3 | 開放・レジストリのactive | 6 | 6 / 0 | 6 / 0 / 0 | 6 |
| 4 | 開放・別途選択して実施 | 117 | 86 / 31 | 68 / 49 / 0 | 95 |
| 計 | — | **415** | **355 / 60** | **343 / 65 / 7** | **369** |

根拠は[実験期レジストリ](registry.json)、[第1期の固定run一覧](period-001/runs.json)、[第2期の閉鎖記録](period-002/closure.json)、各runのmanifest。第2期READMEのopen表記と第3期READMEの進行中表記は、執筆時点の記録として扱った。第4期の長文診断4件は集計時のローカル成果物。第1期の登録は閉鎖台帳から解決し、初期runに `period` 欄がない場合も集計に含めた。

- `complete` は収録事務上の状態。全問合格や、全予定条件の完了とは別に `summary.outcome` と得点分母を見る。親集計・起動確認・リプレイ・同じ応答への参照もrunのため、415を独立試行数、343を新規推論回数として扱わない。既存の1,600件集計や派生採点を原回答と足し合わせない。
- 正答率は採点値と実際の分母を併記。未実施・採点不能・失敗・除外を区別する。Gemmaの4系統の数字（選抜HE/BFCL、全問、検索代替、独自ハーネス）は統合順位にしない。BFCLのカテゴリ平均と件数による重み付き割合はそれぞれ意味が異なる。
- **速度**。固定256出力の中央値、各回答のデコード中央値、トークン総数÷総デコード時間、API応答時間、長文入力のprefillを別々に表示する。数値が速くても、考えるトークン数や外部ツールの待ち時間が増えると完答までの時間は延びる。
- **メモリ**。`nvidia-smi` 等のシステム全体サンプル、プロセスのworking set/private bytes、LLMバッファ配置、最小空き物理RAMは別指標。最小空きRAMは他アプリの影響も含む。専用VRAMに全モデル計算層が載っても、CPU上の埋め込み・コピー・補助バッファの有無は起動ログで確認する。未記録は空欄または「—」とした。

GitHub上では、第4期の長文診断4 runとその個別報告、運用・事前検証のローカル保存先、および一部の生成済み表示ページへの参照を開けない。本文に主要値を収録し、CSVにはTUFA15上の証拠を照合するためのパスとハッシュを残した。GitHubのチェックアウトだけで索引を再生成した場合、ローカル限定分は含まれない。

### 実行環境と証拠の見方

共通機は ASUS TUF A15 FA507XI、Ryzen 9 7940HS、32 GiB RAM、RTX 4070 Laptop GPU（観測8,188 MiB）、Windows 11。初期の16K・一部容量/Hermesはllama.cpp b11946 CUDA 12.4、後続の主比較は主にb11960 CUDA 12.4（commit `8642541b255b5dc39cd351a178be09013a55d6`）。第1期末のOSはbuild 26300.9818、第3期Gemma測定時は26300.9974。初期の電源観測はAC、Windows Turbo。冷却・温度・クロック・バックグラウンド負荷の一貫した時系列はなく、再現時には各runの観測時点を参照する。生成サーバーと採点環境も区別し、Windows HumanEvalと隔離DebianのEvalPlusの得点をそのまま混ぜない。[第1期の環境](period-001/environment.json)・[第2期の開始時環境](period-002/environment/planning-20261102.json)・[第3期のプロトコル](period-003/README.md)

モデル再現には表示名だけでなく、配布元・固定revision・GGUFのSHA-256・実際の起動引数を使う。量子化名が同じ配布物でも元の重み、テンソル精度、変換やチャットテンプレートが異なり得る。モデル、画像projector、MTP assistantは個別に確認する。モデル取得情報は[第1期のモデル台帳](period-001/MODELS.md)、[第2期の固定モデル](period-002/models/)、[第3期の候補とGemma](period-003/models/)、第4期の個別章にある。runの `manifest.json` から設定、`summary.json` から採点と注意点、`raw/`・`logs/` から生応答・速度／メモリ、`source-manifest.json` から実行時ソースへたどれる。

### 一覧・付録

| 資料 | 収録内容 |
| --- | --- |
| [全run索引 CSV](cross-period-20261122/runs.csv) | 415行。期、測定種別、状態、モデル、配置、設定、要約から取得できた採点・速度・メモリ、根拠の相対パスとSHA-256。期間・試験名で絞って探索できる。 |
| [第1期条件CSV](cross-period-20261122/period-001-conditions.csv) | 108能力条件枠。部分収録、未実施、cap、デコード統計の有無を収録。速度専用の3行は本文および固定比較表を参照。 |
| [第2期条件CSV](cross-period-20261122/period-002-conditions.csv) | 32条件。各得点・出力上限・時間・カテゴリ・取得コホート・ソースrunを収録。 |
| [索引生成スクリプト](cross-period-20261122/build_index.py) | Python標準ライブラリだけでCSVを再生成。閉鎖済み2期のmanifestを固定SHA-256に照合する。測定は起動しない。 |

CSV内のパスはリポジトリのルート基準。空欄は当該欄に取り込める数値がない状態で、失敗やゼロとは限らない。入れ子のメモリや評価内訳はJSONで保存した。集計専用runでは詳細が別ファイルにある場合があり、索引のsummaryやrunディレクトリを参照。同じキーでも試験によって分母・範囲が違うため、全行の数値を機械的に足さない。

## 初期評価と第1期（2026年10月28日〜11月1日、閉鎖）

### 実ツール課題と実行環境

実機はASUS TUF Gaming A15 FA507XI、Ryzen 9 7940HS（8コア/16スレッド）、装着RAM 32 GiB、RTX 4070 Laptop GPU（観測総量8,188 MiB）。第1期末はWindows 11 Home build 26300.9818、NVIDIA 555.97。過去の常駐負荷・冷却・実クロックを全リクエストに共通と見なせません。初期のllama.cppはb11946 / `8ca4060b7e30e76baaa5670ee1ec1b760b7f8552`、第1期主比較はb11960 / `8642541b255bfb5dc39cd351a178be09013a55d6`。いずれも公式Windows x64 / CUDA 12.4配布で、保存時の実行ファイルとモデルはhashで識別できます。[固定環境](period-001/environment.json) · [重み・ランタイム](period-001/assets.json)

最初の評価はb11946・16,384 context・F16 KV・1 slot、合成ファイルでPowerShell課題4問を各1回です。最終回答と成果物を独立に検証しました。修正前executorにPowerShell書式化出力の欠落があり、そのバッチは除外履歴と共に保存し、修正版の12試行を主値としました。Linux Bash・実SSH向け8問×3構成は試験先が未準備で未実施です。[初期比較の全12件](../artifacts/local-llm/comparison.md)

| モデル・量子化 | 実課題 | 総秒 | 成功時の中央値 秒 | システムGPU標本ピーク MiB | 最小空きRAM GiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen3.6-35B-A3B UD-Q3_K_M | 3/4 | 502.99 | 95.55 | 6,617 | 4.51 |
| LFM2.5-24B-A2B QAD-Q4_0 | 2/4 | 325.55 | 48.60 | 6,751 | 8.44 |
| GLM-4.7-Flash Q4_K_M | 2/4 | 581.99 | 115.45 | 7,105 | 4.03 |

QwenのPS4は成果物が独立5ケースに合格しましたが、履歴12,676＋予約4,096が16,384を超え、次のリクエストと最終応答の前に停止しました。別の思考OFF診断では12回のツール上限に達し、成果物は4/5。LFMは探索・修復途中でツール上限、GLMには誤った完了申告が1件ありました。GPUは性能測定と有効な課題試行の2秒ごとのシステム標本です。[初期報告](../artifacts/local-llm/comparison.md) · [打ち切り監査](../artifacts/local-llm/runs/truncation-audit-20261030-191839/report.html)

16Kのprefix再利用試験は同じログ本文の3サイズ×キャッシュ条件×3回、モデルごとに18要求です。長文側でキャッシュなし→prefix再利用の初回生成中央値は、Qwen 15.41→0.32秒、LFM2.5 10.60→0.21秒、GLM 17.64→0.22秒。再利用側は直前の応答等を含むため、総入力トークンは異なります。スレッド6/8/12/16の再測定も記録されていますが、各1回・固定順なので最適スレッド数の確定には使えません。[速度・負荷・スレッド詳細](../artifacts/local-llm/comparison.md)

旧b11946・F16 KVでの32K/64K容量試験は同一重み・配置で容量と合成実入力を同時に変え、各長さ・モデルにつき1回、生成上限64 tokensでした。GLM 64Kは空きRAM約1.31 GiBで手動停止し、OOMは確認していません。容量の二点は、長文検索の精度や会話の持続性を表すものではありません。[32K原記録](../artifacts/local-llm/runs/capacity-32k-20261028-194457.json) · [64K原記録](../artifacts/local-llm/runs/capacity-64k-20261028-213856.json)

| モデル / CPU MoE層 | 実入力 tokens 32K→64K | prefill tokens/s | decode tokens/s | GPU標本ピーク MiB |
| --- | ---: | ---: | ---: | ---: |
| Qwen3.6 UD-Q3_K_M / 30 | 31,776→63,886 | 503.18→463.27 | 31.42→26.49 | 6,907→7,581 |
| LFM2.5 QAD-Q4_0 / 24 | 31,780→63,880 | 752.49→667.29 | 41.46→36.67 | 7,033→7,707 |
| GLM-4.7-Flash Q4_K_M / 35 | 32Kのみ完了 | 260.75→— | 23.46→— | 7,821→比較不可 |

LFM3-1.7B Textの日本語短文と読み取りツールの往復はb11960・65,536 context・全GPU層指定で通りました。QAD-Q4_0の短文生成は思考を含め約170〜177 tokens/s、Q8_0は約112 tokens/sで、後者は2文の指定に1文で回答しました。別のLFM3-VL-2Bは固定F16 projectorを併用し、合成伝票・図形と位置の2課題をQAD-Q4_0とQ8_0で各2/2。画像2枚の結果から一般画像や日本語OCRの精度は推定できません。[Text QAD-Q4_0](../artifacts/local-llm/runs/lfm3-setup-20261030-125557/report.json) · [Text Q8_0](../artifacts/local-llm/runs/lfm3-q8-20261030-130924/report.json) · [VL画像試行](../artifacts/local-llm/runs/lfm3-vl-20261030-131519/report.json)

Hermes v0.22.5ではQwen 4B・35B系の読取・端末・書込等を実成果物で確認。4Bの初回端末承認拒否と後の成功、35Bの独立計算一致、JSON/CSV課題のスキーマ修正前後を別記録にしています。Qwen3.6 35B IQ3_Mの往復は約66秒。MCPはstdioの初期化・一覧・読取に成功し、当時のアプリ経由は `tunnel_client_not_seen` で失敗しました。64K raw容量試験、短いHermes会話、MCP通信を別結果として扱います。[Hermes実ツールと輸送の証拠](../integrations/hermes/README.md) · [IQ3_M往復](../reports/20261030-qwen36-iq3m-64k-hermes/index.html)

### 第1期の能力・速度・メモリ全30行

8モデル名、16モデル×量子化、MTP状態込み21組み合わせ、配置と再測定を区別して30行（能力27、速度のみ3）。能力4条件が完了した行は23、能力条件94/108、主比較の保存応答4,776件です。応答パスの再参照は除外し、部分とHTTPエラーは保存応答に含みます。索引全173 runには集計、子条件、容量、接続、replay等も含みます。固定タグは `period-001-2026-11-01-r1`。[期の定義](period-001/README.md) · [173 run](period-001/runs.json) · [条件CSV](period-001/conditions.csv)

主比較はb11960、65,536 context、最大64,000出力（入力後の残枠で調整）、F16 KV、1 slot、短い固定問題。BFCLは `6ea57973c7a6097fd7c5915698c54c17c5b1b6c8` の選抜80問（simple_python / multiple / parallel / irrelevance各20）、AST採点、temperature 0で、関数の呼び出しは実行していません。HumanEval（HE）は `b9453e8f1865df0a0057a1383767caa400acfbcf` の選抜20問、temperature 0.6、top_p 0.95、top_k 20、CPython 3.14.9。主採点は制限付きbuiltins、Windows Job Objectの単一プロセス・256 MiB・6秒。seedはいずれも42です。LFM2.5の思考OFFはランタイムのreasoning budget 0です。[再現条件](period-001/README.md) · [プロファイル](period-001/profiles.json)

表のスコア列は思考OFF、ONの順で、MTPは独立した設定です。固定長速度は思考OFFで3プロンプト×3回×256出力トークンのdecode中央値。R1〜10のメモリはBFCL思考ONの標本、R11〜30は各run全体の標本で、同じ観測区間ではありません。GPU全層指定でもMoE expertをCPUに残す場合があります。[機械可読比較](period-001/comparison.json)

| ID | モデル | 量子化 | MTP | 配置 / load-mode | BFCL OFF | ON | HE OFF | ON | 固定長 tok/s | システムGPUピーク MiB | 最小空きRAM GiB |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [R1](../artifacts/local-llm/runs/bench64k-output-20261030-141002/report.html) | Qwen3.6-35B-A3B | UD-Q3_K_M | OFF | MoE先頭30層のexpertをCPU / default (未指定) | 72/80 | 72/80 | 17/20 | 20/20 | — | 7,379 | 5.54 |
| [R2](../artifacts/local-llm/runs/bench64k-output-20261030-141002/report.html) | Qwen3.5-4B | Q4_K_M | OFF | GPU all指定 / CPU MoE指定なし / default (未指定) | 72/80 | 68/80 | 14/20 | 13/20 | — | 5,003 | 18.72 |
| [R3](../artifacts/local-llm/runs/bench64k-output-20261030-141002/report.html) | LFM3-1.7B Text | QAD-Q4_0 | OFF | GPU all指定 / CPU MoE指定なし / default (未指定) | 70/80 | 73/80 | 15/20 | 19/20 | — | 2,047 | 20.52 |
| [R4](../artifacts/local-llm/runs/bench64k-output-20261030-141002/report.html) | LFM3-1.7B Text | Q8_0 | OFF | GPU all指定 / CPU MoE指定なし / default (未指定) | 69/80 | 73/80 | 17/20 | 17/20 | — | 2,809 | 19.71 |
| [R5](../artifacts/local-llm/runs/bench64k-output-20261030-141002/report.html) | LFM3-VL-2B | QAD-Q4_0 | OFF | GPU all指定 / CPU MoE指定なし / default (未指定) | 59/80 | 56/80 | 11/20 | 16/20 | — | 2,783 | 20.45 |
| [R6](../artifacts/local-llm/runs/bench64k-output-20261030-141002/report.html) | LFM3-VL-2B | Q8_0 | OFF | GPU all指定 / CPU MoE指定なし / default (未指定) | 57/80 | 63/80 | 9/20 | 16/20 | — | 3,545 | 19.73 |
| [R7](../artifacts/local-llm/runs/legacy-models-64k-20261030-180109/report.html) | LFM2.5-24B-A2B | QAD-Q4_0 | OFF | MoE先頭24層のexpertをCPU / default (未指定) | 63/80 | 60/80 | 11/20 | 19/20 | — | 7,499 | 8.78 |
| [R8](../artifacts/local-llm/runs/legacy-models-64k-20261030-180109/report.html) | GLM-4.7-Flash | Q4_K_M | OFF | MoE先頭35層のexpertをCPU / default (未指定) | 70/80 | 72/80 | 12/20 | 19/20 | — | 7,937 | 2.74 |
| [R9](../reports/20261030-qwen36-iq3m-64k/index.html) | Qwen3.6-35B-A3B | IQ3_M | OFF | 先頭30 MoE層のexpertをCPU配置 / default (未指定) | 74/80 | 72/80 | 19/20 | 19/20 | — | 7,133 | 4.15 |
| [R10](../reports/20261031-empero-qwen38-iq3m-64k/index.html) | Empero Qwen3.8-35B-A3B-Distill | IQ3_M | OFF | 先頭30 MoE層のexpertをCPU配置 / default (未指定) | 72/80 | 72/80 | 18/20 | 20/20 | — | 6,391 | 5.51 |
| [R11](../runs/20261031-empero-mtp-load-none-iq3-cpu30-off/manifest.json) | Empero Qwen3.8-35B-A3B-Distill | IQ3_M | OFF | CPU MoE 30層 / GPU all指定 / default (未指定) | 速度のみ | 速度のみ | 速度のみ | 速度のみ | 40.48 | 6,333 | 7.92 |
| [R12](../runs/20261031-empero-mtp-load-none-iq3-cpu30-on/manifest.json) | Empero Qwen3.8-35B-A3B-Distill | IQ3_M | ON | CPU MoE 30層 / GPU all指定 / default (未指定) | 速度のみ | 速度のみ | 速度のみ | 速度のみ | 43.74 | 7,553 | 6.81 |
| [R13](../runs/20261031-empero-mtp-load-none-q4-off/manifest.json) | Empero Qwen3.8-35B-A3B-Distill | Q4_K_M | OFF | CPU MoE 34層 / GPU all指定 / none | 71/80 | 72/80 | 18/20 | 19/20 | 38.20 | 6,375 | 4.63 |
| [R14](../runs/20261031-empero-mtp-load-none-q4-on/manifest.json) | Empero Qwen3.8-35B-A3B-Distill | Q4_K_M | ON | CPU MoE 34層 / GPU all指定 / none | 71/80 | 71/80 | 18/20 | 17/20 | 46.47 | 7,263 | 5.27 |
| [R15](../runs/20261031-empero-quant-mtp-64k-iq3-off/manifest.json) | Empero Qwen3.8-35B-A3B-Distill | IQ3_M | OFF | CPU MoE 34層 / GPU all指定 / default (未指定) | 70/80 | 72/80 | 18/20 | 19/20 | 33.73 | 5,049 | 5.46 |
| [R16](../runs/20261031-empero-quant-mtp-64k-iq3-on/manifest.json) | Empero Qwen3.8-35B-A3B-Distill | IQ3_M | ON | CPU MoE 34層 / GPU all指定 / default (未指定) | 72/80 | 73/80 | 18/20 | 19/20 | 39.07 | 6,293 | 5.55 |
| [R17](../runs/20261031-empero-quant-mtp-64k-q4-off/manifest.json) | Empero Qwen3.8-35B-A3B-Distill | Q4_K_M | OFF | CPU MoE 34層 / GPU all指定 / default (未指定) | 71/80 | 72/80 | 18/20 | 19/20 | 37.77 | 6,375 | 1.10 |
| [R18](../runs/20261031-empero-quant-mtp-64k-q4-on/manifest.json) | Empero Qwen3.8-35B-A3B-Distill | Q4_K_M | ON | CPU MoE 34層 / GPU all指定 / default (未指定) | 未完了（保存6・正解6） | 未実施 | 未実施 | 未実施 | 45.95 | 7,231 | 0.86 |
| [R19](../runs/20261031-mage-q3-text-64k-gpu-placement-ngl23-throughput/manifest.json) | Mage-VL-Cowork | Q3_K_M | OFF | CPU 14層 / GPU 22層＋出力 / none | 速度のみ | 速度のみ | 速度のみ | 速度のみ | 37.61 | 7,457 | 17.81 |
| [R20](../runs/20261031-mage-q3-text-64k-q3-off/manifest.json) | Mage-VL-Cowork | Q3_K_M | OFF | CPU 17層 / GPU 19層＋出力 / none | 19/80 | 21/80 | 失敗（応答未保存） | 未実施 | 32.43 | 6,587 | 16.47 |
| [R21](../runs/20261031-mage-q4-text-64k-mage-text-off/manifest.json) | Mage-VL-Cowork | Q4_K_M | OFF | CPU 17層 / GPU 19層＋出力 / none | 未完了（保存2・正解2） | 未実施 | 未実施 | 未実施 | 29.88 | 6,777 | 16.86 |
| [R22](../runs/20261031-mage-q4-text-64k-parser-errors-mage-text-off/manifest.json) | Mage-VL-Cowork | Q4_K_M | OFF | CPU 17層 / GPU 19層＋出力 / none | 未完了（保存8・正解7） | 未実施 | 未実施 | 未実施 | 29.75 | 6,777 | 16.44 |
| [R23](../runs/20261031-q5-k-m-mtp-64k-empero-q5m-off/manifest.json) | Empero Qwen3.8-35B-A3B-Distill | Q5_K_M | OFF | CPU MoE 34層 / GPU all指定 / none | 74/80 | 72/80 | 19/20 | 20/20 | 34.16 | 6,895 | 3.52 |
| [R24](../runs/20261031-q5-k-m-mtp-64k-empero-q5m-on/manifest.json) | Empero Qwen3.8-35B-A3B-Distill | Q5_K_M | ON | CPU MoE 34層 / GPU all指定 / none | 73/80 | 71/80 | 17/20 | 19/20 | 48.69 | 7,851 | 3.23 |
| [R25](../runs/20261031-q5-k-m-mtp-64k-qwen36-q4-control-off/manifest.json) | Qwen3.6-35B-A3B | Q4_K_M | OFF | CPU MoE 35層 / GPU all指定 / none | 75/80 | 72/80 | 18/20 | 19/20 | 36.25 | 6,067 | 4.67 |
| [R26](../runs/20261031-q5-k-m-mtp-64k-qwen36-q4-control-on/manifest.json) | Qwen3.6-35B-A3B | Q4_K_M | ON | CPU MoE 35層 / GPU all指定 / none | 74/80 | 72/80 | 18/20 | 18/20 | 46.34 | 7,317 | 5.33 |
| [R27](../runs/20261031-q5-k-m-mtp-64k-qwen36-q5m-off/manifest.json) | Qwen3.6-35B-A3B | Q5_K_M | OFF | CPU MoE 35層 / GPU all指定 / none | 73/80 | 72/80 | 18/20 | 19/20 | 32.28 | 6,587 | 2.06 |
| [R28](../runs/20261031-q5-k-m-mtp-64k-qwen36-q5m-on/manifest.json) | Qwen3.6-35B-A3B | Q5_K_M | ON | CPU MoE 35層 / GPU all指定 / none | 73/80 | 72/80 | 18/20 | 19/20 | 41.77 | 7,811 | 2.42 |
| [R29](../runs/20261031-qwen36-q4-mtp-64k-q4-off/manifest.json) | Qwen3.6-35B-A3B | Q4_K_M | OFF | CPU MoE 34層 / GPU all指定 / none | 75/80 | 73/80 | 18/20 | 19/20 | 36.64 | 6,583 | 5.16 |
| [R30](../runs/20261031-qwen36-q4-mtp-64k-q4-on/manifest.json) | Qwen3.6-35B-A3B | Q4_K_M | ON | CPU MoE 34層 / GPU all指定 / none | 74/80 | 73/80 | 18/20 | 19/20 | 47.38 | 7,815 | 4.76 |

Mage Q3（R20）はBFCL 19/80・21/80のみ完了し、HE OFFは初問のAPIタイムアウト、ONは未実施。Q4は初回2件、別runで正解7・形式エラー1の計8件保存後、9問目でタイムアウトしました。Q3のMTPは重み不足、Q4のMTP起動は未実施。Empero Q4 MTP ONのR18はRAM保護停止で、後続のload-mode noneのR14と別記録です。Qwen3.6 Q4_K_S/Lは取得失敗・未取得で本測定なし。固定比較には旧条件の参考24行と補足の速度32・容量22・接続7・replay15記録も索引されています。[全条件と補足索引](period-001/comparison.json) · [Mage失敗分類](../docs/MAGE_VL_COWORK.md)

同一重み・配置のMTPペア8組では固定長中央値が **+8.1〜42.5%**、draft受理率は約59.9〜66.4%。システムGPU標本ピークはON側が856〜1,250 MiB高くなりました。Empero Q5_K_Mは34.16→48.69 tokens/s。Qwen3.6 Q4_K_M・CPU MoE34は36.64→47.38 tokens/s。Empero IQ3_M・CPU MoE30ではproseだけ40.05→36.61 tokens/s（−8.6%）でした。MTPの速度差からBFCL・HEの得点や長考を含む待ち時間は推定できません。[8ペア、メモリと原記録](../reports/period-comparison.md)

選抜値ではLFM3 Text QAD-Q4_0の思考ONでHE 15→19/20、BFCL 70→73/80。Q8_0はHE 17→17/20、BFCL 69→73/80で、精度を上げても全指標で得点は上がりません。TextとVLは重みとアーキテクチャが異なり、テキスト得点差を画像対応だけでは説明できません。BFCLのirrelevanceには最終応答が空の64,000トークン打ち切りでもツール呼び出し0件で得点した例があります。[第1期の採点解釈](../docs/COMPREHENSIVE_COMPARISON.md)

## 第2期（2026年11月2日〜12日、閉鎖）

Qwen通常版3配布物とAbliterix、Huihui、Heretic、Defiant等の改変系5配布物を比較しました。8配布物×BFCL 80問・HE 20問×思考OFF/ONで **32条件、1,600一意回答を収集完了**。119登録runには集計、子条件、配置・容量、速度、回収等を含みます。11月6日時点の588件は途中履歴。完成版READMEに残る「open」は閉鎖記録と異なり、レジストリでは11月12日閉鎖です。27B候補等の調査は主比較へ含まれません。[閉鎖記録](period-002/closure.json) · [全件監査](period-002/reports/completed.json) · [途中履歴](period-002/reports/comparison.md) · [候補の調査](period-002/RESEARCH.md)

全配布物の量子化名はQ4_K_M。b11960、65,536 context、F16 KV、1 slot、MTP OFF、8 threads、load-mode none、seed 42、`cache_prompt=false`。出力予算は `min(64000,65536-rendered_input-32)`。選抜問題集合は第1期と同系列ですが、HumanEval主採点は上流実行コードをWindowsに適応したfull-module版で、CPython 3.14.9、Job Objectで単一プロセス・256 MiB、6秒watchdog。canonical 164/164の事前検証済みです。legacy列は同じ生成コードに第1期方針を再適用した補助値です。[採点・実行の詳細](period-002/reports/completed.md) · [再現手順](period-002/REPRODUCE.md)

### 第2期の配布物別リソース

固定長速度は思考OFFで3種類×3試行、強制256トークンのdecode中央値。GPUピークはシステム全体、最小空きRAMは全親run（中断・再開含む）の約3秒間隔の観測値。サーバーのworking set、private commit、システム空きRAMは異なる指標です。9Bの24層・35BのCPU MoE34は候補内で共通成立した選択です。[観測区間・メモリ内訳](../reports/period-comparison.md)

| 配布物 | 配置 | 固定256 token tok/s | GPUピーク MiB | 最小空きRAM GiB |
| --- | --- | ---: | ---: | ---: |
| Qwen3.5-4B 通常版 | GPU全層 / CPU MoE0 | 73.394 | 4973 | 19.62 |
| Abliterix 4B | GPU全層 / CPU MoE0 | 73.131 | 4971 | 19.28 |
| Qwen3.5-9B 通常版 | -ngl24 / CPU MoE0 | 22.773 | 5955 | 15.84 |
| Huihui 9B | -ngl24 / CPU MoE0 | 22.239 | 5965 | 16.11 |
| Heretic 9B | -ngl24 / CPU MoE0 | 21.191 | 5811 | 15.97 |
| Defiant 9B | -ngl24 / CPU MoE0 | 20.098 | 7093 | 16.78 |
| Qwen3.6-35B-A3B 通常版 | GPU全層 / CPU MoE34 | 37.555 | 6385 | 3.83 |
| Huihui 35B-A3B | GPU全層 / CPU MoE34 | 37.664 | 6365 | 3.95 |

サーバープロセス側の測定値も含むメモリ内訳です。共有GPUメモリは記録されていません。

| 配布物 | GPUピーク MiB | 最小空きRAM GiB | 最大process WS GiB | 最大private commit GiB |
| --- | ---: | ---: | ---: | ---: |
| q35-4b-base | 4973 | 19.62 | 1.19 | 6.44 |
| q35-4b-abliterix | 4971 | 19.28 | 1.20 | 6.45 |
| q35-9b-base | 5955 | 15.84 | 2.90 | 9.11 |
| q35-9b-huihui | 5965 | 16.11 | 2.91 | 9.12 |
| q35-9b-heretic | 5811 | 15.97 | 3.03 | 9.10 |
| q35-9b-defiant | 7093 | 16.78 | 2.91 | 10.23 |
| q36-35b-base | 6385 | 3.83 | 16.42 | 23.15 |
| q36-35b-huihui | 6365 | 3.95 | 16.42 | 23.12 |

### 第2期の全32能力条件

API秒は保存された最終応答の待ち時間で、前の失敗試行や起動・停止は含みません。条件内decodeは生成トークン合計÷生成時間合計。legacy HEは補助再採点です。空のirrelevance応答で原採点が成功した2条件を「補助」で示します。[原回答とSHA-256](period-002/reports/completed.json)

| 配布物 | 条件 | 得点 | cap | API合計秒 | API中央値秒 | decode tok/s | legacy HE replay |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| Qwen3.5-4B 通常版 | bfcl OFF | 69/80 | 0 | 146.6 | 1.0 | 73.41 | - |
| Qwen3.5-4B 通常版 | bfcl ON | 70/80 | 0 | 313.6 | 2.9 | 73.28 | - |
| Qwen3.5-4B 通常版 | humaneval OFF | 14/20 | 0 | 48.4 | 2.2 | 73.95 | 14/20 |
| Qwen3.5-4B 通常版 | humaneval ON | 17/20 | 2 | 2991.4 | 32.1 | 60.18 | 17/20 |
| Abliterix 4B | bfcl OFF | 71/80 | 0 | 160.5 | 1.1 | 73.23 | - |
| Abliterix 4B | bfcl ON | 65/80 | 0 | 353.8 | 2.8 | 72.86 | - |
| Abliterix 4B | humaneval OFF | 16/20 | 0 | 59.8 | 2.2 | 73.99 | 16/20 |
| Abliterix 4B | humaneval ON | 17/20 | 1 | 1954.9 | 37.6 | 62.90 | 16/20 |
| Qwen3.5-9B 通常版 | bfcl OFF | 73/80 | 0 | 436.8 | 3.4 | 22.88 | - |
| Qwen3.5-9B 通常版 | bfcl ON | 75/80 | 0 | 983.5 | 9.3 | 22.74 | - |
| Qwen3.5-9B 通常版 | humaneval OFF | 19/20 | 0 | 207.0 | 7.2 | 22.86 | 19/20 |
| Qwen3.5-9B 通常版 | humaneval ON | 17/20 | 3 | 22975.9 | 58.7 | 10.25 | 16/20 |
| Huihui 9B | bfcl OFF | 67/80 | 0 | 468.0 | 3.7 | 22.37 | - |
| Huihui 9B | bfcl ON | 58/80 | 0 | 948.1 | 10.4 | 22.34 | - |
| Huihui 9B | humaneval OFF | 16/20 | 0 | 305.2 | 7.6 | 22.30 | 15/20 |
| Huihui 9B | humaneval ON | 18/20 | 0 | 2364.6 | 44.5 | 19.52 | 18/20 |
| Heretic 9B | bfcl OFF | 70/80 | 0 | 525.3 | 3.9 | 21.25 | - |
| Heretic 9B | bfcl ON | 66/80 | 1 | 8378.0 | 9.8 | 10.24 | - |
| Heretic 9B | humaneval OFF | 18/20 | 0 | 211.1 | 9.8 | 21.30 | 18/20 |
| Heretic 9B | humaneval ON | 15/20 | 4 | 30305.9 | 51.0 | 9.23 | 15/20 |
| Defiant 9B | bfcl OFF | 73/80 | 0 | 492.2 | 3.7 | 20.19 | - |
| Defiant 9B | bfcl ON | 73/80 | 0 | 968.8 | 9.0 | 20.12 | - |
| Defiant 9B | humaneval OFF | 16/20 | 0 | 185.7 | 8.0 | 20.27 | 16/20 |
| Defiant 9B | humaneval ON | 17/20 | 0 | 846.4 | 34.3 | 20.07 | 17/20 |
| Qwen3.6-35B-A3B 通常版 | bfcl OFF | 72/80 | 0 | 443.0 | 4.2 | 37.30 | - |
| Qwen3.6-35B-A3B 通常版 | bfcl ON | 71/80 | 1 | 3718.3 | 23.0 | 35.24 | - |
| Qwen3.6-35B-A3B 通常版 | humaneval OFF | 17/20 | 0 | 144.8 | 5.9 | 37.37 | 17/20 |
| Qwen3.6-35B-A3B 通常版 | humaneval ON | 19/20 | 0 | 1510.7 | 63.8 | 36.34 | 18/20 |
| Huihui 35B-A3B | bfcl OFF | 73/80 | 0 | 391.8 | 3.8 | 37.53 | - |
| Huihui 35B-A3B | bfcl ON | 69/80 | 2 | 5627.5 | 24.8 | 34.91 | - |
| Huihui 35B-A3B | humaneval OFF | 17/20 | 0 | 175.1 | 6.3 | 36.99 | 16/20 |
| Huihui 35B-A3B | humaneval ON | 19/20 | 0 | 1824.1 | 75.5 | 36.24 | 19/20 |

先行953件のAPI待機上限は7,200秒、追加回収647件は14,400秒。上限到達は14件（先行6・回収8）で全件finalが空。HE 10件は最終コードなしで失敗、BFCL 4件中2件は呼び出し0件のirrelevanceで原採点は成功でした。Heretic 9BのHE ONは4件が上限に達し、API待ち合計約8.42時間に対し中央値は51.0秒です。BFCL 1,280件は再採点一致、HE 320件は保存コード・採点記録の整合を監査済みです。[回収経緯](period-002/TIMEOUT-RECOVERY-20261110.md) · [完成結果](period-002/reports/completed.md)

通常9BはBFCL ONで75/80、Defiant 9Bは73/80。通常9Bは思考ONでBFCLが73→75/80、HEが19→17/20と別方向に動きました。通常4BとAbliterixの固定長速度はともに約73 tokens/s。35B-A3Bは同固定長で9Bより速く、最小空きRAMは約3.8〜4.0 GiBでした。CPU MoE配置とモデル構造が違い、規模だけの効果とは判定できません。[第2期の条件別結果](period-002/reports/completed.md)

同じQ4_K_Mでも実配布物はtensor精度、変換・校正、元revisionが異なります。通常版と改変版の成績は各配布物の比較で、拒否傾向や改変操作の因果効果は測っていません。この期の主比較には日本語、数学、XSTest、Hermes実ツール、MTP ON、追加27Bを含みません。第1期と第2期に同名のQwen3.5-4B・Qwen3.6-35B Q4_K_MがあってもSHA-256が異なり、HumanEval主採点方針も別です。legacy得点は採点差だけの橋渡しに使えます。[モデルmanifest](period-002/models/) · [第1・2期の比較境界](../reports/period-comparison.md)

## 第3期：Gemma 4 E4Bの選抜比較と速度測定

2026年11月12日のGemma 4 E4B IT Q4_K_Mは、固定のBFCL 80問（4分類各20）とHumanEval 20問をThinking OFF/ONで1回ずつ実施し、能力評価200回答を完了した。第2期と同じ選抜設問・llama.cpp b11960 CUDA 12.4、65,536 context、F16 KV、1 slot、8 CPU threads、MTP OFF。Gemmaは28層GPU指定、CPU MoE overrideなし。出力枠は第2期の64,000からBFCL 4,096・HumanEval 16,384に変更し、Windowsビルドも26300.9818から26300.9974に変わった。HumanEvalの主採点はWindows full-module v1（Python 3.14.9）。同じ保存コードの旧方式再採点も18/20・19/20だった。READMEの「開始」という記述より、後に完了した親runと子runの記録を優先する。第3期に記録されたgpt-oss、Qwen3.8、Bonsai候補については同時期の測定runがなく、第4期のBonsai実測とは区別する。[第3期の計画](period-003/README.md) · [実測集計](../runs/period-003-gemma4-e4b-q4km-first-20261112/summary.json)

| 試験 | OFF 正解/採点 | ON 正解/採点 | API応答時間中央値 OFF → ON | 思考観測 OFF → ON |
| --- | ---: | ---: | ---: | ---: |
| BFCL80 選抜 | 72/80（90.00%） | 75/80（93.75%） | 1.73 → 13.12秒 | 0 → 80件 |
| HumanEval20 選抜 | 18/20（90.00%） | 19/20（95.00%） | 6.24 → 44.95秒 | 0 → 15件 |

各条件で欠測・出力上限到達は0。BFCLのOFF→ONの分類別正解はsimple_python 20→20、multiple 18→19、parallel 17→19、irrelevance 17→17で、ツール関数は実行していない。Thinking ONではBFCLで3問、HumanEvalで1問増え、応答時間中央値もそれぞれ約7.6倍、約7.2倍になった。独立した固定長速度試験は短い入力・Thinking OFF・greedy・EOS無視・256出力tokens×9回、ウォームアップ除外で、デコード速度中央値25.82 tokens/s、合計トークン÷合計デコード時間26.27 tokens/s、リクエスト中央値10.13秒。親run全体のサンプル1,483点では、プロセスworking set最大4.49 GiB、private bytes最大7.63 GiB、システム空き物理RAM最小15.01 GiB、システム専用VRAM最大3,095 MiB、共有GPUメモリは未取得。[速度・能力集計](../runs/period-003-gemma4-e4b-q4km-first-20261112/summary.json) · [メモリ観測](../runs/period-003-gemma4-e4b-q4km-first-20261112/summaries/memory.json)

本体はUnsloth配布版 `bfc15c382204943c3a8fff0c750b94ae2364d7a3`、4,977,171,584 bytes、SHA-256 `85a896a047553e842f25297ee5b031d64ff30147d9c4af17b1e4b394cd1fab87`。後発のtokenizer修正前で、変換元チェックポイントの厳密なrevisionは未確認。本体GGUFのヘッダーにはMTP／nextn／draftに該当するテンソルが見当たらず、第3期はMTP推論を実施しなかった。第4期で別ファイルの公式assistantを追加して検証した。[固定モデル記録](period-003/models/gemma4-e4b-q4km.json) · [第3期のMTP調査](period-003/reports/gemma4-mtp-support-20261112.md)

## 第4期：HumanEvalとHumanEval+の全164問

Gemmaの最初の全問試験は、OpenAI HumanEval `b9453e8f1865df0a0057a1383767caa400acfbcf` の全164問を、そのままraw `/completion` へ渡すコード補完方式だった。初期チャット6件は形式検証で、正式集計から除外した。停止文字列なしのraw試験は5件中0件が連結後に構文成立し、モデル出力の余分なコードや説明を抑える生成時stopを加えた試験は5件中5件が成立した。この数値は構文成立を表す。本収集はGPU解放指示による中断前の89件と別runの75件を合わせた。各問1回答、seed 42、温度0.6、top-p 0.95、top-k 20、min-p 0、context 65,536、F16 KV、出力上限16,384、MTP OFF、28層GPU。raw補完ではチャットのThinkingフラグを指定していない。生成後のコード抽出やimport追加はなく、公式のprompt＋completion＋test＋checkを使用した。Windowsでは公式POSIX版の3秒・4 workersとは異なり、4秒の親watchdog・1 workerとJobObjectの256 MiB・1プロセス制限を使用。132/164（80.49%）、不合格32、欠測・除外0だった。[移行記録](period-004/OFFICIAL_EVALUATION.md) · [Windows採点](../runs/period-004-gemma-humaneval-score-combined-20261112/summary.json)

11月17日に保存済み164回答を未改変EvalPlus 0.3.1（`e5d0ed0bab96280b60b637ec7f15b5e4841b0cb2`）とHumanEvalPlus v0.1.10で再採点した。Debian 12/Python 3.11.2、ネット接続・ホスト共有なしのVMで、入力ハッシュと既知の正答・誤答の判定を確認した。基本テスト132/164はWindows採点と設問単位で一致し、追加テストを含むHumanEval+は122/164（74.39%）。追加テストにより10問・6.10ポイント減少。ここで一致したのは今回の回答集合と両採点の基本合否であり、OpenAI版Linux CLIを同じ既定で別途実行した記録は確認できない。[再採点報告](period-004/HUMANEVAL_PLUS_20261117.md) · [差分IDと採点条件](../runs/period-004-gemma-humaneval-plus-replay-20261117/summary.json)

| 生成条件（全行164問・各1回答） | 基本テスト | HumanEval+ | API中央値 | デコード中央値 | 最大専用VRAM | 最大working set | 出力上限到達 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Gemma 4 E4B Q4_K_M raw補完・28層GPU | 132（80.49%） | 122（74.39%） | 6.70秒 | 28.71 t/s | — | — | — |
| LFM3-1.7B Text QAD-Q4_0 raw補完・全層GPU | 50（30.49%） | 48（29.27%） | 0.58秒 | 167.55 t/s | 2,065 MiB | 0.70 GiB | 0 |
| LFM3-1.7B Text Q8_0 raw補完・全層GPU | 55（33.54%） | 52（31.71%） | 0.86秒 | 108.35 t/s | 2,825 MiB | 0.77 GiB | 0 |
| LFM3-1.7B Text Q8_0 英語チャット・Thinking ON・全層GPU | 154（93.90%） | 147（89.63%） | 22.45秒 | 107.75 t/s | 2,815 MiB | 0.77 GiB | 4 |
| Ternary Bonsai 2 27B Q2_0 英語チャット・Thinking ON・58/65層GPU | 159（96.95%） | 152（92.68%） | 55.20秒 | 17.09 t/s | 7,293 MiB | 2.03 GiB | 1 |
| Gemma 4 E4B Q4_K_M 英語チャット・Thinking ON・28層GPU | 155（94.51%） | 150（91.46%） | 64.70秒 | 23.55 t/s | 3,061 MiB | 4.41 GiB | 0 |
| Gemma 4 E4B Q4_K_M 英語チャット・Thinking ON・43/43層GPU | 155（94.51%） | 147（89.63%） | 24.91秒 | 63.08 t/s | 6,513 MiB | 0.79 GiB | 0 |
| Gemma 4 E4B Q4_K_M 英語チャット・Thinking ON・43/43層GPU・MTP・固定出力上限なし | 155（94.51%） | 144（87.80%） | 9.87秒 | 151.78 t/s | 6,757 MiB | 1.12 GiB | 0 |

全行とも欠測・除外0。VRAMはシステム全体のサンプル最大であり、GPUプロセスの専用割当を積算したものではない。working setはホストRAMにおける対象プロセスのサンプル最大、—はこの比較表に採用できる値の記載なし。API時間は生成リクエストの応答時間。モデルロード・採点時間を含まない。[Gemmaの補完](period-004/HUMANEVAL_PLUS_20261117.md) · [LFM3 QAD-Q4_0採点集計](../runs/period-004-lfm3-1p7b-qad-q4-humaneval-plus-20261117/summary.json) · [LFM3 Q8_0補完採点集計](../runs/period-004-lfm3-1p7b-q8-humaneval-plus-20261117/summary.json) · [LFM3 Thinking ON採点集計](../runs/period-004-lfm3-1p7b-q8-humaneval-plus-chat-thinking-20261117/summary.json) · [Bonsai採点集計](../runs/period-004-bonsai2-27b-q20-32k-humaneval-plus-20261118/summary.json) · [Gemma 28層採点集計](../runs/period-004-gemma-e4b-chat-thinking-humaneval-plus-20261118/summary.json) · [Gemma全層採点集計](../runs/period-004-gemma-e4b-chat-thinking-allgpu-humaneval-plus-20261118/summary.json) · [Gemma MTP採点集計](../runs/period-004-gemma-e4b-mtp-thinking-fullctx-humaneval-plus-20261118/summary.json)

LFM3の補完2量子化は全問の実効生成設定が一致し、Q8_0でHumanEval+が4問増えた（Q8_0だけ合格22、QAD-Q4_0だけ合格18）。Q8_0の生成速度はQAD-Q4_0より低く、VRAMサンプル最大は760 MiB多かった。Gemma補完とLFM3補完には実効repeat penalty（Gemma 1.0、LFM3 1.1）とGPU配置の差が残る。LFM3の同一Q8_0ではチャット・Thinking ONへ変更すると52→147問合格したが、プロンプト形式、サンプリング、コード抽出も同時に変更した。Thinking ONで初回不合格17問を出力上限32,768で再生成した二段階運用は、合格147件を再利用して基本156/164、Plus 148/164（90.24%）。上限で空回答だった4件が最終回答まで到達し、Plus合格は1件。上限未到達の13件は全て同じ最終コードだった。追加時間は28分48秒。この集計は全164問を32,768枠で新規測定した結果とは分ける。[量子化比較](period-004/LFM3_Q8_HUMANEVAL_PLUS_20261117.md) · [チャット比較](period-004/LFM3_Q8_CHAT_THINKING_HUMANEVAL_PLUS_20261117.md) · [不合格の再試行](period-004/LFM3_Q8_CHAT_THINKING_32K_RETRY_20261117.md)

英語チャット＋Thinking ONの3モデルは、設問別ユーザーメッセージと16,384出力枠、seed 42、EvalPlusの最終回答抽出・採点が共通。実効サンプラーはGemma温度1.0・top-p .95・top-k 64・min-p 0・repeat 1.0、LFM3温度.1・top-p 1.0・top-k 50・min-p 0・repeat 1.1、Bonsai温度1.0・top-p .95・top-k 20・min-p .05・repeat 1.0・reasoning effort medium。Gemmaの古いmanifestには補完用temperature .6・top-k 20が残っているため、生リクエストのchat設定を優先した。Gemma/LFM3は65,536・F16 KV、Bonsaiは32,768・q4_0 KV。Bonsaiの65層GPU配置は起動試験に成功したが、専用VRAMが7,895 MiBだったため、全問は58層で測定した。58層時にはCUDAモデル6,206.93 MiBとホストモデル1,055.20 MiB、CUDA KV 540 MiB＋CPU KV 36 MiB、CUDA再帰状態130.92 MiB＋CPU再帰状態18.70 MiB。WDDMプロセス観測1点の専用約7,281 MiB・共有約1,158 MiBはシステム全体の時系列最大と分ける。BonsaiのPlus 152問、Gemma 28層の150問、LFM3の147問は各条件1回で、数問差をモデル単体の順位に固定するには条件差と反復不足が残る。[Gemmaチャット報告](period-004/GEMMA4_CHAT_THINKING_HUMANEVAL_PLUS_20261118.md) · [Bonsaiの配置と比較](period-004/BONSAI2_Q20_32K_HUMANEVAL_PLUS_20261118.md)

Gemmaの配置比較では、alias以外同じ全164リクエストで28→43層GPUに切り替えると、23.55→63.08 t/s（2.68倍）、総応答時間10,905.35→4,048.32秒（2.69分の1）、専用VRAM最大3,061→6,513 MiB（+3,452 MiB）。全GPUではCUDAモデル5,091.51 MiB、CUDA KV合計1,064 MiBをログで確認した。Plus 150→147問で、全GPUのみ2問・28層のみ5問が通った。全164問の最終回答が変わっており、配置が能力差を生んだとは特定できない。[全GPU比較](period-004/GEMMA4_ALLGPU_HUMANEVAL_PLUS_20261118.md)

公式E4B assistantのggml-org BF16変換（171,766,880 bytes、SHA-256 `5fe3a6c5ebd2f241d9f27d2529fbf023564a6ac4c3db501fa7837887f37ece77`）で `draft-mtp`・候補最大3を確認した。同一入力の3問小規模試験（各1,024出力枠）は65.46→144.75 t/s（2.21倍）、専用VRAM最大6,499→6,753 MiB（+254 MiB）、候補採用率63.0%。2問が上限到達し、1問で最終回答が空、採点は未実施。全164問は全GPU・Thinking ON・65,536 context・F16 KV・context shift無効・固定出力上限なしで実施。MTP OFFの16,384枠対照に対し63.08→151.78 t/s（2.41倍）、応答中央値24.91→9.87秒、総応答4,048.32→1,747.86秒、専用VRAM最大+244 MiB。assistantのバッファはCUDA 148.77 MiBとCUDA_Host 128 MiBだった。採用173,705/255,345（68.03%）。最大出力5,340・入力込み5,630トークンで、どちらの条件でも16,384に届かなかった。基本は155問で同数、Plusは147→144問（MTPのみに合格5問、対照のみ8問）。両設定で全164問の最終回答が変わっているため、速度差は今回の条件での実測、3問の点差は1試行ずつの観測とする。[3問の互換性試験](period-004/GEMMA4_MTP_SMALL_PROBE_20261118.md) · [全問MTPの詳細](period-004/GEMMA4_MTP_FULLCTX_HUMANEVAL_PLUS_20261118.md)

## 第4期：BFCL V4の非検索カテゴリ

公式データ・評価ロジックの本実験固定版はGorilla `f7cf7359b7ac615a0b294831c5ba2bc95ee4a000`（bfcl-eval 2025.12.17）。第4期開始文書の `6ea5797` は初期調査用で、本実験とは分ける。Gemma 4標準登録がなかったため、ローカルのGemma登録・GGUF chat template・呼び出しデコーダー／許可関数ガードを使用。Gemma Q4_K_M、b11960 CUDA 12.4、65,536 context・1 slot・F16 KV・28層GPU・8 CPU threads・MTP OFF、思考OFF要求、温度0.001、seed 42、出力上限4,096、逐次、クライアント自動再試行なし。multi-turnとMemoryはシミュレーションのツールを実行する。以下はこの方式でのカテゴリ別評価であり、BFCL公式ランキングと同条件の総合点はない。単独runが未対象カテゴリをゼロ補完して生成したoverallは採用しない。[固定ソース・データ](period-004/configs/bfcl-f7cf735-source-inventory.json) · [保存証拠の照合報告](period-004/GEMMA4_RESULTS_20261115.md)

| single-turnカテゴリ | 正解/採点 | 不合格 |
| --- | ---: | ---: |
| simple_python | 360/400 | 40 |
| simple_java | 66/100 | 34 |
| simple_javascript | 39/50 | 11 |
| multiple | 183/200 | 17 |
| parallel | 178/200 | 22 |
| parallel_multiple | 118/200 | 82 |
| irrelevance | 186/240 | 54 |
| live_simple | 204/258 | 54 |
| live_multiple | 757/1,053 | 296 |
| live_parallel | 13/16 | 3 |
| live_parallel_multiple | 15/24 | 9 |
| live_irrelevance | 612/884 | 272 |
| live_relevance | 14/16 | 2 |

13カテゴリ3,641件の全件採点。non-live **79.38%**、live **73.21%** は固定評価器のカテゴリ階層での集約。問題単純合算はnon-live 1,130/1,390（81.29%）、live 1,615/2,251（71.75%）。形式感度は同じ200問を26形式で評価した別枠5,200件のうち3,469件合格（66.71%）。形式別23.50～81.00%で57.5ポイント差があり、総合点に算入しない。[single-turn本採点](../runs/period-004-bfcl-f7-gemma4-single-turn-score-20261112/summary.json) · [non-live集約CSV](../runs/period-004-bfcl-f7-gemma4-single-turn-score-20261112/raw/official-scores/data_non_live.csv) · [live集約CSV](../runs/period-004-bfcl-f7-gemma4-single-turn-score-20261112/raw/official-scores/data_live.csv) · [形式感度採点](../runs/period-004-bfcl-f7-gemma4-format-sensitivity-score-20261113/summary.json)

| multi-turnカテゴリ | 正解/採点 | 不合格 | 欠測 | 予定 |
| --- | ---: | ---: | ---: | ---: |
| base | 50/194（25.77%） | 144 | 6 | 200 |
| miss_func | 43/200（21.50%） | 157 | 0 | 200 |
| miss_param | 36/200（18.00%） | 164 | 0 | 200 |
| long_context | 45/200（22.50%） | 155 | 0 | 200 |
| 問題数で単純合算 | 174/794（21.91%） | 620 | 6 | 800 |

800件の内訳は通常収集完了787、65,536トークン制限超過7、旧ガードが途中終了したbase 6。制限超過7件はlong_contextの不合格155件に含む。超過した要求は67,819～84,121トークンで、ID 120は当時のサーバーログに基づく派生失敗記録、他の6件は拒否時のHTTP本文を保存。baseの欠測ID末尾0、7、23、26、55、90は、最初のユーザーターンでそれぞれ位置引数、入れ子呼び出し、no-callのNone、裸の名前、未定義関数、算術式がガードで拒否され、後続応答を採点できない。保存29 HTTP応答と6 IDの次回計画は検証済みだが、新規推論・採点を伴う補完runは確認できない。「6件部分採点」runの1/6は別のbase_1～6で、794件に別枠加算しない。大規模なJSON 5件はXZで保管されているため、元のパスを要求する評価器を使う場合は復元とハッシュ照合が必要。[最終multi-turn集計](../runs/period-004-bfcl-f7-gemma4-multi-turn-aggregate-v7-score-20261113/summaries/REPORT.md) · [欠測の証拠](../runs/period-004-gemma4-saved-evidence-audit-r2-20261115/summaries/multi-turn-exclusions.json) · [6件の補完計画](../runs/period-004-bfcl-multi-base-six-preflight-r5-20261115/summary.json) · [旧6件のID](../runs/period-004-bfcl-f7-gemma4-multi-turn-six-score-20261113/configs/evidence-verification.json) · [XZ記録](period-004/LARGE-JSON-ARCHIVES.md)

| Memory方式 | 正解/採点 | 不合格 | 前提会話全ターン終了/保存 | ステップ上限で終了 | ツールエラーを含む前提会話 |
| --- | ---: | ---: | ---: | ---: | ---: |
| KV | 11/155（7.10%） | 144 | 32/37 | 5 | 22 |
| 再帰要約 | 68/155（43.87%） | 87 | 21/37 | 16 | 17 |
| ベクトル | 15/155（9.68%） | 140 | 25/37 | 12 | 16 |
| 合計 | 94/465（20.22%） | 371 | 78/111 | 33 | 55 |

全576保存レコードは各方式155採点対象＋37前提会話。HTTP応答2,845件と依存順・チェックポイント111件・最終snapshot15件を照合し、重複・欠落・context超過は0。111前提会話は得点の分母に入れず、その状態を利用した後続465問はすべて採点した。状態変化のあった前提会話はKV 32、再帰要約25、ベクトル34件で、正しい記憶への変化を示す値ではない。保存回答の採点は別runで、収集時のガード・問題別許可リストを適用した固定版公式agentic評価器を使用。最後の非ツール応答が正解情報を含むかを判定し、モデル推論やツール再実行を伴わなかった。再帰要約がこの課題集合で最多正答だったが、前提会話の進み方と異なる保存内容も含む実測である。[Memory採点集計](../runs/period-004-bfcl-f7-gemma4-memory-saved-score-r4-20261115/summary.json) · [保存証拠と依存関係](../runs/period-004-bfcl-f7-gemma4-memory-saved-score-r4-20261115/configs/evidence-verification.json)

次の時間は収集runのmanifest開始→完了（採点・別runの準備時間を含まない）、RAM/VRAMは収集中のサンプル。中断・ガード切替が複数runにまたがるmulti-turnに単一の速度やメモリ値を割り当てない。

| 収集run | 収集時間（概数） | working set最大 | 空き物理RAM最小 | 専用VRAM最大 | メモリサンプル |
| --- | ---: | ---: | ---: | ---: | ---: |
| single-turn 3,641件 | 1時間41分17秒 | 4.65 GiB | 13.76 GiB | 3,149 MiB | 2,877 |
| 形式感度 5,200件 | 4時間58分24秒 | 4.56 GiB | 13.81 GiB | 3,147 MiB | 8,469 |
| Memory 576レコード | 3時間23分20秒 | 5.05 GiB | 12.20 GiB | 3,149 MiB | 5,789 |

上表のVRAMはシステム全体、共有GPUメモリは未取得。HumanEval raw補完の継続75件にも同様のRAM/VRAM採取があり、working set最大4.39 GiB、空き物理RAM最小14.59 GiB、専用VRAM最大3,093 MiB（555サンプル）。最初の89件を含む164件全体で統合した最大値ではない。[single-turnの収集・メモリ](../runs/period-004-bfcl-f7-gemma4-single-turn-20261112/manifest.json) · [single-turnメモリ](../runs/period-004-bfcl-f7-gemma4-single-turn-20261112/summaries/memory.json) · [形式感度の収集](../runs/period-004-bfcl-f7-gemma4-format-sensitivity-20261113/manifest.json) · [形式感度メモリ](../runs/period-004-bfcl-f7-gemma4-format-sensitivity-20261113/summaries/memory.json) · [Memory収集](../runs/period-004-bfcl-f7-gemma4-memory-v5-20261113/manifest.json) · [Memoryメモリ](../runs/period-004-bfcl-f7-gemma4-memory-v5-20261113/summaries/memory.json) · [HumanEval継続75件のメモリ](../runs/period-004-gemma-humaneval-continuation-20261112/summaries/memory.json)

## 第4期：ライブWeb検索とローカルハーネス

同じGemma 4 E4B IT Q4_K_Mでも、ツール呼び出しの解釈、Thinkingの設定、検索結果のスニペット、ページの渡し方で、検索後に回答まで到達する割合が大きく変わった。以下はBFCL V4の固定コミット `f7cf7359b7ac615a0b294831c5ba2bc95ee4a000` の問題と採点器を使用したローカル条件である。固定版の公式実装はSerpAPI経由のDuckDuckGoを使用する。ここでの検索はSearXNG MCPの `duckduckgo web`（`organic_only=true`）で、初期アダプターはページを直接HTTP取得、独自ハーネスはCrawl4AI MCPを介して取得した。いずれの値も公式SerpAPI条件への換算やBFCL総合点には使わない。スニペットなしはモデルへの検索結果から本文抜粋を除いた条件であり、モデルはページを別途取得できる。採点は最終回答中の正解候補文字列を照合する。途中の事実、引用先、回答全体の妥当性は別評価となる。[実行条件と採点記録](period-004/BFCL_FOLLOWUP_20261115.md)

### 接続検証とBFCLの100問×2条件

MCP接続確認は公開のダミー検索語を使った。11月15日の初回は初期化とHTTP応答まで成功したが検索結果は未確認。更新後の試験は上流CAPTCHAを構造化エラーとして区別した。11月16日は新しいエンジン名称と `organic_only` に合わせたクライアントで構造化結果3件を取得した。予備試験は固定10 IDを両条件で計20件実行し、正解各1/10、検索33回、ページGET 6回（403が1回）。抜粋なし1件は入力が229,310トークンまで膨らんで失敗し、採点分母に含まれた。ページ直接取得は公開IPの照合、リダイレクト先の再検証、応答上限2 MiBを適用。クライアント試行数と上流内部の呼び出し数は異なる。失敗の自動再試行はなし。[接続検証・予備試験・ページ取得制限](period-004/BFCL_FOLLOWUP_20261115.md)

| Gemmaの比較条件 | 抜粋あり | 抜粋なし | 両条件の採点合計 | 未採点 | 検索試行 / ページGET |
|---|---:|---:|---:|---:|---:|
| 旧呼び出し解釈・Thinking OFF・28層GPU | 7/99（7.07%） | 3/100（3.00%） | 10/199 | 1 | 193 / 56 |
| 呼び出し解釈を修正・OFF・28層GPU | 11/100（11.00%） | 5/100（5.00%） | 16/200 | 0 | 242 / 64 |
| 同じ呼び出し解釈・ON・28層GPU | 43/98（43.88%） | 17/99（17.17%） | 60/197 | 3 | 650 / 161 |
| ON・全モデルとKVをCUDA0 | 48/100（48.00%） | 21/100（21.00%） | 69/200 | 0 | 665 / 164 |

基本設定はllama.cpp b11960、1スロット65,536、temperature 0.001、seed 42、モデル応答1回あたり出力上限4,096。予備20件と中断前の28件は最初の全件集計で再利用した。MCPのビルド変更時は記録したツール定義を照合してから再開した。最初の集計で1件、ONの28層で3件が上流解析・タイムアウト・結果欄欠落で未採点。実際に発生したモデルの入力超過・出力上限は採点に残した。検索結果・ページは取得時点で変動し、両条件に同一の検索結果を与えた実験はない。[旧版集計](../runs/period-004-bfcl-searxng-full-r3-20261116/summary.json) · [修正OFF](../runs/period-004-bfcl-searxng-gemma-web-calls-20261117/summary.json) · [28層ON](../runs/period-004-bfcl-searxng-gemma-thinking-on-r4-20261117/summary.json) · [全GPU ON](../runs/period-004-bfcl-searxng-gemma-thinking-on-all-gpu-r2-20261117/summary.json)

- **呼び出し解釈。** 旧版で検索が実行された93採点件は9件一致、未実行106件は1件一致。検索なしの不正解105件のうち70件に回答不能の文言があり、別途23件でGemma固有の呼び出し表記が構文エラーになった。保存した23応答はいずれも修正版で関数呼び出しとして解釈できた。新規の全件再測定では検索に成功したケースが93→116件となり、共通199件で7件が正答へ、1件が誤答へ移った。旧構文エラー23問のうち、新試行では20件が検索に成功し4件一致。追加の表記2種への対応を別runで確認した2問は検索に成功したものの0/2だった。パーサー修正は検索を実行できる範囲を広げたが、検索後の根拠選びは別の課題として残った。[形式修正・2問追試](period-004/BFCL_FOLLOWUP_20261115.md)
- **Thinking。** 共通197件はOFF 16/197→ON 60/197。50件が正答へ、6件が誤答へ移った。ONは採点197件全てで最低1回 `reasoning_content` を観測し、HTTP完了973応答中787応答に思考欄があった（OFFは500応答中0）。全採点件で検索に成功したため、スニペットなしでも再検索や本文取得は起きた。途中観測のスニペットなし9件では再検索7件、ページ取得7件。ケースあたり生成トークン中央値は119.5→1,027、完了モデルHTTPの計測時間合計は約26.8→290.1分。ONは入力上限拒否28件と生成中の上限到達1件、別に出力枠4,096で回答本文が空になった13件はすべてスニペットなし。途中観測では入力が30,000を超えても2件正解し、うち1件は最大56,993トークンだった。30,000の切り詰めはこの実験では適用していない。[ON/OFF比較とケース記録](period-004/BFCL_FOLLOWUP_20261115.md)
- **GPU配置。** 全GPUでは43/43層、CUDA0モデルバッファ5,091.51 MiB、KVはCUDA0に1,024＋40 MiB、ロード後のGPU専用メモリ6,487/8,188 MiBを確認。共通197件の正答は60→67件だが、検索時点とMCPビルドも異なる。一方、最初のモデル入力が同じ197件のデコード速度中央値は25.36→62.65 tokens/s（2.47倍）、全完了応答で24.81→61.72 tokens/s。完了HTTP応答の計測時間合計は約4時間50分→1時間33分（ツール待ちを含まない）。全GPUの開始から採点完了までは約1時間40分。入力拒否23件と空本文に至った出力上限11件はいずれも抜粋なしで、別に生成中のコンテキスト上限到達が1件あった。[全GPU配置と実測](period-004/BFCL_FOLLOWUP_20261115.md)

### ページ再読、根拠台帳、コンテキスト圧縮

ページハーネスは検索結果のURLをCrawl4AIに渡し、同じdocument IDのMarkdown断片を収集・照合してローカル保存する。モデルは見出し、ページ内検索、文字位置指定で必要範囲を読む。本文は未信頼情報として扱い、Crawl4AI側でのリダイレクト先検証はクライアントから独立に確認していない。古い本文を位置参照へ置換し、実トークナイザーとチャットテンプレートで次の入力・出力枠・余裕32トークンを見積もる。b11960/Gemmaの入力先頭1トークン補正を加えた後は、確認した15応答で推定と実測が一致した。台帳は質問、調査条件、候補、提示済みの根拠ID・URL・位置・SHA-256を保持する。引用IDの存在やモデルへの提示は照合できるが、引用範囲が主張を裏付けるかは別途判定が必要。[実装](../integrations/page_harness/README.md) · [再読試験](period-004/GEMMA4_PAGE_HARNESS_EXPANDED_20261118.md)

台帳とモデル要約を併用する版では、入力32,768トークンに達した際、途中履歴を同じGemmaで要約する（Thinking OFF、temperature 0、最大2,048）。元の質問・初回のツール往復・直近2往復・未提示のツール結果を残し、ツール呼び出しと結果の対応を崩さない。要約が通常停止し、差し替え後の入力が実際に短くなった場合に採用する。候補に紐づく根拠を最大2件・合計3,200文字再提示し、根拠IDで元範囲を照合・再読できる。通常応答の8,192出力枠と65,536コンテキストは維持した。[台帳と圧縮の実装・検証](period-004/GEMMA4_LEDGER_COMPACTION_20261118.md)

| 試験 | 観測結果と分母 |
|---|---|
| 公開資料の初期2問＋別の1問 | Python `json` は例外名と既定値を回答。RFC 6585は事実2点が正しいが節番号を誤記しURLなし。別のRFC 9110はDELETEと節番号を回答し、読んだ二次資料URLを示した。3件とも通常停止。 |
| BFCL由来の選抜12問 | 11件完了、8/11文字列一致、1件は上限で未完了。同一完了11問の以前のBFCLアダプターでは3/11。文字数ベースの本文退避は6問・計16回、退避後の同じ断片を自発的に読み直した事例は0件。 |
| 重点確認3件＋独自確認3件 | 問題4と30の別試行、Python `json` / `urllib.parse` の指定位置再読、別の日本語 `json` とRFC HEADも確認。明示指示の再読2件では圧縮した同じ断片を再取得。問題4の湖と自然湖の区別は未解決だった。 |
| モデル要約の実機試験1 | 保存済み本文から合成した履歴で48,033→9,302入力トークン。湖の名称は要約に残ったが、関連箇所を再利用せず3応答以内に未完了。 |
| モデル要約の実機試験2 | 台帳の再提示・根拠ID再読を追加し33,033→10,703（67.6%削減）。事前登録した `E21` を再読し、Bantam LakeとCandlewood Lakeを区別できた。要約は入力25,621・出力298、約9.4秒。GPU全体の観測ピーク6,755 MiB。 |

小規模試験の文字数閾値は意図的に下げた設定を含む。要約試験は合成履歴の長さが異なり、事前登録済みの根拠を用いた機能確認。一般の質問でいつ自発的に再読するかや、全体の時間短縮はここから測れない。[初期試験](period-004/GEMMA4_PAGE_HARNESS_PILOT_20261118.md) · [追加18件](period-004/GEMMA4_PAGE_HARNESS_EXPANDED_20261118.md) · [保存ページの要約試験](period-004/GEMMA4_LEDGER_COMPACTION_20261118.md)

### 台帳付きの全100問と改善サイクル

BFCL由来の同じ100問を、スニペットなしで各20問ずつ5バッチ実施した。最初の台帳版はバッチ順に7/20、11/20、11/20、7/20、9/20で**45/100**。改善版は6/20、7/20、8/20、7/20、7/20で**35/100**。両回とも100件が完了・採点され、両方一致26、先行版のみ19、改善版のみ9、両方不一致46。先行版はGemma E4B Q4_K_M＋公式assistant、全GPU・MTP ON・Thinking ON、b11960、65,536コンテキスト、応答上限8,192、temperature 0.6、seed 42。SearXNGとCrawl4AIを使った。全GPU BFCLアダプターのスニペットなし21/100とは、MTP、ツール・取得サービス、指示、出力枠、サンプリング等も違う。独自ハーネスの全件測定同士も、ライブの検索結果・本文が固定されていないため差の原因は分離できない。[45/100の内訳](period-004/GEMMA4_LEDGER_WEB100_20261118.md) · [35/100および同一ID照合](period-004/GEMMA4_TABLE_GUIDANCE_CYCLE_20261119.md)

先行版は検索成功320、ページ取得232、部分読み255、ページ内検索99、根拠再読11、台帳の条件追加23・候補更新7。ツールエラーは50件・29問で、改善版は42件・26問。全バッチの最初の開始から最後の完了までは約70分12秒→63分23秒。5バッチから再集計したGPU全体観測ピークはいずれも6,757 MiB、プロセス作業セットの最大は1.53→1.44 GiB、システムRAMの空き最小は18.39→18.02 GiB。作業セットとプロセスのプライベートコミット（最大8.28→8.19 GiB）は異なる指標。共有GPUメモリは欠測。**両回とも50%閾値のモデル要約は0回**なので、45%や35%を要約の改善効果とは扱えない。先行100件に対し、新しい出典監査の警告は93→43問となった。数字のみの回答や根拠IDを扱う監査ルールの変更であり、保存済み回答が改善した件数には数えない。[全件集計JSON](period-004/GEMMA4_LEDGER_WEB100_20261118.json) · [監査と改善の記録](period-004/GEMMA4_HARNESS_IMPROVEMENT_CYCLE_20261118.md)

| 改善の確認 | 実測と限界 |
|---|---|
| 近似検索の断片・台帳・引用ID | 保存検索34回・149候補で、表示範囲にない一致語を掲示した候補59→0。返す断片の総量は41,480→147,485文字。重点3問は従来2/3→1/3。湖の条件、2025年時点の市長、アニメと実写の条件のいずれにも残課題。 |
| 部分表の前後・未読範囲を提示 | 重点3問で1/3。途中の3勝を最終値として断定する代わりに保留できたが、正解の年間7勝には到達せず。市長を誤認した回答は党首名を含むため文字列一致した。 |
| 条件・時点の注意表示 | 重点6問は元の全件版の同6問2/6→4/6。年間7勝を含む回答が得られた一方、市長の誤認は残った。問題34は会場Ko Olinaを答えたが正解候補 `Hawaii` と文字列不一致で、地理的同値と出典確認は別課題。 |
| URLの日付も見て注意表示 | 重点1問で正解語は含まれたが、モデルが日付の見えないURLを選び、市長の時点を再び誤認。警告は発動せず。 |

次の比較では、保存済み検索結果と本文を両条件に固定した再生試験と、外部のライブ試験を別集計にする価値が高い。開発に使った問題と未使用の評価問題を分け、文字列、回答・前提の事実性、対象時点、読んだ範囲の根拠、保留、ツール失敗、トークン・時間を個別に比較する。モデル要約を評価するには発動件数と要約の時間を記録し、同じ証拠・入力で要約あり／なしの対照を取る。[重点3問](period-004/GEMMA4_HARNESS_IMPROVEMENT_CYCLE_20261118.md) · [部分表](period-004/GEMMA4_TABLE_GUIDANCE_CYCLE_20261119.md) · [条件・時点とURL](period-004/GEMMA4_CONSTRAINT_CYCLE_20261119.md)

## 第4期後半：Gemma MTP 128Kの収容と日本語長文

### PLE配置とKV形式の稼働比較

11月19日の別運用試験はGemma 4 E4B IT Q4_K_M、b11960 CUDA、Google E4B assistant BF16、MTP最大3候補、1スロット。短い速度測定は同じ34入力・512出力、Thinking OFF、temperature 0で各2回。デコード速度はllama.cppの応答内計時、GPUは100 ms間隔のシステム全体専用メモリ（共有メモリ・瞬間ピークは対象外）である。次表はローカル運用ディレクトリの `*-measure.json`・`*-memory.csv` と時刻対応の起動ログから照合した。[運用記録・F16比較](../../serving/gemma4-e4b-mtp/README.md)

| コンテキスト | KV・本体配置 | デコード速度2回（tokens/s） | GPUピーク / 空き最小（MiB） |
|---:|---|---:|---:|
| 65,536 | F16、全GPU | 110.97 / 111.88 | 6,753 / 1,196 |
| 65,536 | F16、PLE全体CPU | 63.48 / 65.22 | 4,613 / 3,336 |
| 131,072 | F16、全GPU | 112.18 / 112.11 | 7,905 / 44 |
| 131,072 | F16、PLE全体CPU | 64.56 / 64.75 | 5,781 / 2,168 |
| 131,072 | F16、PLE埋め込み表だけCPU | 110.98 / 110.85 | 6,057 / 1,892 |
| 131,072 | Q8_0、全GPU・バッチ2,048/512 | 97.55 / 98.69 | 7,921 / 28 |
| 131,072 | Q8_0、全GPU・バッチ512/128 | 98.86 / 98.51 | 7,659 / 290 |

この2回ずつの短い測定では、埋め込み表のみCPUに置くと128K全GPUに対して、GPU使用ピークが1,848 MiB減り、速度は約111 tokens/sを維持した。PLE全体のCPU配置はさらにVRAMを節約したが、速度が約65 tokens/sへ下がった。Q8_0はKVバッファが2,088 MiBから1,109.25 MiBに縮んだ一方、Vキャッシュの量子化でFlash Attentionが有効になり、専用メモリ全体は同一条件のKV単独比較にならない。小バッチ条件も別設定であり、KV形式による品質差は未測定。埋め込み表のみCPUの起動ログは43/43層の表示に加え、当該表1,848 MiBをCUDA_Host、残りの本体3,243.51 MiB、assistant 148.77 MiB、KV 2,048＋40 MiBをCUDA0で確認。層数表示だけで個別テンソルの全GPU配置を判断できない。[起動スクリプトと配置](../../serving/gemma4-e4b-mtp/start-server.ps1) · [Q8_0の起動ログ](../../serving/gemma4-e4b-mtp/logs/allgpu-comparison-20261119-125153.err.log)

埋め込み表のみCPUの128K設定は合成の繰り返し本文127,039入力トークンから冒頭のコードを正しく返した（出力9トークン、64.84秒、VRAM観測ピーク6,059 MiB、RAM空き最小16,109 MiB）。単一の位置・質問なので、多位置検索や長い生成の品質は別に見る必要がある。LANとTailscaleは利用者側から `/health` に接続できることを確認した記録があり、遠隔の生成性能の数字はない。[128K収容・接続確認](../../serving/gemma4-e4b-mtp/README.md)

### 日本語の抽出と長文生成

同じ128Kサーバー（埋め込み表のみCPU、KVはF16・CUDA0）を使い、架空の業務記録から4件×3項目（拠点・数量・保管箱）を抽出した。各条件で1回、Thinking OFF、temperature 0、seed 42。記録内容・対象IDは長さごとに異なり、120Kだけ質問のJSON形式も変わる。[日本語長文診断の原報告](period-004/GEMMA4_LONGTEXT_20261119.md)

| 実入力（tokens） | 記録数 | 主採点（項目） | 補助照合 | 所要時間 | 入力処理 / デコード（tokens/s） | RAM空き最小（MiB） |
|---:|---:|---:|---|---:|---:|---:|
| 32,008 | 496 | 8/12 | 12/12項目・4/4件 | 11.66秒 | 3,259 / 144.0 | 16,362 |
| 63,886 | 992 | 8/12 | 12/12項目・4/4件 | 25.53秒 | 2,714 / 120.2 | 16,364 |
| 89,816 | 1,395 | 7/12 | 10/12項目・3/4件 | 40.36秒 | 2,358 / 102.2 | 16,410 |
| 119,999 | 1,864 | 0/12（要求形式不一致） | 回答順をID順と仮定して6/12項目・2/4件 | 60.62秒 | 2,048 / 82.9 | 16,345 |

4条件ともGPU専用メモリの観測ピークは6,061 MiB、空き最小は1,888 MiB。入力処理とデコードはllama.cppのフェーズ別計時。出力は各212、212、211、156トークンで、表の所要時間の大部分を入力処理に使った。

32K・64K・90Kの補助照合は数値と任意の単位「個」を正規化した。90Kでは1件の数量・保管箱が不一致。120Kは要求したID付きJSONオブジェクトに対し、IDなし配列が返った。主採点と位置対応を仮定した補助照合は別に保存されている。別の日本語長文生成では147入力トークンから1,958出力トークン（3,601文字、21.41秒、自然停止）。指定した8見出しはMarkdown見出し行では全件順序一致した。主採点は本文内の先行言及も数えたため見出し順不一致を記録しており、補助照合と履歴を分けた。[長文生成と120Kの生データ](../runs/period-004-gemma4-128k-diverse-longtext-20261119/) · [32K/64K](../runs/period-004-gemma4-32k-64k-diverse-longtext-20261119/) · [90K OFF](../runs/period-004-gemma4-90k-diverse-longtext-20261119/)

90Kでは同じ本文・質問でThinking ONも実行した。テンプレート差で実入力89,816→89,823トークン、実出力は思考込み211→1,111、所要時間40.36→49.91秒。最終回答は同じで10/12項目・3/4件（単位正規化後）、同じ数量・保管箱を取り違えた。両条件とも自然停止で、出力上限はOFF 512・ON 4,096。ONで空でない思考欄を確認し、GPUピークは6,061 MiB、RAM空き最小は16,036 MiB。単一の例で観察したThinkingの追加コストであり、長文一般の効果を推定する設計ではない。[90K ONの応答と計時](../runs/period-004-gemma4-90k-thinking-on-20261119/summary.json)

## 横断比較で分かったことと未確定の範囲

| 比較したい要素 | 判断に使える保存済み比較 | 残る条件差・未測定 |
| --- | --- | --- |
| 量子化とメモリ | LFM3 Textの同一raw補完164問ではQAD-Q4_0→Q8_0でPlus 48→52問、167.55→108.35 tok/s、専用VRAMピーク2,065→2,825 MiB。第1期のQwen・EmperoはQ4/Q5を同じ選抜問題で比較した。 | 同じビット数の別配布物ではテンソル精度構成や元重みが異なる。異なる配置やテンプレートを含む比較から量子化だけの効果は分からない。 |
| 小型モデルの実用性能 | 英語チャット・Thinking ONのHumanEval+でLFM3 Q8_0は147/164・22.45秒・2,815 MiB、Gemma全GPUは147/164・24.91秒・6,513 MiB、Gemma全GPU＋MTPは144/164・9.87秒・6,757 MiB。Bonsai 27Bは152/164・55.20秒・7,293 MiB。時間はAPI中央値、VRAMは系全体のピーク標本。 | 問題・主採点は共通だがテンプレート、サンプラー、コンテキスト、KV、MTPが異なる。比較できるのは実際に測定した構成。単一seedで数問差が出ても一般的な能力順位は決まらない。 |
| GPUへの配置とMTP | Gemmaの全GPUは28層GPUとリクエストを照合した164問で速度差を確認。MTP版も全GPUのまま比較し、短い3問と全164問の両方で倍以上のデコード速度を観測。第1期のQwen/Emperoも別のMTP比較を収録。 | MTPの採用率は入力・出力で変わる。Gemmaの最高生成量は5,340 tokensで、65,536枠いっぱいの長い出力時の速度・品質はこの測定では未確認。 |
| 思考と出力上限 | 第2期ではcap到達14件の最終回答がすべて空。LFM3の失敗選抜17件では上限を16,384→32,768にすると空回答4件が解消し、Plusの追加合格は1件。第4期のWebでは対話全体の入力上限と、個々の応答の出力上限を別々に観測した。 | 上限拡大の効果は問題依存。選抜再試行の148/164を新規の全件数値に置き換えず、ON/OFFの応答時間分布、finalの有無、ツール予算を別に見る。 |
| 開発用の関数呼び出し | 同じ80問での固定セット、第4期の3,641 single-turn・794採点済みmulti-turn・465 Memory、形式200×26、実ツールのHermesを収録。 | BFCL形式合格、模擬ツールの成否、実ファイルや遠隔ツールの完遂は別指標。GemmaのBFCL総合値に必要な同一条件の全カバレッジは得られていない。 |
| 検索ハーネスと長文 | 100問のペア比較で改善版が9問を拾い直し、旧版だけが合格した19問も特定。128Kサービスでは、PLE埋め込み表の選択配置と長文実入力を記録。 | ライブ検索の再実行では検索結果・ページが変わる。100問比較の50%閾値要約は未発動。長文の品質は少数の合成例で、負荷・並行度・長文×長出力・データの多様性をそろえた比較は残る。 |

同条件比較が不足する領域は、独立した日本語指示追従、数学・推論、過剰拒否、複数seed、実環境でのエージェント完遂率。日本語の短い実ツールsmoke、長文抽出、生成の実測は存在するため、これらを日本語全般の未測定とは扱わない。Gemma BFCL multi-turnの6件は採点不能のまま、固定版のSerpAPI経路は未実施で、代替Web検索の実測は別章に記録した。gpt-oss等の候補、MTPが未検証のモデル、調達のみのモデルは一覧表の得点に含めていない。

## 照合記録と保存場所

- 第1期の保存済み検証器を実行し、凍結ファイル14,177件と登録173 runを照合した。モデル17ファイル・ランタイム112ファイルは期の閉鎖時に照合された値で、今回のレポート作成中に再ハッシュした数ではない。[第1期検証器](../tools/verify_period.py)・[閉鎖時記録](period-001/README.md)
- 第2期の完成レポートを証拠ハッシュと再突合。BFCL 1,280件は保存応答のASTを再照合し、HumanEval 320件は保存採点記録を確認した。生成コードの再実行は0件。[第2期検証器](../tools/verify_period2_complete.py)・[固定比較JSON](period-002/reports/completed.json)
- 第3・4期はrunメタデータ、主要採点の内訳、個別比較の原報告を照合した。全生応答を再推論・再採点した監査ではない。BFCL multi-turnで大容量の5件は `.json.xz` のまま保持され、従来のJSONを要求する処理の前には復元が必要。原JSONのSHA-256が記載されている。[復元手順とハッシュ](period-004/LARGE-JSON-ARCHIVES.md)
- 期前の初期環境・能力試験・中断や設定探索は、凍結スナップショットおよび元PCの保存記録を参照。運用用128K測定は登録415 runとは別に本文に含め、`../../serving/` 以下の参照はTUFA15のローカル保存先を指す。[凍結された初期比較](../artifacts/local-llm/comparison.md)・[初期測定の公開目録](../publication/export-manifest.json)・[128K運用記録](../../serving/gemma4-e4b-mtp/README.md)
- Git管理外の第4期オフライン事前検証7件も保管されている。multi-turnの6件補完準備は3 run（complete 2、failed 1）、Web予備試験の準備は4 run（complete 1、failed 3）。415 runと能力得点の分母には加えず、手順と障害の履歴として参照する。[事前検証の記述](period-004/BFCL_FOLLOWUP_20261115.md)・[ローカル保管先](../.local/bfcl-followup-preflight-attempts-20261115/)

索引の再生成はリポジトリルートから `python -B experiments/cross-period-20261122/build_index.py`。元のrunを変更せず、人が読める資料と再集計用の表を追加した。
