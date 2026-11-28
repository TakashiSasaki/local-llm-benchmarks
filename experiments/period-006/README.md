# Qwen3.6-35B-A3B 64K Placement on tufa15

Windowsのtufa15で、1スロット65,536トークンを保持したQwen3.6-35B-A3Bの最速構成を探す。

- [採用構成・最終結果・再現手順](RESULTS.md)
- [実験計画・ゴール・採用基準](PLAN.md)
- [モデル取得記録](ACQUISITION.md)
- [MTP予備測定の結果と全試行の証拠](MTP_SPEED_20261127.md)
- [IQ3_M取得用マニフェスト](../../configs/models/qwen36-35b-iq3-m.json) / [Q4_K_M取得用マニフェスト](../../configs/models/qwen36-35b-q4-k-m.json)

期は `period-006`。測定のrunは `--period period-006` を指定し、`runs/period-006-<id>/` に保存する。

## 2026-11-27 64K境界の探索結果

探索run `period-006-iq3m-q8-cpu29-mtp-on-screen-20261127` は、b12751、IQ3_M、Q8_0 K/V、CPU MoE 29層、mmap、expertキャッシュ0、MTP ONで、65,536トークンの1スロットを確認した。64,512入力から768出力を394.64秒で収録し、先頭・中央・末尾の3値を完全一致で抽出。TTFTは372.85秒、MTPは745 draft中518を採用した。入力キャッシュ0、予期した固定出力上限で終了、トランケーションなし。11:47 JST時点で取得した235メモリサンプルの最小空きRAMは2.43 GiB、最大専用VRAMは7,847 MiB。

生データ [raw/near_limit.json](../../runs/period-006-iq3m-q8-cpu29-mtp-on-screen-20261127-speed/raw/near_limit.json) のSHA-256は `2f3300e6afdc4ed1373c3ab43ea8ce1048000b715208795aa511649f0636e410`。上記の空きRAMと専用VRAMは途中時点の記録。

### 全負荷の探索結果

| 入力 → 出力（トークン） | 総時間（秒） | TTFT（秒） | 入力処理（tok/s） | 生成（tok/s） |
| --- | ---: | ---: | ---: | ---: |
| 4,096 → 256 | 27.95 | 21.62 | 189.65 | 40.30 |
| 32,768 → 256 | 188.46 | 181.70 | 180.38 | 37.70 |
| 61,440 → 256 | 359.11 | 350.73 | 175.20 | 30.45 |
| 128 → 2,048 | 61.28 | 0.75 | 174.71 | 33.82 |

各条件を同じ起動内で一度ずつ実行した探索値。503サンプルの最小空き物理RAMは2.08 GiB、最大専用VRAMは7,847 MiBで両閾値を満たした。Windowsのページ入力はこの先行runでは収集していない。反復計測と品質対照の比較を経て採否を決める。

- [本体runの条件とソース](../../runs/period-006-iq3m-q8-cpu29-mtp-on-screen-20261127/manifest.json) / [実際の起動引数](../../runs/period-006-iq3m-q8-cpu29-mtp-on-screen-20261127/configs/server-command.json) / [メモリ実測ログ](../../runs/period-006-iq3m-q8-cpu29-mtp-on-screen-20261127/logs/memory.jsonl)
- [応答runの集計](../../runs/period-006-iq3m-q8-cpu29-mtp-on-screen-20261127-speed/summary.json) / [記録した入力の定義](../../runs/period-006-iq3m-q8-cpu29-mtp-on-screen-20261127-speed/configs/workload.json)

リポジトリルートで `python -B tools/verify_placement64k.py period-006-iq3m-q8-cpu29-mtp-on-screen-20261127` を実行すると、保存されたストリーム、実効サンプリング条件、トークン数、モデル・ランタイム識別、メモリ極値を照合できる。

### MTP ON/OFFの対応する初期試験

IQ3_M・Q8_0 K/V・CPU MoE 29層・mmap・expertキャッシュ0で、同一のリクエストを別々の起動で各1回実行した。ログレベルとメモリ計測の設定を揃え、MTPのみ切り替えた。

| 負荷／観測値 | MTP OFF | MTP ON |
| --- | ---: | ---: |
| 4,096入力 → 256出力 | 29.19秒 | 28.53秒 |
| 128入力 → 2,048出力 | 55.67秒 | 61.55秒 |
| 最小空き物理RAM | 3.65 GiB | 2.67 GiB |
| 最大専用VRAM | 6,791 MiB | 7,845 MiB |

2,048出力ではMTP ONが1,239 draftトークンを採用し、生成速度は33.65 tok/sだった。OFFは37.26 tok/s。短文の順位は逆であり、各1回の観測から全負荷の勝者は決めない。保存したリクエストのSHA-256、実際の生成トークン、503サンプルの先行試験とは独立したメモリ時系列を照合した。

- [MTP OFFの本体run](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu29-off-r1/manifest.json) / [速度と生データ](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu29-off-r1-speed/summary.json)
- [MTP ONの本体run](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu29-on-r1/manifest.json) / [速度と生データ](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu29-on-r1-speed/summary.json)

### CPU MoE 28層・30層の初期比較

同じIQ3_M、Q8_0 K/V、mmap、expertキャッシュ0で、CPU配置を1層ずつ変えた。各構成1回。完走した2件は、29層の試行と短文・長い生成のリクエストハッシュが一致し、サーバーの実測入出力数と固定上限での終了を照合した。

| CPU MoE | MTP | 4,096入力／256出力 | 128入力／2,048出力 | 最小空きRAM | 最大専用VRAM | 結果 |
|---:|---|---:|---:|---:|---:|---|
| 28層 | OFF | 28.684 s | 55.118 s | 3.56 GiB | 7,187 MiB | 完走 |
| 28層 | ON | 保護停止 | 未実行 | 3.37 GiB | 7,941 MiB | VRAM上限7,932 MiBを3サンプル連続で超過 |
| 30層 | ON | 29.506 s | 63.150 s | 2.58 GiB | 7,515 MiB | 完走 |

28層・MTP ONの保護停止は2026-11-27 12:04:00 JST。予熱は64トークンを完走し、4,096トークンの入力処理中にサーバーを停止した。短文リクエストはOFFと同一で、停止時点の記録は応答イベント0件。VRAMの3連続超過はすべて7,941 MiBで、RAMの最小値は停止直後のサンプルを含む。ここでの最大VRAMはシステム合計のサンプル値。測定された応答時間は配置を絞る途中の値で、長文・反復・品質判定が残る。

- [28層 MTP OFFの測定結果](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu28-off-r1-speed/summary.json)
- [28層 MTP ONの保護停止記録](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu28-on-r1/configs/cleanup.json) / [VRAM・RAM時系列](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu28-on-r1/logs/memory.jsonl) / [停止した短文リクエスト](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu28-on-r1-speed/raw/short.json)
- [30層 MTP ONの測定結果](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu30-on-r1-speed/summary.json)

### CPU MoE 29層での読み込み方式とスレッド数

IQ3_M、Q8_0 K/V、MTP OFF、expertキャッシュ0で、読み込み方式または生成時のCPUスレッド数を一つずつ変更した。各構成1回で、2負荷ともリクエストハッシュと実測入出力数が一致した。8スレッドのmmapを比較対照とする。バッチ用は3構成とも8スレッド。

| 読み込み | 生成CPUスレッド | 起動 | 4,096入力／256出力 | 128入力／2,048出力 | 最小空きRAM | 最大専用VRAM |
|---|---:|---:|---:|---:|---:|---:|
| mmap | 8 | 4.72 s | 29.188 s | 55.666 s | 3.65 GiB | 6,791 MiB |
| none | 8 | 14.88 s | 26.257 s | 57.334 s | 8.46 GiB | 6,791 MiB |
| mmap | 6 | 4.74 s | 29.360 s | 59.024 s | 3.64 GiB | 6,791 MiB |

`none` は短文の入力処理が183.31から214.16 tok/sに上がり、短文の総時間が2.93秒縮んだ。長い生成の総時間は1.67秒増えた。起動時間はプロセス起動前からAPI確認まで。測定間のOSキャッシュはOS管理で、コールド起動時間の比較は別途必要。`none` の最小空きRAMは4.81 GiB大きい一方、プロセスのピークプライベートは7.97から18.34 GiBに増え、ピークワーキングセットは16.05から11.21 GiBに減った。空き物理RAM、プロセスのコミット、物理的なワーキングセットはそれぞれ別の指標。

- [読み込み方式noneの結果](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu29-none-r1-speed/summary.json) / [メモリ要約](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu29-none-r1/summaries/memory.json)
- [生成6スレッドの結果](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu29-t6-r1-speed/summary.json)
- [モデル重み・KV・作業領域の実際の配置](PLACEMENT_EVIDENCE.md)

### マイクロバッチとKV精度

IQ3_M、CPU MoE 29層、mmap、expertキャッシュ0。4,096入力／256出力と128入力／2,048出力のリクエストハッシュと実測トークン数を照合した。各条件1回。

| 本体K/V | MTP | `-ub` | 4,096入力／256出力 | 128入力／2,048出力 | 最小空きRAM | 最大専用VRAM |
|---|---|---:|---:|---:|---:|---:|
| Q8_0/Q8_0 | OFF | 128 | 29.188 s | 55.666 s | 3.65 GiB | 6,791 MiB |
| Q8_0/Q8_0 | OFF | 256 | 20.241 s | 55.960 s | 3.61 GiB | 6,801 MiB |
| F16/F16 | OFF | 128 | 29.253 s | 57.603 s | 3.01 GiB | 7,389 MiB |
| Q8_0/Q8_0 | ON | 128 | 28.535 s | 61.546 s | 2.67 GiB | 7,845 MiB |
| Q8_0/Q4_0 | ON | 128 | 29.185 s | 61.221 s | 2.53 GiB | 7,685 MiB |

`-ub 256` は短文の入力処理を183.31から306.85 tok/sへ上げ、短文の経過時間を30.7%縮めた。起動ログのCUDA0作業領域は374から396 MiBに増えた。F16/F16の本体KVは1,280 MiB、Q8_0/Q8_0は680 MiB、Q8_0/Q4_0は520 MiB。MTP ON同士でVをQ4_0にすると専用VRAMピークが160 MiB減り、草案用のF16 KVは128 MiBで一致した。長い生成ではQ8_0/Q4_0でも草案1,248トークンが採用された。今回の初期試行のリクエスト記録には単調時計の開始時刻がなく、ページ入力の負荷中サンプル数は最終判定に使えない。長文での継続使用量と品質は次段で確認する。

- [マイクロバッチ256の速度](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu29-ub256-r1-speed/summary.json) / [起動ログ](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu29-ub256-r1/logs/llama-server.log)
- [F16/F16の速度](../../runs/period-006-placement-triage-20261127-a-iq3m-f16-cpu29-r1-speed/summary.json) / [起動ログ](../../runs/period-006-placement-triage-20261127-a-iq3m-f16-cpu29-r1/logs/llama-server.log)
- [Q8_0/Q4_0・MTP ONの速度](../../runs/period-006-placement-triage-20261127-a-iq3m-q4v-cpu29-on-r1-speed/summary.json) / [起動ログ](../../runs/period-006-placement-triage-20261127-a-iq3m-q4v-cpu29-on-r1/logs/llama-server.log)

### CPU KVとexpertキャッシュ256 MiB

IQ3_M、CPU MoE 29層、mmap、MTP OFF、マイクロバッチ128。各条件1回。4構成で短文と長い生成のリクエストハッシュと実入出力数が一致した。

| 本体KV | expertキャッシュ指定 | 4,096入力／256出力 | 128入力／2,048出力 | 長い生成のdecode | 最小空きRAM | 最大専用VRAM |
|---|---:|---:|---:|---:|---:|---:|
| GPU F16/F16 | 0 MiB | 29.253 s | 57.603 s | 35.99 tok/s | 3.01 GiB | 7,389 MiB |
| CPU F16/F16 | 0 MiB | 39.869 s | 106.165 s | 19.43 tok/s | 2.32 GiB | 6,017 MiB |
| GPU Q8_0/Q8_0 | 0 MiB | 29.188 s | 55.666 s | 37.26 tok/s | 3.65 GiB | 6,791 MiB |
| GPU Q8_0/Q8_0 | 256 MiB | 32.711 s | 73.473 s | 28.14 tok/s | 3.52 GiB | 7,071 MiB |

CPU配置の試行では `--no-kv-offload` により、F16 KV 1,280 MiBと再帰状態62.81 MiBの割当先がCPUに移った。GPU作業領域は374から333 MiBに下がった。固定ビルドの実装では、該当するAttention演算のKV保持から出力までをCPUへ割り当てる。VRAMピークは1,372 MiB低下、4,096入力のprefillは184.52から163.09 tok/s、長い生成の総時間は84.3%増。CPU KVは速度とVRAMの交換条件が大きい候補として長文も測る。[Attentionグラフの割当](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/src/llama-graph.cpp#L3021-L3024)

キャッシュ256 MiB指定では、10,428 MiBのホスト側expertに対してCUDA0に254.20 MiBを確保した。起動ログでミスのCPU担当率0%を確認。短文は3.52秒、長い生成は17.81秒延びた。この試行の終了方式で取得できたのは起動時の割当まで。長文試験では正常終了時の実ヒット、実ミス、CPU処理数と転送量も残す。現在の速度差は、この構成と入力に対する観測。

- [CPU KVの速度](../../runs/period-006-placement-triage-20261127-a-iq3m-f16-cpu-kv-r1-speed/summary.json) / [CPU割当の起動ログ](../../runs/period-006-placement-triage-20261127-a-iq3m-f16-cpu-kv-r1/logs/llama-server.log)
- [キャッシュ256 MiBの速度](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cache256-r1-speed/summary.json) / [キャッシュ割当の起動ログ](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cache256-r1/logs/llama-server.log)

### expertキャッシュ512 MiBとミスのCPU担当率

IQ3_M、CPU MoE 30層、mmap、GPU Q8_0/Q8_0 KV、MTP OFF、マイクロバッチ128。キャッシュOFFと512 MiB指定でCPU担当率0%、50%、95%の4件を各1回比較した。2負荷のリクエストハッシュ、固定入出力数、プロセス終了を生データと照合した。

| キャッシュ | ミスのCPU担当率設定 | 4,096入力／256出力 | 128入力／2,048出力 | 長い生成のdecode | 最小空きRAM | 最大専用VRAM |
|---|---:|---:|---:|---:|---:|---:|
| OFF | — | 29.966 s | 60.137 s | 34.46 tok/s | 3.44 GiB | 6,463 MiB |
| 512 MiB | 0% | 31.980 s | 64.841 s | 31.95 tok/s | 3.57 GiB | 6,997 MiB |
| 512 MiB | 50% | 30.561 s | 55.458 s | 37.44 tok/s | 3.55 GiB | 7,001 MiB |
| 512 MiB | 95% | 29.765 s | 50.055 s | 41.53 tok/s | 3.36 GiB | 7,001 MiB |

キャッシュ有効の3件はホスト側expert 10,758 MiBに対し、CUDA0に511.24 MiBを確保した。キャッシュOFFに対して95%設定では長い生成の総時間が10.08秒（16.8%）縮まり、専用VRAMピークが538 MiB増えた。短文総時間の差は0.20秒。CPU担当率は設定値で、これらの試行は実際のヒット数・CPUミス処理数を出す正常終了経路の導入前に実行した。

温度0、同一の入力トークン列でも、出力はキャッシュOFFと途中から分岐した。OFFと共有する先頭トークン数は0%／50%／95%の順に、短文で124／93／75、長い生成で11／166／154。生成長は一致するが、選ばれる後続トークンやexpertが測定時間に影響する可能性がある。確認時は別の固定入力を使い、性能と品質を測る。`tools/verify_placement64k.py` は応答のトークン列から再計算したSHA-256も返す。

- [キャッシュOFF](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu30-off-r1-speed/summary.json)
- [512 MiB・0%の速度](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu30-cache512-r1-speed/summary.json) / [割当ログ](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu30-cache512-r1/logs/llama-server.log)
- [512 MiB・50%の速度](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu30-cache512-share50-r1-speed/summary.json) / [割当ログ](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu30-cache512-share50-r1/logs/llama-server.log)
- [512 MiB・95%の速度](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu30-cache512-share95-r1-speed/summary.json) / [割当ログ](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu30-cache512-share95-r1/logs/llama-server.log)

### 初期比較の終了とQ4_K_M対照の再探索

2026-11-27 12:35:51 JSTに20構成の初期比較が終了した。16件完走、4件保護停止。完走した16構成は全件を32,768／61,440入力の長文試験に送った。CPU MoE 31層・expertキャッシュ1,024 MiB指定のIQ3_Mは、11,088 MiBのホスト側expertに対し1,022.74 MiBをCUDA0に確保し、4,096入力／256出力を32.952秒、128入力／2,048出力を56.575秒で完走。ピーク専用VRAMは7,179 MiB、最小空きRAMは3.55 GiB。CPU層数も変更しているため、他のキャッシュサイズとの差には配置差が含まれる。[初期比較の全件状態](../../runs/period-006-placement-triage-20261127-a/summary.json) / [1,024 MiB指定の速度](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu31-cache1024-r1-speed/summary.json)

Q4_K_Mの3件はmmapで予熱を完走し、4,096入力の処理中に空き物理RAMが2 GiB未満となる状態を監視側が3回連続で検出したため停止した。各短文リクエストの応答イベントは0件。メモリ時系列の最小値はサーバー停止処理を含むサンプルから計算した。

| CPU MoE／本体KV | 最小空きRAM | 最大専用VRAM | 停止時刻（JST） |
|---|---:|---:|---:|
| 32層／GPU Q8_0 | 1.096 GiB | 6,759 MiB | 12:33:23 |
| 32層／GPU F16 | 1.046 GiB | 7,353 MiB | 12:34:37 |
| 33層／GPU F16 | 1.103 GiB | 6,921 MiB | 12:35:51 |

F16品質対照の確保に向け、同じQ4_K_MファイルとF16 KVで `--load-mode none`・CPU MoE 32／31層を試す。補足試験は現在の長文ブロック完了後に直列実行する。完走した補足構成に長文負荷をかけ、メモリ基準を満たす先頭の対照でHumanEvalとBFCLを開始する。補足試験は `20261127-q4-pinned` をブロック名の末尾に使う。[補足行列](configs/placement-matrix-q4-pinned.json)

初期ブロックの保護停止ログ4件でユーザーディレクトリ名を匿名化した。各ログの匿名化前後のハッシュと非公開原本を保持している。[変更したログの一覧](../../publication/period-006-placement-triage-20261127-a-redactions.json)

### 長文試験の最初の対照

初期比較の同一構成を、別の起動で32,768トークンと61,440トークンの入力にかけた。IQ3_M、CPU MoE 29層、mmap、GPU Q8_0 K/V、MTP OFF、キャッシュ0、マイクロバッチ128。どちらも応答で256トークンを数え、サーバーの入力処理トークン数、予期した出力上限での終了、入力キャッシュ0、トランケーションなしを照合した。各負荷1回。

| 入力／出力 | 経過時間 | 最初のトークン | 入力処理 | 生成 | 負荷中のページ入力サンプル数／最大ページ毎秒 |
|---|---:|---:|---:|---:|---:|
| 32,768／256 | 189.487 s | 181.175 s | 180.90 tok/s | 30.69 tok/s | 11／2,464 |
| 61,440／256 | 357.881 s | 349.604 s | 175.77 tok/s | 30.83 tok/s | 20／853 |

全254サンプルの最小空きRAMは3.55 GiB、最大専用VRAMは6,791 MiB、最高GPU温度は71°C。負荷中のWindowsページ入力は単調時計でリクエストと照合した。32Kで1,024ページ/秒以上のサンプルがあったが、基準の3回連続には達しなかった。ページ入力はシステム全体のカウンター。`tools/verify_placement64k.py` でトークン・時刻・メモリを再集計できる。[長文の生データと結果](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu29-off-r1-speed/summary.json) / [メモリ時系列](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu29-off-r1/logs/memory.jsonl)

### 長文でのMTP ON／OFF

直前のIQ3_M・CPU MoE 29層の対照と同じ起動引数にMTPを追加した試行。32,768／61,440入力の各リクエストハッシュがOFFと一致し、各256出力、入力キャッシュ0、トランケーションなしを確認した。各条件1回。

| 入力／出力 | OFF総時間 | ON総時間 | OFF生成 | ON生成 | ONで採用した草案トークン／生成した草案 |
|---|---:|---:|---:|---:|---:|
| 32,768／256 | 189.487 s | 190.315 s | 30.69 tok/s | 36.65 tok/s | 167／263 |
| 61,440／256 | 357.881 s | 360.315 s | 30.83 tok/s | 30.44 tok/s | 154／301 |

32K入力でMTP ONの生成部分は速く、最初のトークンまでは181.175→183.355秒だった。60K入力での最初のトークンまでは349.604→351.935秒。両負荷でONの総時間が0.83秒／2.43秒長かった。ONの最小空きRAMは2.54 GiB、最大専用VRAMは7,847 MiB。両条件とも負荷中のページ入力サンプルが31個あり、1,024ページ/秒以上の3回連続は観測されなかった。出力トークン列のハッシュは両負荷でONとOFFで異なった。長文の順位と品質は確認用の入力と反復で判定する。[ONの速度と生データ](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu29-on-r1-speed/summary.json) / [ONのメモリ時系列](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu29-on-r1/logs/memory.jsonl)

### 長文でのCPU MoE 28層／29層

IQ3_M、mmap、GPU Q8_0 KV、MTP OFF、expertキャッシュ0、マイクロバッチ128で、ルーティング対象のexpertを1層分GPUに移した。各条件1回。入出力トークン数と両負荷のリクエストハッシュが一致した。

| 入力／出力 | 29層の総時間 | 28層の総時間 | 29層のprefill | 28層のprefill |
|---|---:|---:|---:|---:|
| 32,768／256 | 189.487 s | 183.042 s | 180.90 tok/s | 186.93 tok/s |
| 61,440／256 | 357.881 s | 343.903 s | 175.77 tok/s | 183.09 tok/s |

28層の60K入力では総時間が13.98秒（3.9%）短縮し、最初のトークンまでも349.60→335.60秒に縮んだ。60K入力での生成速度は30.83→30.74 tok/s。32Kでは出力トークン列も一致し、60Kでは分岐した。28層の245サンプルでは最大専用VRAM 7,187 MiB（29層より396 MiB増）、最小空きRAM 3.61 GiB。32Kと60Kの負荷窓でページ入力の有効サンプルは10件と20件。システム全体の最大ページ入力はそれぞれ13,153と13,388ページ/秒で、リクエスト内3サンプル連続の超過は観測されなかった。[28層の速度と生データ](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu28-off-r1-speed/summary.json) / [28層のメモリ時系列](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu28-off-r1/logs/memory.jsonl)

### MTP ONでのCPU MoE 29層／30層

IQ3_M、mmap、GPU Q8_0 KV、MTP ON、expertキャッシュ0、マイクロバッチ128。ルーティング対象のexpertを1層分GPUからCPUに移した。リクエストハッシュ、実入出力数、入力キャッシュ0、トランケーションなしを照合した。各条件1回。

| 入力／出力 | 29層の総時間 | 30層の総時間 | 29層の最初のトークン | 30層の最初のトークン | 30層で採用した草案トークン／生成した草案 |
|---|---:|---:|---:|---:|---:|
| 32,768／256 | 190.315 s | 195.853 s | 183.355 s | 188.497 s | 166／265 |
| 61,440／256 | 360.315 s | 371.475 s | 351.935 s | 362.751 s | 152／307 |

30層の264サンプルでは最大専用VRAM 7,517 MiB（29層より330 MiB減）、最小空きRAM 2.60 GiB（29層は2.54 GiB）。起動ログで両条件とも本体Q8_0 KV 680 MiBと草案F16 KV 128 MiBがCUDA0上にあり、CUDA0のモデルバッファは6,320.57→5,990.57 MiB。32Kでは出力トークン列が分岐し、60Kでは一致した。30層のページ入力は32Kで有効11件・最大26ページ/秒、60Kで21件・最大0ページ/秒。60Kの総時間は11.16秒延び、うち最初のトークンまでの差が10.82秒だった。[30層の速度と生データ](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu30-on-r1-speed/summary.json) / [30層のメモリ時系列](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu30-on-r1/logs/memory.jsonl)

### 長文でのホスト重みの読み込み方式

IQ3_M、CPU MoE 29層、GPU Q8_0 KV、MTP OFF、expertキャッシュ0、マイクロバッチ128。`mmap` と `--load-mode none` の各1回で、両負荷のリクエストハッシュと応答トークン列のハッシュがそれぞれ一致した。GPUのモデルバッファ5,464.21 MiBとKV 680 MiBも一致し、ホストのモデルバッファ10,636.40 MiBは `CPU_Mapped` からピン留めされた `CUDA_Host` に変わった。

| 測定値 | `mmap` | `none` |
|---|---:|---:|
| 起動からAPI準備まで | 4.815 s | 15.783 s |
| 32,768入力／256出力 | 189.487 s | 169.460 s |
| 61,440入力／256出力 | 357.881 s | 318.648 s |
| 61,440入力のprefill | 175.77 tok/s | 198.01 tok/s |
| 61,440入力後の生成 | 30.83 tok/s | 30.67 tok/s |
| 最小空き物理RAM | 3.55 GiB | 8.71 GiB |
| 最大プロセスプライベート | 7.97 GiB | 18.35 GiB |
| 最大プロセスワーキングセット | 16.17 GiB | 11.22 GiB |
| 最大専用VRAM | 6,791 MiB | 6,791 MiB |

60K入力の総時間は39.23秒（11.0%）短縮し、最初のトークンまでは349.60→310.33秒だった。起動時間は10.97秒増えた。`none` の234メモリサンプルのうち、32Kと60Kのリクエスト内で有効なページ入力サンプルは9件と19件、最大8,498と196ページ/秒。両条件とも同一リクエスト内で1,024ページ/秒以上が3回連続する事象は観測されなかった。WindowsのファイルキャッシュはOS管理。起動時間と空きRAMの比較はこの2試行の観測値。[noneの速度と生データ](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu29-none-r1-speed/summary.json) / [起動ログ](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu29-none-r1/logs/llama-server.log) / [メモリ時系列](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu29-none-r1/logs/memory.jsonl)

### 長文を含む4負荷での生成CPUスレッド数

IQ3_M、CPU MoE 29層、mmap、GPU Q8_0 KV、MTP OFF、expertキャッシュ0。`-tb 8` を固定し、生成CPUスレッド数 `-t` を8から6に変更した。短文と長い生成は初期比較、32Kと60Kの入力は長文試験から採った。各負荷は1回ずつで、全4負荷でリクエストと出力トークン列のハッシュが一致した。

| 入力／出力 | 8スレッドの総時間 | 6スレッドの総時間 | 8スレッドの生成 | 6スレッドの生成 |
|---|---:|---:|---:|---:|
| 4,096／256 | 29.188 s | 29.360 s | 37.40 tok/s | 34.74 tok/s |
| 32,768／256 | 189.487 s | 188.183 s | 30.69 tok/s | 33.38 tok/s |
| 61,440／256 | 357.881 s | 354.266 s | 30.83 tok/s | 30.30 tok/s |
| 128／2,048 | 55.666 s | 59.024 s | 37.26 tok/s | 35.12 tok/s |

6スレッドは60Kの総時間が3.62秒縮み、2,048出力の総時間が3.36秒延びた。長文試験の最大専用VRAMは両条件とも6,791 MiB。6スレッドの252メモリサンプルでは最小空きRAMが3.78 GiB。32Kと60Kに紐付く有効なページ入力サンプルは11件と20件、最大値は0と48ページ/秒。生成の得失が負荷で変わるため、反復確認でばらつきと併せて評価する。[6スレッドの長文実測](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu29-t6-r1-speed/summary.json) / [メモリ時系列](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu29-t6-r1/logs/memory.jsonl)

### マイクロバッチ256の長文検証

IQ3_M、CPU MoE 29層、mmap、GPU Q8_0 KV、MTP OFF、expertキャッシュ0。`-b 512` を固定し `-ub` を128→256に変更した。4負荷でリクエストハッシュと実入出力数が一致し、入出力は各条件1回の観測。

| 入力／出力 | `-ub 128` 総時間 | `-ub 256` 総時間 | `-ub 128` prefill | `-ub 256` prefill |
|---|---:|---:|---:|---:|
| 4,096／256 | 29.188 s | 20.241 s | 183.31 tok/s | 306.85 tok/s |
| 32,768／256 | 189.487 s | 116.791 s | 180.90 tok/s | 300.76 tok/s |
| 61,440／256 | 357.881 s | 209.164 s | 175.77 tok/s | 306.11 tok/s |
| 128／2,048 | 55.666 s | 55.960 s | 178.38 tok/s | 178.47 tok/s |

60Kでは総時間が148.72秒（41.6%）短縮し、最初のトークンまでは349.60→200.76秒、生成は30.83→30.36 tok/s。出力トークン列は4K・32K・60Kで分岐し、2,048出力の負荷では一致した。`-ub 256` でGPU作業領域は374→396 MiB、長文試験の最大専用VRAMは6,791→6,801 MiB。KVは両方とも680 MiB。256側の153メモリサンプルでは最小空きRAMは3.77 GiB。リクエスト内のページ入力は32Kで有効7件・最大3ページ/秒、60Kで12件・最大15ページ/秒。マイクロバッチとホストピン留め・MTP・expertキャッシュの組み合わせは別の補足行列で確認する。[256の長文実測](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu29-ub256-r1-speed/summary.json) / [起動ログ](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu29-ub256-r1/logs/llama-server.log) / [メモリ時系列](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu29-ub256-r1/logs/memory.jsonl)

### GPU上のF16 KVとQ8_0 KVの長文比較

IQ3_M、mmap、CPU MoE 29層、MTP OFF、expertキャッシュ0、マイクロバッチ128。KVの精度だけを変更した。初期比較と長文試験の4負荷で、Q8_0とF16のリクエストハッシュが一致し、実入力数・出力数を確認した。出力トークン列は4負荷とも条件間で異なった。各条件1回。

| 入力／出力 | Q8_0総時間 | F16総時間 | Q8_0 最初のトークン | F16 最初のトークン |
|---|---:|---:|---:|---:|
| 32,768／256 | 189.487 s | 197.212 s | 181.175 s | 189.386 s |
| 61,440／256 | 357.881 s | 354.165 s | 349.604 s | 345.834 s |

F16の本体KVは1,280 MiB、Q8_0は680 MiBで、いずれもCUDA0の65,536セル。試行全体の最大専用VRAMは6,791→7,389 MiB。F16の260サンプルで最小空きRAMは3.64 GiB。F16の有効ページ入力サンプルと最大値は32Kで11件・12,266ページ/秒、60Kで20件・1,732ページ/秒。いずれのリクエストも1,024ページ/秒以上が3回連続する事象は観測されなかった。F16の予熱は13.62秒、Q8_0の予熱は4.26秒で、上のリクエスト時間には含めていない。32Kと60Kで総時間の大小が逆転したため、精度の採否は別途の品質・反復で確認する。[F16の長文実測](../../runs/period-006-placement-longscreen-20261127-a-iq3m-f16-cpu29-r1-speed/summary.json) / [起動ログ](../../runs/period-006-placement-longscreen-20261127-a-iq3m-f16-cpu29-r1/logs/llama-server.log) / [メモリ時系列](../../runs/period-006-placement-longscreen-20261127-a-iq3m-f16-cpu29-r1/logs/memory.jsonl)

2026-11-27、CPU MoE 30層のキャッシュOFFと、512 MiB・CPUミス担当率95%を対にした演算配置の診断を `20261127-cache95` のブロック名で予約した。補足のマイクロバッチ試験の後に起動する。[診断の収録項目](PLACEMENT_EVIDENCE.md)

### MTP ONでのQ4_0値KVの長文検証

IQ3_M、CPU MoE 29層、mmap、GPU上のQ8_0キー、MTP ON、expertキャッシュ0、マイクロバッチ128。値KVをQ8_0→Q4_0に変更した。各条件1回で、全4負荷のリクエストハッシュと実入力・出力数が一致し、出力トークン列は4負荷とも条件間で異なった。

| 入力／出力 | Q8_0値 総時間 | Q4_0値 総時間 | Q8_0値 採用／草案 | Q4_0値 採用／草案 |
|---|---:|---:|---:|---:|
| 32,768／256 | 190.315 s | 190.598 s | 167／263 | 158／287 |
| 61,440／256 | 360.315 s | 358.592 s | 154／301 | 171／249 |

本体KVは680→520 MiB、草案のF16 KVは128 MiBで一致。長文試験の最大専用VRAMは7,847→7,687 MiB（160 MiB減）で、Q4_0値の255メモリサンプルでの最小空きRAMは2.54 GiB。Q4_0値の有効ページ入力サンプル数と最大値は32Kで11件・60ページ/秒、60Kで20件・524ページ/秒。60Kの生成は30.44→36.38 tok/sだった。Q4_0値の60K試行中の13:54 JST前後に保存済み記録の読み取り検証を行った。今回の1.72秒の総時間差は単発観測であり、品質確認と反復測定で評価する。[Q4_0値の長文実測](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q4v-cpu29-on-r1-speed/summary.json) / [起動ログ](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q4v-cpu29-on-r1/logs/llama-server.log) / [メモリ時系列](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q4v-cpu29-on-r1/logs/memory.jsonl)

### 同じF16 KVのCPU／GPU配置での長文比較

IQ3_M、CPU MoE 29層、mmap、MTP OFF、expertキャッシュ0、マイクロバッチ128。`--no-kv-offload` を変え、F16 KVと再帰状態をCPUまたはGPUに置いた。全4負荷でリクエストと出力トークン列のハッシュが配置間で一致した。各条件1回。

| 入力／出力 | GPU KV総時間 | CPU KV総時間 | GPU KVでの生成 | CPU KVでの生成 |
|---|---:|---:|---:|---:|
| 32,768／256 | 197.212 s | 233.404 s | 32.59 tok/s | 8.79 tok/s |
| 61,440／256 | 354.165 s | 434.977 s | 30.62 tok/s | 6.44 tok/s |

両配置とも65,536セル・F16 KV 1,280 MiBと再帰状態62.81 MiB。CPU配置は最大専用VRAMが7,389→6,017 MiB（1,372 MiB減）、最小空きRAMは3.64→2.25 GiB。60Kでは総時間が80.81秒（22.8%）延び、最初のトークンまでは345.83→395.39秒だった。CPU配置の309メモリサンプルのうち、負荷中のページ入力は32Kで13件・最大0ページ/秒、60Kで25件・最大3ページ/秒。CPU配置は長文でもメモリ基準を満たして完走した。[CPU KVの長文実測](../../runs/period-006-placement-longscreen-20261127-a-iq3m-f16-cpu-kv-r1-speed/summary.json) / [起動ログ](../../runs/period-006-placement-longscreen-20261127-a-iq3m-f16-cpu-kv-r1/logs/llama-server.log) / [メモリ時系列](../../runs/period-006-placement-longscreen-20261127-a-iq3m-f16-cpu-kv-r1/logs/memory.jsonl)

64K境界検証の第1ブロック `20261127-firstverified` を予約した。演算配置の診断終了後に、元の実験とマイクロバッチ補足実験の完了済みデータから優先候補を選び、順に固定長とThinking ONの境界条件を測る。選定根拠と後続構成はブロックのマニフェストに保存する。[境界検証の手順](PLAN.md)

### expertキャッシュ256 MiBの長文比較と実ヒット統計

IQ3_M、CPU MoE 29層、mmap、GPU Q8_0 KV、MTP OFF、マイクロバッチ128。キャッシュのみ0→256 MiB指定。長文の各負荷1回で同一リクエストを照合し、それぞれ256出力を確認。出力トークン列は条件間で分岐した。

| 入力／出力 | キャッシュOFF総時間 | 256 MiB総時間 | OFF生成 | 256 MiB生成 |
|---|---:|---:|---:|---:|
| 32,768／256 | 189.487 s | 194.315 s | 30.69 tok/s | 24.99 tok/s |
| 61,440／256 | 357.881 s | 379.262 s | 30.83 tok/s | 23.75 tok/s |

ホスト側expert 10,428 MiBに対し、CUDA0に254.20 MiBを確保。最大専用VRAMは6,791→7,071 MiB、キャッシュ試行の最小空きRAMは3.47 GiB。負荷中の有効ページ入力は32Kで11件・最大0ページ/秒、60Kで22件・最大3ページ/秒。

`CTRL_BREAK_EVENT` で正常終了し、b12751の実ヒット統計を収録できた。マイクロバッチ8以下でヒット32,774回、ミス102,412回（CPUで計算したミス0回）、ヒット率24.24%、アップロード144,263.11 MiB。大きいバッチでは、キャッシュからのexpertコピー330,849回、154,516.83 MiBが別カウンターに出た。いずれも予熱を含む試行全体の累計。生成の速度差とカウンターはこのキャッシュ容量・CPU担当率設定での観測。次の512 MiB各条件でCPU計算との交換条件を測る。[速度と生データ](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cache256-r1-speed/summary.json) / [終了時統計ログ](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cache256-r1/logs/llama-server.log) / [終了記録](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cache256-r1/configs/cleanup.json)

### CPU MoE 30層のキャッシュOFF対照

IQ3_M、mmap、GPU Q8_0 KV、マイクロバッチ128、expertキャッシュ0。512 MiBキャッシュを比較する30層・MTP OFF対照を収録した。29層・MTP OFF、および同じ30層・MTP ONとも、初期比較と長文試験の全4負荷でリクエストハッシュと実トークン数が一致した。各条件1回の観測。

| 入力／出力 | 29層 MTP OFF | 30層 MTP OFF | 30層 MTP ON |
|---|---:|---:|---:|
| 32,768／256 | 189.487 s | 194.250 s | 195.853 s |
| 61,440／256 | 357.881 s | 369.187 s | 371.475 s |
| 長文試験の最大専用VRAM | 6,791 MiB | 6,463 MiB | 7,517 MiB |

30層・MTP OFFは261メモリサンプルで最小空きRAM 3.36 GiB。負荷中の有効ページ入力は32Kで11件・最大0ページ/秒、60Kで21件・最大3,587ページ/秒。1,024ページ/秒以上の3回連続は観測されなかった。30層でMTPを有効にした60K試行は2.29秒長く、専用VRAMは1,054 MiB増えた。比較した出力トークン列はどの負荷も30層MTP OFFの対照と異なった。[30層・MTP OFFの長文実測](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu30-off-r1-speed/summary.json) / [メモリ時系列](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu30-off-r1/logs/memory.jsonl)

第1境界ブロックの後に、同じ境界判定で合格した構成を品質比較へ送る処理を予約した。固定長抽出・Thinking ONとRAM・VRAM・ページ入力を再検証し、Q4_K_M・F16対照の完走と採点の照合を経て開始する。[境界と品質の手順](PLAN.md)

### expertキャッシュ512 MiB・CPUミス担当率0%の長文比較

IQ3_M、CPU MoE 30層、mmap、GPU Q8_0 KV、MTP OFF、マイクロバッチ128。キャッシュのみOFFから512 MiB指定（CPUミス担当率0%）に変更した。長文の2負荷ともリクエストハッシュと実入出力数が一致し、応答トークン列は分岐した。各条件1回。

| 入力／出力 | OFF総時間 | 512 MiB総時間 | OFF prefill | 512 MiB prefill |
|---|---:|---:|---:|---:|
| 32,768／256 | 194.250 s | 202.500 s | 175.79 tok/s | 169.60 tok/s |
| 61,440／256 | 369.187 s | 410.695 s | 170.41 tok/s | 153.18 tok/s |

60Kの総時間は41.51秒（11.2%）延び、最初のトークンまでは360.59→401.13秒、生成は29.67→26.68 tok/s。ホスト側expert 10,758 MiBに対してCUDA0のキャッシュは511.24 MiB。最大専用VRAMは6,463→6,997 MiBで、キャッシュ有効時は285メモリサンプルの最小空きRAMが3.39 GiB。負荷中のページ入力は32Kで有効12件・最大3ページ/秒、60Kで23件・最大35ページ/秒。

正常終了時のマイクロバッチ8以下の統計はヒット57,286回、ミス82,571回、ヒット率40.96%、CPU処理ミス0回、アップロード116,524.80 MiB。大きいバッチのキャッシュからのコピーは652,503回、304,672.24 MiB。いずれも起動内の累計。CPUミス担当率50%／95%はこの条件と比較し、実際のCPU処理数と転送量も照合する。[速度と生データ](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu30-cache512-r1-speed/summary.json) / [割当・終了時統計ログ](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu30-cache512-r1/logs/llama-server.log)

初回の反復確認も予約した。第1候補品質ブロックとF16対照を生データから検証し、品質許容差を満たした候補に、独立した確認入力で4負荷を各5回実施する。入場記録と最初の集計を残し、補足Q4_K_Mやその他の候補は境界・品質・速度の実測に基づいて引き続き評価する。[反復確認の手順](PLAN.md)

### expertキャッシュ512 MiB・CPUミス担当率50%の長文比較

IQ3_M、CPU MoE 30層、mmap、GPU Q8_0 KV、MTP OFF、マイクロバッチ128。キャッシュ有効の2条件はいずれもホスト側expert 10,758 MiBに対してCUDA0に511.24 MiBを確保した。各条件1回で、2負荷のリクエストハッシュと実入出力数が3条件で一致した。応答トークン列は32Kで3条件とも異なり、60Kでは0%と50%が一致した。

| 入力／出力 | キャッシュOFF総時間 | 0%総時間 | 50%総時間 | OFF／0%／50%の生成速度 |
|---|---:|---:|---:|---:|
| 32,768／256 | 194.250 s | 202.500 s | 201.892 s | 32.62／27.52／32.03 tok/s |
| 61,440／256 | 369.187 s | 410.695 s | 402.322 s | 29.67／26.68／29.97 tok/s |

60Kで担当率を0%から50%にすると、最初のトークンまでは401.13→393.81秒、総時間は8.37秒短縮した。50%とキャッシュOFFの60K prefillは156.02対170.41 tok/sで、50%の総時間は33.14秒長かった。50%設定は280メモリサンプルで最大専用VRAM 7,001 MiB、最小空きRAM 3.15 GiB。ページ入力は32Kで有効12件・最大3ページ/秒、60Kで22件・最大94,730ページ/秒。1,024ページ/秒以上の3回連続は観測されなかった。

0%と50%はともに `CTRL_BREAK_EVENT` で終了コード0。50%のマイクロバッチ8以下はヒット56,220回、ミス83,639回、CPU計算ミス41,635回（実測49.78%）、ヒット率40.20%。アップロードは116,524.80→59,270.58 MiB（49.13%減）。大きいバッチのキャッシュからのコピーは652,503→599,115回、304,672.24→279,806.23 MiB。カウンターは予熱を含む起動全体の累計。リクエスト別の時刻は速度側の生データで追跡できる。[速度と生データ](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu30-cache512-share50-r1-speed/summary.json) / [終了時統計ログ](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu30-cache512-share50-r1/logs/llama-server.log) / [メモリ時系列](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu30-cache512-share50-r1/logs/memory.jsonl)

### expertキャッシュ512 MiB・CPUミス担当率95%と4負荷の比較

IQ3_M、CPU MoE 30層、mmap、GPU Q8_0 KV、MTP OFF、マイクロバッチ128。初期試験と長文試験をつなぎ、4条件で各負荷のリクエストハッシュと実入力・出力数が一致したことを確認した。下表は各条件・負荷1回の総時間。95%設定の長文2負荷の応答トークン列はOFF・0%・50%のいずれとも異なった。

| 入力／出力 | キャッシュOFF | 512 MiB・0% | 512 MiB・50% | 512 MiB・95% |
|---|---:|---:|---:|---:|
| 4,096／256 | 29.966 s | 31.980 s | 30.561 s | 29.765 s |
| 128／2,048 | 60.137 s | 64.841 s | 55.458 s | 50.055 s |
| 32,768／256 | 194.250 s | 202.500 s | 201.892 s | 201.337 s |
| 61,440／256 | 369.187 s | 410.695 s | 402.322 s | 399.308 s |

128入力／2,048出力では、OFF→95%で生成速度が34.46→41.53 tok/s、総時間が10.08秒短縮した。60Kでは生成速度29.67→33.65 tok/sに対してprefillは170.41→156.86 tok/s。最初のトークンまでは360.59→391.73秒、総時間は30.12秒延びた。同じ構成変更で、総時間の優劣が負荷によって逆転した。[95%の初期試験](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu30-cache512-share95-r1-speed/summary.json) / [95%の長文試験](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu30-cache512-share95-r1-speed/summary.json)

95%の長文試験はCUDA0に511.24 MiBを確保し、278メモリサンプルで最大専用VRAM 7,001 MiB、最小空きRAM 3.53 GiB。ページ入力は32Kで有効11件・最大120ページ/秒、60Kで23件・最大0ページ/秒。`CTRL_BREAK_EVENT` で終了コード0。マイクロバッチ8以下はヒット43,556回、ミス96,299回、CPU計算ミス91,105回（実測94.61%）、ヒット率31.14%。アップロードは7,306.66 MiBで0%比93.73%減。大きいバッチではキャッシュから620,850回・289,898.30 MiBをコピーした。カウンターは予熱を含む起動全体の累計。[割当・終了時統計ログ](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu30-cache512-share95-r1/logs/llama-server.log) / [メモリ時系列](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu30-cache512-share95-r1/logs/memory.jsonl)

### expertキャッシュ1,024 MiB指定の長文結果

IQ3_M、CPU MoE 31層、mmap、GPU Q8_0 KV、MTP OFF、マイクロバッチ128、CPUミス担当率0%。ホスト側expert 11,088 MiBに対してCUDA0に1,022.74 MiBを確保した。32,768入力／256出力は227.950秒（TTFT 219.58秒、prefill 149.24 tok/s、生成30.46 tok/s）、61,440入力／256出力は447.876秒（TTFT 439.46秒、prefill 139.81 tok/s、生成30.33 tok/s）。512 MiB・CPU MoE 30層・CPU担当率0%と4負荷のリクエストと応答トークン列が一致した。60Kの総時間は37.18秒長かった。CPU MoE層数も異なるため、両構成の比較になる。

長文試験313サンプルで最大専用VRAM 7,179 MiB、最小空きRAM 3.55 GiB。負荷中のページ入力は32Kで有効13件・最大0ページ/秒、60Kで26件・最大31,914ページ/秒。1,024ページ/秒以上の3回連続は観測されなかった。`CTRL_BREAK_EVENT` で終了コード0。マイクロバッチ8以下はヒット83,386回、ミス61,129回、ヒット率57.70%、CPU処理ミス0回、アップロード86,557.20 MiB。大きいバッチのキャッシュからのコピーは1,268,295回・591,561.87 MiB。すべて予熱を含む起動内の累計。[長文の速度と生データ](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu31-cache1024-r1-speed/summary.json) / [割当・終了時統計](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu31-cache1024-r1/logs/llama-server.log) / [メモリ時系列](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu31-cache1024-r1/logs/memory.jsonl)

### 当初の配置行列の4負荷集計

2026-11-27 15:15:23 JSTに長文ブロックが終了した。初期比較20構成のうち16構成が完走し、残り4構成は保護停止（VRAM 1件、RAM 3件）。長文試験は入場した16構成すべてが完走し、サンプル上の空きRAM 2 GiBと専用VRAM 7,932 MiBの基準を満たした。同一構成の初期・長文試験の起動条件、全候補の負荷別リクエストハッシュ、実入出力数を保存済みのデータから照合した。[初期比較全件](../../runs/period-006-placement-triage-20261127-a/summary.json) / [長文試験全件](../../runs/period-006-placement-longscreen-20261127-a/summary.json) / [収録・除外の根拠](../../runs/period-006-placement-longscreen-20261127-a/configs/admission.json)

4負荷は各構成1回。時間は秒、VRAMはMiB、空きRAMはGiB。最大／最小は初期・長文試験の起動内サンプルから求めた。遅延指数は各負荷の時間を同じ負荷の `iq3m-q8-cpu29-off` で割った4比の幾何平均。構成IDと実引数の対応は長文ブロックの `configs/` にある。

| 構成 | 4,096／256 | 32,768／256 | 61,440／256 | 128／2,048 | 遅延指数 | 最大VRAM | 最小空きRAM |
|---|---:|---:|---:|---:|---:|---:|---:|
| `iq3m-q8-cpu29-ub256` | 20.24 | 116.79 | 209.16 | 55.96 | 0.7079 | 6,801 | 3.61 |
| `iq3m-q8-cpu29-none` | 26.26 | 169.46 | 318.65 | 57.33 | 0.9268 | 6,791 | 8.46 |
| `iq3m-q8-cpu28-off` | 28.68 | 183.04 | 343.90 | 55.12 | 0.9749 | 7,187 | 3.56 |
| `iq3m-q8-cpu29-off` | 29.19 | 189.49 | 357.88 | 55.67 | 1.0000 | 6,791 | 3.55 |
| `iq3m-q8-cpu29-t6` | 29.36 | 188.18 | 354.27 | 59.02 | 1.0119 | 6,791 | 3.64 |
| `iq3m-f16-cpu29` | 29.25 | 197.21 | 354.16 | 57.60 | 1.0166 | 7,389 | 3.01 |
| `iq3m-q8-cpu30-cache512-share95` | 29.77 | 201.34 | 399.31 | 50.06 | 1.0211 | 7,001 | 3.36 |
| `iq3m-q8-cpu29-on` | 28.53 | 190.32 | 360.32 | 61.55 | 1.0225 | 7,847 | 2.54 |
| `iq3m-q4v-cpu29-on` | 29.18 | 190.60 | 358.59 | 61.22 | 1.0260 | 7,687 | 2.53 |
| `iq3m-q8-cpu30-off` | 29.97 | 194.25 | 369.19 | 60.14 | 1.0407 | 6,463 | 3.36 |
| `iq3m-q8-cpu30-on` | 29.51 | 195.85 | 371.48 | 63.15 | 1.0532 | 7,517 | 2.58 |
| `iq3m-q8-cpu30-cache512-share50` | 30.56 | 201.89 | 402.32 | 55.46 | 1.0573 | 7,001 | 3.15 |
| `iq3m-q8-cpu30-cache512` | 31.98 | 202.50 | 410.70 | 64.84 | 1.1185 | 6,997 | 3.39 |
| `iq3m-q8-cache256` | 32.71 | 194.31 | 379.26 | 73.47 | 1.1260 | 7,071 | 3.47 |
| `iq3m-q8-cpu31-cache1024` | 32.95 | 227.95 | 447.88 | 56.57 | 1.1464 | 7,179 | 3.55 |
| `iq3m-f16-cpu-kv` | 39.87 | 233.40 | 434.98 | 106.17 | 1.4053 | 6,017 | 2.25 |

この行列では、CPU MoE 29層・MTP OFF・マイクロバッチ256が3種類の入力長と総合指数で首位。長い生成ではCPU MoE 30層・512 MiBキャッシュ・CPUミス担当率95%が首位。両者を補足行列でも比較する。採用は64K境界、Q4_K_M・F16基準での品質、独立した反復を経て決める。

```powershell
python -B tools/compare_placement64k_screen.py --triage-block period-006-placement-triage-20261127-a --longscreen-block period-006-placement-longscreen-20261127-a
```

### Q4_K_M・F16 KVのピン留めによる品質対照の再探索

2026-11-27 15:20:23 JSTにピン留めの初期比較2構成が完走した。Q4_K_Mとb12751を固定し、1スロット65,536、本体F16 K/VはCUDA0に1,280 MiB、MTP OFF、expertキャッシュ0、論理バッチ512・マイクロバッチ128。両構成の負荷別リクエストハッシュと実入力・出力数は一致し、生成トークン列は2負荷とも異なった。各条件1回。

| CPU MoE | GPUモデル重み | ピン留めしたホスト重み | 4,096／256 | 128／2,048 | 最大専用VRAM | 最小空きRAM |
|---|---:|---:|---:|---:|---:|---:|
| 32層 | 5,365.06 MiB | 15,020.81 MiB | 32.507秒 | 56.004秒 | 7,353 MiB | 4.22 GiB |
| 31層 | 5,863.06 MiB | 14,522.81 MiB | 31.383秒 | 54.586秒 | 7,851 MiB | 4.72 GiB |

32層の以前のmmap試行と比べ、実行引数の差は `--load-mode mmap` → `none` のみ。4,096入力のリクエストは一致した。サーバー起動前の空きRAMは19.91→19.84 GiB。モデル重み15,020.81 MiBは `CPU_Mapped` から `CUDA_Host` に変わり、GPUモデル重みと専用VRAMのピークは同じだった。mmap試行は最小空きRAM 1.05 GiBで保護停止、ピン留め試行は4.22 GiBで完走。ピン留めの起動は32層で23.01秒、31層で23.09秒で、上表のリクエスト時間とは別計測。[mmap保護停止](../../runs/period-006-placement-triage-20261127-a-q4-f16-cpu32-r1/configs/cleanup.json) / [ピン留め32層の起動ログ](../../runs/period-006-placement-triage-20261127-q4-pinned-q4-f16-cpu32-pinned-r1/logs/llama-server.log) / [ピン留め31層の起動ログ](../../runs/period-006-placement-triage-20261127-q4-pinned-q4-f16-cpu31-pinned-r1/logs/llama-server.log)

ピン留めの32層は53件、31層は51件のメモリサンプル。両構成とも負荷中の有効ページ入力サンプルは4,096入力で2件、2,048出力で3件だった。32層の最大値は順に723、0ページ/秒、31層は119,548、235ページ/秒。31層は専用VRAMの上限7,932 MiBまで81 MiB。両構成を32,768／61,440入力の長文試験に進め、予定した32層→31層の順に品質対照の条件を確認する。[初期比較全件](../../runs/period-006-placement-triage-20261127-q4-pinned/summary.json) / [32層の速度と生データ](../../runs/period-006-placement-triage-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-speed/summary.json) / [31層の速度と生データ](../../runs/period-006-placement-triage-20261127-q4-pinned-q4-f16-cpu31-pinned-r1-speed/summary.json)

### Q4_K_M・F16 KV、CPU MoE 32層の長文試験

ピン留めした32層構成は初期試験と同じモデル・実行ファイル・起動引数で長文2負荷を完走した。1スロット65,536セルのF16 K/V 1,280 MiBをCUDA0に確保。IQ3_M・CPU MoE 29層・マイクロバッチ128の速度対照とも長文2負荷のリクエストハッシュおよび実入出力数が一致し、応答トークン列は異なった。各条件1回。

| 入力／出力 | Q4_K_M総時間 | Q4_K_M TTFT | Q4_K_M prefill | Q4_K_M生成 | IQ3_M対照の総時間 |
|---|---:|---:|---:|---:|---:|
| 32,768／256 | 221.284秒 | 213.713秒 | 153.34 tok/s | 33.69 tok/s | 189.487秒 |
| 61,440／256 | 416.388秒 | 408.199秒 | 150.53 tok/s | 31.15 tok/s | 357.881秒 |

Q4_K_Mの306メモリサンプルで最小空きRAM 4.37 GiB、最大専用VRAM 7,353 MiB。負荷中のページ入力は32Kで有効13件・最大2,270ページ/秒、60Kで24件・最大177ページ/秒。1,024ページ/秒以上の3回連続は観測されなかった。起動は22.05秒で、上表のリクエスト時間とは別計測。この段階では長文のメモリ基準を満たした。HumanEval・BFCLの品質対照は別runで計測する。[長文の速度と生データ](../../runs/period-006-placement-longscreen-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-speed/summary.json) / [メモリ時系列](../../runs/period-006-placement-longscreen-20261127-q4-pinned-q4-f16-cpu32-pinned-r1/logs/memory.jsonl)

### Q4_K_M・F16 KV、CPU MoE 31層の長文と対照選定

2026-11-27 15:43:14 JSTにピン留めの長文試験2構成が完走した。31層の起動条件は32層から `--n-cpu-moe` のみ変更し、本体F16 K/Vは同じくCUDA0の65,536セル・1,280 MiB。両構成とIQ3_M速度対照で、4負荷それぞれのリクエストハッシュと実入出力数を照合した。生成トークン列は4負荷とも異なった。各条件1回。

| 入力／出力 | 32層の総時間 | 31層の総時間 | 31層のTTFT | 31層のprefill | 31層の生成 |
|---|---:|---:|---:|---:|---:|
| 32,768／256 | 221.284秒 | 214.745秒 | 207.364秒 | 158.05 tok/s | 34.56 tok/s |
| 61,440／256 | 416.388秒 | 404.160秒 | 396.105秒 | 155.12 tok/s | 31.67 tok/s |

31層は60Kで12.23秒速かった。長文試験297メモリサンプルの最小空きRAMは32層→31層で4.37→4.86 GiB、最大専用VRAMは7,353→7,851 MiB。上限7,932 MiBまでの余裕は579→81 MiB。31層の長文試験中のページ入力は32Kで有効12件、60Kで24件、いずれも最大0ページ/秒だった。31層の初期試験で観測した短文の大きな単発値は上に記録した。

`iq3m-q8-cpu29-off` の各負荷を分母にした4負荷の探索指数は32層が1.1108、31層が1.0778。31層の128入力／2,048出力は54.586秒で、速度対照の55.666秒より短かった。両構成とも長文のメモリ基準を満たし、事前に定めた試行順に従って32層をQ4_K_M・F16 KVの品質対照として選んだ。選定の記録IDは `period-006-placement-quality-20261127-q4-pinned`。HumanEval 20問とBFCL 80問をThinking OFF、ONで実行する。[長文の全件結果](../../runs/period-006-placement-longscreen-20261127-q4-pinned/summary.json) / [31層の速度と生データ](../../runs/period-006-placement-longscreen-20261127-q4-pinned-q4-f16-cpu31-pinned-r1-speed/summary.json) / [31層のメモリ時系列](../../runs/period-006-placement-longscreen-20261127-q4-pinned-q4-f16-cpu31-pinned-r1/logs/memory.jsonl)

### Q4_K_Mの品質対照、BFCL Thinking OFF

Q4_K_M・F16 KV、CPU MoE 32層、ピン留め、MTP OFF。長文試験と実行ファイル・モデルハッシュ・起動引数が一致した。IQ3_M速度対照の公開 `/props` 記録とも、チャットテンプレートのSHA-256 `e84f32a23fdda27689f868aa4a1a5621f41133e51a48d7f3efcbea2839574259` と開始・終了トークンが一致した。[Q4_K_Mのサーバー情報](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-off/configs/server-props.json) / [IQ3_Mのサーバー情報](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu29-off-r1/configs/server-props.json)

BFCL固定80問のThinking OFFは **74／80**。正答はsimple_python 19／20、multiple 18／20、parallel 18／20、irrelevance 19／20。応答の終了理由は `tool_calls` 59件、`stop` 21件。思考欄の観測、出力上限到達、空回答、出力パーサーエラーはすべて0件。出力トークン数は最小9・中央値64.5・最大767。リクエスト時間は中央値5.50秒、合計529.76秒で、予熱と起動は集計外。固定80件のリクエストとツール定義を照合し、保存応答を版を固定したAST採点器で再採点して、問題別の正誤・解釈したツール呼び出し・カテゴリ集計が一致した。ツール関数自体は実行していない。この条件の事前規定の許容差は4問で、候補の下限は70／80。全候補の採否は残りのThinking ONとHumanEval 2条件も測定して判定する。[結果](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-off/summary.json) / [問題別採点](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-off/summaries/bfcl-cases.json)

### BFCL Thinking ONで出力上限に到達した設問

2026-11-27、同じQ4_K_M対照のBFCL Thinking ONの7問目 `simple_python_57` は1,884.63秒（31分24.63秒）でHTTP 200の応答を返した。入力426、出力64,000、合計64,426トークン。終了理由は `length`。同じ質問・ツール定義・サンプリング条件を用いたThinking OFFは、入力428、出力45、4.84秒で `tool_calls` として終了し正答だった。両条件の出力上限は事前設定どおり64,000、入力キャッシュは0。サーバーのログでもONの64,000出力とコンテキストによる切り詰めなしを照合した。[Thinking OFFの応答](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-off/raw/simple_python_57.json)

ONの応答には思考欄と1,352件のツール呼び出しがあった。引数をJSONオブジェクトとして解釈できた先頭1,351件はすべて同じ関数・引数で、最後の1件は引数をJSONとして解釈できなかった。版を固定したBFCL採点器で再採点し、不正解と引数のデコードエラーが保存結果と一致した。試行は次の設問に進んだ。ONの生データのSHA-256は `dc6db8397ec6fab98483894d2efc102e39372265ef5814476e5f7f1bdafa940f`。[Thinking ONの応答](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-on/raw/simple_python_57.json)

### Q4_K_Mの品質対照、BFCL Thinking ON

2026-11-27 16:55:22 JSTに固定80問が完了し、**72／80問正答**だった。simple_python、multiple、parallel、irrelevanceはいずれも18／20。80件すべてで思考欄を確認した。終了理由は `tool_calls` 61件、`stop` 18件、`length` 1件。空回答とサーバーの出力パーサーエラーは0件。出力トークン数は最小123・中央値667・最大64,000。リクエスト時間は中央値22.46秒、合計3,723.25秒。出力上限に達した1件が合計時間の50.62%を占め、ほか79件の合計は1,838.62秒。[結果](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-on/summary.json) / [問題別採点](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-on/summaries/bfcl-cases.json)

Thinking OFFとONの80件で、リクエストの差は `enable_thinking` のみ。すべての保存応答を再採点し、正誤とツール呼び出しの解釈が一致した。両条件で正答70問、両条件で誤答4問、OFF正答からON誤答4問、OFF誤答からON正答2問。切り替えで変化した設問は `simple_python_57`、`multiple_22`、`multiple_26`、`parallel_70`、`parallel_173`、`irrelevance_188`。ON条件の事前規定の許容差は4問で、候補の下限は68／80。続けてHumanEvalのThinking OFF、ONを測定する。[Thinking OFFの問題別採点](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-off/summaries/bfcl-cases.json)

### Q4_K_Mの品質対照、HumanEval Thinking OFF

2026-11-27 16:58:05 JSTにHumanEvalの固定20問が完了し、標準Windows採点器で **18／20問正答**。`HumanEval/62` と `HumanEval/163` はテスト不合格だった。20件すべてが `stop` で終了し、思考欄の観測、出力上限到達、最終コードの欠落、サーバーの出力パーサーエラーはいずれも0件。出力トークン数は最小53・中央値181.5・最大1,394。リクエスト時間は中央値5.88秒、合計151.91秒。事前に定めた1問の許容差により、この条件の候補下限は17／20。[結果](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-humaneval-off/summary.json) / [問題別採点](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-humaneval-off/summaries/cases.json)

長文試験と同じモデル・実行ファイル・起動引数を照合した。保存応答から最終コードを再抽出し、20件の採点対象と一致することを確認した。基準解20件はすべて標準採点を通過し、採点器と実行ワーカーのハッシュも固定版と一致した。同じコードの旧採点器での比較値は17／20。差が出た `HumanEval/151` は標準採点で合格し、旧採点では `guard_rejected` だった。[採点器の記録](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-humaneval-off/configs/grader-policy.json) / [基準解の結果](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-humaneval-off/configs/canonical-controls.json)

### Q4_K_M品質対照の完了と候補の合格ライン

2026-11-27 17:19:41 JSTにHumanEval Thinking ONが完了し、標準Windows採点器で **19／20問正答**。`HumanEval/163` は両モードでテスト不合格、`HumanEval/62` はONで合格した。他の18問は両モードで合格。20件のリクエスト差は `enable_thinking` のみで、全20件の思考欄を確認し、最終コードの再抽出結果と採点対象が一致した。基準解は20／20、すべて `stop` で終了、出力上限到達、最終コードの欠落、出力パーサーエラーは0件。出力は最小218・中央値2,092.5・最大6,647トークン。リクエスト時間は中央値56.86秒、合計1,285.03秒。旧採点器での比較値は18／20で、`HumanEval/22` で判定が異なった。[結果](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-humaneval-on/summary.json) / [問題別採点](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-humaneval-on/summaries/cases.json) / [基準解の結果](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-humaneval-on/configs/canonical-controls.json)

同じ起動の全200問を収録した。2,574メモリサンプルから最小空き物理RAM 3.52 GiB、最大専用VRAM 7,375 MiBを再集計し、保存集計と一致した。保護停止は0件で、試験終了後のサーバー停止も記録した。32層Q4_K_M・F16 KVの選定、実際の起動条件、4条件の採点を再照合した。[品質対照ブロック](../../runs/period-006-placement-quality-20261127-q4-pinned/summary.json) / [対照の選定根拠](../../runs/period-006-placement-quality-20261127-q4-pinned/configs/quality-reference-selection.json) / [メモリ時系列](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1/logs/memory.jsonl) / [終了記録](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1/configs/cleanup.json)

| ベンチマーク | Thinking | Q4_K_M対照 | 候補の合格ライン |
|---|---|---:|---:|
| BFCL | OFF | 74／80 | 70／80 |
| BFCL | ON | 72／80 | 68／80 |
| HumanEval | OFF | 18／20 | 17／20 |
| HumanEval | ON | 19／20 | 18／20 |

候補は同じ入力・採点器で4条件すべてを満たす必要がある。65,536トークンの境界とメモリの判定も適用する。[採用基準](PLAN.md)

### マイクロバッチ補足行列、初期2負荷

2026-11-27 17:36:43 JSTに9構成の初期比較が完了。すべて完走し、サンプル上の空きRAM 2 GiBと専用VRAM 7,932 MiBを基準内に保った。IQ3_M、論理バッチ512、1スロット65,536、b12751。以下は各条件・各負荷1回。時間は秒、処理速度は tok/s、VRAMは MiB、空きRAMは GiB。全構成で負荷別のリクエストハッシュと実入出力数を照合した。[全件結果](../../runs/period-006-placement-triage-20261127-microbatch/summary.json) / [条件を記録したマニフェスト](../../runs/period-006-placement-triage-20261127-microbatch/manifest.json)

| 構成 | 4,096／256 | 入力処理 | 128／2,048 | 生成速度 | 最大VRAM | 最小空きRAM |
|---|---:|---:|---:|---:|---:|---:|
| `iq3m-q8-cpu29-off` | 29.016 | 185.84 | 57.552 | 36.05 | 6,791 | 3.98 |
| `iq3m-q8-cpu29-ub512` | 15.399 | 496.14 | 55.963 | 37.07 | 6,849 | 4.00 |
| `iq3m-q8-cpu28-ub256` | 20.263 | 305.51 | 54.685 | 37.91 | 7,195 | 4.08 |
| `iq3m-q8-cpu29-none-ub256` | 18.136 | 365.58 | 55.656 | 37.23 | 6,801 | 8.94 |
| `iq3m-q8-cpu30-off-ub256` | 20.569 | 298.96 | 57.445 | 36.09 | 6,471 | 4.13 |
| `iq3m-q8-cpu30-cache512-share95-ub256` | 23.146 | 241.93 | 49.059 | 42.38 | 7,005 | 4.11 |
| `iq3m-q8-cpu30-cache512-share95-ub512` | 14.772 | 474.22 | 48.379 | 42.97 | 7,057 | 4.05 |
| `iq3m-q8-cpu29-on-ub256` | 20.344 | 279.58 | 60.759 | 34.10 | 7,849 | 3.07 |
| `iq3m-q4v-cpu29-on-ub256` | 21.122 | 288.47 | 60.842 | 34.05 | 7,689 | 2.98 |

共通対照の起動構成と2負荷の生成トークン列は当初の行列と一致。総時間は4,096入力で29.188→29.016秒、2,048出力で55.666→57.552秒だった。補足行列内で29層のマイクロバッチ128→512だけを変えると、4,096入力のTTFTは22.047→8.277秒。起動時の作業領域はCUDA0で374→440 MiB、`CUDA_Host` で20.01→80.02 MiB、Q8_0 KVは680 MiBで一致。生成トークン列は4,096入力で分岐し、2,048出力で一致した。[共通対照の再計測](../../runs/period-006-placement-triage-20261127-microbatch-iq3m-q8-cpu29-off-r1-speed/summary.json) / [512の起動ログ](../../runs/period-006-placement-triage-20261127-microbatch-iq3m-q8-cpu29-ub512-r1/logs/llama-server.log)

同じCPU MoE 30層・マイクロバッチ256で、512 MiBキャッシュ・CPUミス担当率95%にすると長い生成が57.445→49.059秒、4,096入力の総時間は20.569→23.146秒。キャッシュを使う構成でマイクロバッチを512にすると、それぞれ48.379秒、14.772秒で、今回の9構成の両負荷で首位。256→512の `ubatch <= 8` の実測CPUミス担当率は94.90→94.90%、ヒット率は34.56→35.69%、GPUへのアップロードは26,796.26→26,344.83 MiB。大きいバッチでのGPU内コピーは6,611.34→3,911.79 MiBだった。いずれも予熱を含む起動全体の累計。[256のキャッシュ統計](../../runs/period-006-placement-triage-20261127-microbatch-iq3m-q8-cpu30-cache512-share95-ub256-r1/logs/llama-server.log) / [512の速度と生データ](../../runs/period-006-placement-triage-20261127-microbatch-iq3m-q8-cpu30-cache512-share95-ub512-r1-speed/summary.json) / [512のキャッシュ統計](../../runs/period-006-placement-triage-20261127-microbatch-iq3m-q8-cpu30-cache512-share95-ub512-r1/logs/llama-server.log)

CPU MoE 29層・マイクロバッチ256のMTP ONで本体の値KVをQ8_0→Q4_0にすると、本体KVは680→520 MiB、最大専用VRAMも160 MiB減った。草案KVはF16の128 MiBで一致。草案の採用数／候補数は4,096入力で174／243→155／300、2,048出力で1,238／2,424→1,245／2,404。Q4_0値側の2,048出力で有効4件・最大11,030ページ/秒を観測し、1,024ページ/秒以上の3回連続は観測されなかった。9構成すべてを32,768／61,440入力の長文試験へ進めた。[Q8_0値のMTP実測](../../runs/period-006-placement-triage-20261127-microbatch-iq3m-q8-cpu29-on-ub256-r1-speed/summary.json) / [Q4_0値のMTP実測](../../runs/period-006-placement-triage-20261127-microbatch-iq3m-q4v-cpu29-on-ub256-r1-speed/summary.json)

### マイクロバッチ512と再測定対照の長文比較

IQ3_MのCPU MoE 29層、mmap、Q8_0のGPU KV、MTP OFF、expertキャッシュ0、論理バッチ512で、補足行列内のマイクロバッチ128と512を比較した。全4負荷のリクエストハッシュと実入出力数、同一マイクロバッチでの初期・長文試験の起動条件の一致を確認した。各負荷・条件1回。

| 入力／出力 | 128の総時間 | 512の総時間 | 128→512のTTFT | 128→512のprefill | 128→512の生成速度 |
|---|---:|---:|---:|---:|---:|
| 32,768／256 | 188.130秒 | 67.302秒 | 180.482→59.712秒 | 181.57→549.01 tok/s | 33.35→33.60 tok/s |
| 61,440／256 | 353.192秒 | 121.988秒 | 344.910→113.742秒 | 178.15→540.34 tok/s | 30.80→30.94 tok/s |

60Kの総時間は231.20秒（65.46%）短縮した。4負荷の時間比の幾何平均は、補足行列の128を分母にして512が0.5025。当初の行列の256は、その行列で再利用した128対照を分母にして0.7079。両行列の128対照では4負荷の生成トークン列もすべて一致し、32K／60Kの総時間は189.487→188.130秒、357.881→353.192秒。補足対照の32K測定中に同じPCで補足初期試験の保存処理を行い、コミットは17:38:29 JST。512の生成トークン列は4,096、32,768、61,440入力で128対照と異なり、2,048出力で一致した。[補足対照の速度と生データ](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q8-cpu29-off-r1-speed/summary.json) / [512の速度と生データ](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q8-cpu29-ub512-r1-speed/summary.json)

長文試験の最大専用VRAMは6,791→6,849 MiB、最小空きRAMは3.94→3.85 GiB。両構成でCUDA0に65,536セルのQ8_0 K/V 680 MiB。512側は92メモリサンプルで、負荷中のページ入力は32Kで有効4件・最大63ページ/秒、60Kで有効7件・最大0ページ/秒。この結果をほかの補足構成と合わせ、境界試験に進める順序を決める。[512の起動ログ](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q8-cpu29-ub512-r1/logs/llama-server.log) / [メモリ時系列](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q8-cpu29-ub512-r1/logs/memory.jsonl)

### マイクロバッチ256でのexpert層数とホストRAMの比較

IQ3_M、GPU Q8_0 KV、MTP OFF、キャッシュ0、論理バッチ512、マイクロバッチ256。補足行列の2構成は、当初の29層・mmapに対してそれぞれ `--n-cpu-moe` または `--load-mode` の1項目だけ変更した。初期・長文試験の起動条件、全4負荷のリクエストハッシュと実入出力数を照合した。各負荷・条件1回。時間は秒、VRAMはMiB、空きRAMはGiB。遅延指数は各構成を同じ行列での128対照で正規化した4負荷の幾何平均。[29層mmapの長文実測](../../runs/period-006-placement-longscreen-20261127-a-iq3m-q8-cpu29-ub256-r1-speed/summary.json)

| CPU MoE／読み込み | 4,096／256 | 32,768／256 | 61,440／256 | 128／2,048 | 遅延指数 | 長文の最大VRAM | 長文の最小空きRAM |
|---|---:|---:|---:|---:|---:|---:|---:|
| 29層／mmap | 20.241 | 116.791 | 209.164 | 55.960 | 0.7079 | 6,801 | 3.77 |
| 28層／mmap | 20.263 | 113.573 | 204.528 | 54.685 | 0.6940 | 7,195 | 4.00 |
| 29層／ピン留め | 18.136 | 100.455 | 187.027 | 55.656 | 0.6430 | 6,801 | 9.30 |

28層にするとモデル重み396.00 MiBが `CPU_Mapped` からCUDA0へ移り、最大専用VRAMが394 MiB増えた。60Kは4.64秒短縮し、生成速度は30.36→30.41 tok/s。生成トークン列は4,096入力で29層と一致し、ほか3負荷で分岐した。32K測定中に直前の測定の保存処理を行い、コミットは17:50:58 JST。150メモリサンプルで負荷中のページ入力は32K有効7件・最大3ページ/秒、60K有効11件・最大0ページ/秒。[28層の速度と生データ](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q8-cpu28-ub256-r1-speed/summary.json) / [28層の起動ログ](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q8-cpu28-ub256-r1/logs/llama-server.log)

29層のピン留めではホスト重み10,636.40 MiBが `CPU_Mapped` から `CUDA_Host` に移り、GPUのモデル重みと最大専用VRAMは一致した。60Kは22.14秒短縮し、prefillは306.11→343.62 tok/s、生成は30.36→31.19 tok/s。生成トークン列は4負荷すべてでmmapと一致。長文試験の起動は4.74→14.81秒で、リクエスト時間とは別計測。ピン留めの142メモリサンプルで負荷中のページ入力は32K有効5件・最大0ページ/秒、60K有効11件・最大319ページ/秒。[ピン留めの速度と生データ](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q8-cpu29-none-ub256-r1-speed/summary.json) / [ピン留めの起動ログ](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q8-cpu29-none-ub256-r1/logs/llama-server.log) / [メモリ時系列](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q8-cpu29-none-ub256-r1/logs/memory.jsonl)

### CPU MoE 30層、expertキャッシュとマイクロバッチの組み合わせ

IQ3_M、mmap、GPU Q8_0 KV、MTP OFF、論理バッチ512。CPU MoE 30層・マイクロバッチ256のまま、expertキャッシュをOFFから512 MiB・CPUミス担当率95%に変更し、その構成でマイクロバッチ512も測定した。初期・長文を結合し、同一構成の起動条件と4負荷のリクエストハッシュ、実入出力数を照合した。以下は各条件・負荷1回。時間は秒、専用VRAMはMiB、空きRAMはGiB。指数は補足行列内の `iq3m-q8-cpu29-off` に対する4負荷の時間比の幾何平均。

| 設定 | 4,096／256 | 32,768／256 | 61,440／256 | 128／2,048 | 遅延指数 | 長文の最大VRAM | 長文の最小空きRAM |
|---|---:|---:|---:|---:|---:|---:|---:|
| 30層・キャッシュOFF・256 | 20.569 | 115.861 | 213.822 | 57.445 | 0.7167 | 6,471 | 4.33 |
| 30層・キャッシュ95%・256 | 23.146 | 131.621 | 230.901 | 49.059 | 0.7468 | 7,005 | 4.31 |
| 30層・キャッシュ95%・512 | 14.772 | 69.840 | 126.965 | 48.379 | 0.4889 | 7,057 | 4.22 |
| 29層・キャッシュOFF・512 | 15.399 | 67.302 | 121.988 | 55.963 | 0.5025 | 6,849 | 3.85 |

30層・256のキャッシュOFF→95%では、2,048出力の総時間は8.39秒短縮した。60Kは総時間が17.08秒延び、TTFTは205.35→223.25秒、prefillは299.25→275.27 tok/s、生成は30.12→33.34 tok/s。キャッシュ95%のまま256→512にすると、60Kのprefillは275.27→515.49 tok/s、生成は33.34→32.97 tok/s。30層の3構成の生成トークン列は4負荷すべてで互いに異なった。256・キャッシュOFFの32K測定中に直前の結果の保存処理を行い、コミットは18:02:35 JST。[30層キャッシュOFFの生データ](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q8-cpu30-off-ub256-r1-speed/summary.json) / [256・キャッシュ95%の生データ](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q8-cpu30-cache512-share95-ub256-r1-speed/summary.json) / [512・キャッシュ95%の生データ](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q8-cpu30-cache512-share95-ub512-r1-speed/summary.json)

キャッシュの実割当は両マイクロバッチでCUDA0に511.24 MiB、ホスト側対象expertは10,758 MiB。終了コード0の統計で、`ubatch <= 8` のCPU処理ミスは256で88,162／93,193（94.60%）、512で90,614／95,766（94.62%）。ヒット率は33.36→31.52%、GPUアップロードは7,082.11→7,246.59 MiB、大きいバッチのGPU内コピーは138,299.39→73,336.31 MiB。512では95回のメモリ観測で基準を満たし、ページ入力は32K有効4件・60K有効7件で最大0ページ/秒。256のページ入力の最大は32Kで7ページ/秒、60Kで922ページ/秒だった。[256の終了時統計](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q8-cpu30-cache512-share95-ub256-r1/logs/llama-server.log) / [512の終了時統計](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q8-cpu30-cache512-share95-ub512-r1/logs/llama-server.log) / [512のメモリ時系列](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q8-cpu30-cache512-share95-ub512-r1/logs/memory.jsonl)

マイクロバッチ512の2構成では、30層キャッシュ構成が4,096入力と2,048出力、29層キャッシュOFFが32Kと60Kで速かった。30層キャッシュ構成の指数は29層キャッシュOFFより2.72%小さい。両構成の差にはexpertの配置層数も含まれる。品質・境界を満たす候補で反復し、既定の同等判定とメモリ余裕を適用する。[29層キャッシュOFFの生データ](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q8-cpu29-ub512-r1-speed/summary.json) / [採用基準](PLAN.md)

### マイクロバッチ256でのMTPと値KVの長文比較

IQ3_M、CPU MoE 29層、mmap、マイクロバッチ256、expertキャッシュ0、GPU上のQ8_0キー。各負荷・条件1回。4負荷のリクエストハッシュと実入出力数を照合し、3条件の生成トークン列は4負荷すべてで互いに異なった。OFFは当初の行列、ONは補足行列で実施し、行列ごとに同一の128対照を計測した。時間は秒。

| MTP／値KV | 4,096／256 | 32,768／256 | 61,440／256 | 128／2,048 | 61,440入力の生成速度 | 長文の最大VRAM | 長文の最小空きRAM |
|---|---:|---:|---:|---:|---:|---:|---:|
| OFF／Q8_0 | 20.241 | 116.791 | 209.164 | 55.960 | 30.36 tok/s | 6,801 MiB | 3.77 GiB |
| ON／Q8_0 | 20.344 | 116.420 | 210.294 | 60.759 | 30.85 tok/s | 7,851 MiB | 3.22 GiB |
| ON／Q4_0 | 21.122 | 114.017 | 209.630 | 60.842 | 34.36 tok/s | 7,691 MiB | 3.14 GiB |

Q8_0のMTP OFF→ONでは、60Kの生成は30.36→30.85 tok/s、TTFTは200.76→202.02秒、総時間は1.13秒延びた。2,048出力では総時間が4.80秒延びた。MTP ONのQ8_0値→Q4_0値では、草案の採用数／候補数が32Kで158／286→172／247、60Kで156／296→164／268。60KのTTFTは202.02→202.21秒、総時間は0.66秒短縮した。[Q8_0値のMTP応答](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q8-cpu29-on-ub256-r1-speed/summary.json) / [Q4_0値のMTP応答](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q4v-cpu29-on-ub256-r1-speed/summary.json)

両ON構成で草案のF16 KVは128 MiB。本体KVはQ8_0値で680 MiB、Q4_0値で520 MiBとなり、最大専用VRAMも同じ160 MiBだけ減った。Q4_0値の153メモリサンプルでは、負荷中のページ入力は32K有効7件・最大38ページ/秒、60K有効11件・最大328ページ/秒。Q8_0値は155サンプルで32K有効7件・60K有効12件、いずれも最大0ページ/秒。Q8_0値の32K試験中に直前の測定の保存処理を行い、コミットは18:19:54 JST。[Q8_0値の起動ログ](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q8-cpu29-on-ub256-r1/logs/llama-server.log) / [Q4_0値の起動ログ](../../runs/period-006-placement-longscreen-20261127-microbatch-iq3m-q4v-cpu29-on-ub256-r1/logs/llama-server.log)

### 2つの配置行列から選んだ境界試験の優先候補

2026-11-27 18:30:09 JSTに補足行列の9構成すべてが長文試験を完走した。両行列の共通対照で起動条件と4負荷のリクエストハッシュを照合し、各構成を同じ行列の128対照で正規化した。当初16構成と補足9構成から、共通対照を一つにまとめた24構成がサンプル上のメモリ基準を満たした。最初の境界試験は4負荷の総合最速、負荷別の最速、共通対照を重複なく選んだ。[当初の長文全件](../../runs/period-006-placement-longscreen-20261127-a/summary.json) / [補足の長文全件](../../runs/period-006-placement-longscreen-20261127-microbatch/summary.json) / [選定ルール](PLAN.md)

1. `iq3m-q8-cpu30-cache512-share95-ub512`。4負荷の遅延指数0.4889で総合首位。4,096入力／256出力と128入力／2,048出力で最短。
2. `iq3m-q8-cpu29-ub512`。遅延指数0.5025。32,768入力／256出力と61,440入力／256出力で最短。
3. `iq3m-q8-cpu29-off`。両行列の共通対照。

### マイクロバッチ512の2構成が64K境界を通過

第1境界ブロック `20261127-firstverified` の上位2構成が通過した。どちらもIQ3_M、Q8_0 KV、MTP OFFで、補足の長文試験と同じ実行ファイル・モデル・起動引数を確認した。実スロットは1つ、CUDA0のKVは65,536セル・680 MiB。固定長では64,512入力／768出力（合計65,280）を計測し、どちらも最初のJSONで先頭・中央・末尾の3値が完全一致した。固定長のリクエストは同一、出力トークン列は異なった。

Thinking ONは同じ起動で実行した。両構成で同一のチャットリクエストと64,452個のプロンプトトークンIDを照合した。設定は思考予算256、思考と最終回答を合わせた出力上限768。実出力は両方303トークン、合計64,755、入力キャッシュ0。HTTP 200・`stop` で終了し、思考欄を観測した。最終JSONは両構成で完全一致し、思考欄のテキストは異なった。各条件1回。[固定長・30層キャッシュあり](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-speed/raw/near_limit.json) / [Thinking ON・30層キャッシュあり](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-speed/raw/near_limit_thinking.json) / [固定長・29層キャッシュOFF](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-speed/raw/near_limit.json) / [Thinking ON・29層キャッシュOFF](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-speed/raw/near_limit_thinking.json)

| CPU MoE／キャッシュ | 固定長の総時間 | 固定長のTTFT | Thinking ONの総時間 | 最大専用VRAM | 最小空きRAM | 有効ページ入力サンプル（固定長／Thinking ON） |
|---|---:|---:|---:|---:|---:|---:|
| 30層／512 MiB・CPUミス95% | 152.068秒 | 128.385秒 | 134.753秒 | 7,057 MiB | 3.95 GiB | 9／7 |
| 29層／OFF | 146.650秒 | 121.390秒 | 129.826秒 | 6,849 MiB | 3.99 GiB | 8／8 |

測定全体は136／131メモリサンプル。負荷中の有効なページ入力は全サンプルで0ページ/秒。キャッシュありは終了コード0で、`ubatch <= 8` のCPU処理ミスは181,255／191,182（94.81%）、GPUアップロードは13,974.98 MiBだった。共通対照の境界試験を実行し、その後に通過構成を品質比較へ進める。[30層キャッシュありのメモリ時系列](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1/logs/memory.jsonl) / [29層キャッシュOFFのメモリ時系列](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu29-ub512-r1/logs/memory.jsonl)

### 第1境界ブロックの完了と品質比較への入場

2026-11-27 18:57:35 JSTに第1境界ブロックが完了し、共通対照を含む3構成すべてが通過した。`iq3m-q8-cpu29-off` はCPU MoE 29層、mmap、MTP OFF、expertキャッシュ0、マイクロバッチ128。補足長文試験との起動条件の一致と、他の2構成との固定長・Thinking ONリクエストの一致を照合した。1スロット65,536、本体Q8_0 K/VはCUDA0に680 MiB。[第1境界ブロック全件](../../runs/period-006-placement-capacity-20261127-firstverified/summary.json)

共通対照は固定長64,512入力／768出力で3値完全一致、393.345秒、TTFT 368.166秒。Thinking ONは実入力64,452、思考と最終回答を含む実出力303、合計64,755で3値完全一致。入力キャッシュ0、HTTP 200・`stop`、思考欄を観測し、377.923秒で終わった。356メモリサンプルで最大専用VRAM 6,791 MiB、最小空きRAM 3.82 GiB。ページ入力は固定長・Thinking ONで各22件、最大0／19ページ/秒。固定長試行中に上位2構成のアーカイブを行い、コミットは18:45:14 JST。[固定長の生データ](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu29-off-r1-speed/raw/near_limit.json) / [Thinking ONの生データ](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu29-off-r1-speed/raw/near_limit_thinking.json) / [共通対照のメモリ時系列](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu29-off-r1/logs/memory.jsonl)

3構成の境界・メモリ条件を生データから再判定し、全構成を `period-006-placement-quality-20261127-firstverified` に入場させた。最初に30層・512 MiBキャッシュ・CPUミス担当率95%・マイクロバッチ512を測る。候補ごとにQ4_K_M品質対照と同じBFCL 80問、HumanEval 20問をThinking OFF、ONで測定し、4条件の許容差を判定する。[Q4_K_M品質対照の全件結果](../../runs/period-006-placement-quality-20261127-q4-pinned/summary.json) / [採用基準](PLAN.md)

### 30層キャッシュ構成の品質、BFCL Thinking OFF

境界試験と同じIQ3_M、Q8_0 KV、mmap、CPU MoE 30層、マイクロバッチ512、512 MiBキャッシュ・CPUミス担当率95%、MTP OFF。2026-11-27 19:04:36 JSTにBFCL固定80問を完了し、**71／80問正答**。Q4_K_M対照74／80に対し、既定の許容差4問から得た合格ライン70／80を満たした。80件のリクエストはモデル別名を除き対照と一致し、応答を同じ固定版AST採点器で再採点して保存値と照合した。両者正答70問、両者誤答5問、対照のみ正答4問、候補のみ正答1問。この判定はBFCL Thinking OFFの1条件分。[候補の集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-bfcl-off/summary.json) / [候補の問題別採点](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-bfcl-off/summaries/bfcl-cases.json) / [Q4_K_M対照](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-off/summary.json)

正答の内訳はsimple_python 18／20、multiple 18／20、parallel 18／20、irrelevance 17／20。終了理由は `tool_calls` 61件、`stop` 19件。思考欄の観測、上限到達、空回答、サーバーの出力パーサーエラーは0件。出力は最小9・中央値71・最大1,060トークン、リクエスト時間は中央値3.58秒、合計374.85秒。ツール関数自体は実行していない。

### 30層キャッシュ構成、Thinking ONで上限に到達した設問

2026-11-27、同じIQ3_M構成のBFCL Thinking ONの34問目 `multiple_108` は1,805.12秒（30分05.12秒）でHTTP 200の応答を返した。実入力559、実出力64,000、合計64,559トークン、終了理由 `length`、思考欄あり、入力キャッシュ0。ツール呼び出し1,172件はすべて有効なJSON引数を持ち、同じ関数と引数だった。再採点でも呼び出し件数の不一致 `multiple_function_checker:wrong_count` で不合格になった。実行中のBFCL Thinking ON runの `raw/multiple_108.json` のSHA-256は `e68542002a006f6b7a2cc060f3c0c1b179c1f6d8139ce090e0b622ca00a47371`。この設問を保存した後、次の設問に進んだ。

`multiple_108` は同じIQ3_M構成のThinking OFFで54出力・3.42秒、Q4_K_M対照のThinking ONで587出力・20.09秒で、両方が1件のツール呼び出しで正答した。3件のリクエストはモデル別名と `enable_thinking` を除いて一致し、出力上限は64,000。Q4_K_MのThinking ONが上限に達した `simple_python_57` はこのIQ3_M構成のThinking ONでは194出力・6.34秒で正答し、ツール呼び出しは1件だった。IQ3_M側の生データ `raw/simple_python_57.json` のSHA-256は `61fba09d126beb538bc44c5e0d2e66d5bb04cb8c0812d40e64689a7f7bfa8836`。ここでの比較は固定80件のうち各1問、各条件1回。両構成は量子化・KV精度・expert配置とキャッシュ設定が異なる。[IQ3_M Thinking OFFの `multiple_108`](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-bfcl-off/raw/multiple_108.json) / [Q4_K_M Thinking ONの `multiple_108`](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-on/raw/multiple_108.json) / [Q4_K_M Thinking ONの `simple_python_57`](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-on/raw/simple_python_57.json)

### 30層キャッシュ構成の品質、BFCL Thinking ON

2026-11-27 19:56:55 JSTに80問を完了し、**70／80問正答**。Q4_K_M対照は72／80、事前に設定した候補下限68／80を満たした。Q4_K_Mとの80件のリクエストはモデル別名を除いて一致。固定版AST採点器で全応答を再採点し、両者正答67問、両者誤答5問、対照のみ正答5問、候補のみ正答3問だった。同じIQ3_M構成のThinking OFFとONでは両者正答67問、両者誤答6問、OFFのみ正答4問、ONのみ正答3問。[ONの集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-bfcl-on/summary.json) / [ONの問題別採点](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-bfcl-on/summaries/bfcl-cases.json) / [Q4_K_M対照](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-on/summary.json)

正答の内訳はsimple_python 19／20、multiple 17／20、parallel 17／20、irrelevance 17／20。80件すべてで思考欄を観測した。終了理由は `tool_calls` 61件、`stop` 18件、`length` 1件。空回答とサーバーの出力パーサーエラーは0件。出力トークン数は最小118・中央値458・最大64,000、リクエスト時間は中央値13.24秒、合計3,122.45秒。上限に達した `multiple_108` は合計時間の57.81%、ほか79件の合計は1,317.32秒。先に記録した生データ2件は保存ハッシュと一致した。[IQ3_M Thinking ONの `multiple_108`](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-bfcl-on/raw/multiple_108.json) / [IQ3_M Thinking ONの `simple_python_57`](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-bfcl-on/raw/simple_python_57.json)

### 30層キャッシュ構成の品質、HumanEval Thinking OFF

2026-11-27 19:59:18 JSTに固定20問を完了し、標準Windows採点器で **18／20問正答**。Q4_K_M対照と20問すべての合否が一致し、`HumanEval/62` と `HumanEval/163` が両構成でテスト不合格だった。事前に設定した候補下限17／20を満たした。モデル別名を除いて20件のリクエストが一致し、保存応答から再抽出したコードは採点対象と一致した。基準解20／20、旧採点器で同じコードを採点した値も18／20。[候補の集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-humaneval-off/summary.json) / [候補の問題別採点](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-humaneval-off/summaries/cases.json) / [Q4_K_M対照](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-humaneval-off/summary.json)

20件すべて `stop` で終了し、思考欄、出力上限到達、最終コードの欠落、サーバーの出力パーサーエラーは0件。出力トークン数は最小53・中央値181・最大1,290。リクエスト時間は中央値5.53秒、合計132.74秒。残りのHumanEval Thinking ONを同じ起動で実行する。[採点器の記録](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-humaneval-off/configs/grader-policy.json) / [基準解の結果](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-humaneval-off/configs/canonical-controls.json)

### 30層キャッシュ構成の品質、HumanEval Thinking ONと全体判定

2026-11-27 20:18:31 JSTに固定20問を完了し、標準Windows採点器で **20／20問正答**。Q4_K_M対照は19／20で、候補下限18／20を満たした。モデル別名を除く20件のリクエストは対照と一致。回答から再抽出したコードを採点対象と照合し、固定採点器の基準解も20／20だった。候補のみ正答した `HumanEval/163` は57.73秒、出力2,332トークン。同じ保存コードを旧採点器で採点した参考値は19／20。[候補の集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-humaneval-on/summary.json) / [候補の問題別採点](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-humaneval-on/summaries/cases.json) / [Q4_K_M対照](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-humaneval-on/summary.json)

全20件で思考欄を観測し、すべて `stop` で終了。出力上限到達、最終コードの欠落、サーバーの出力パーサーエラーは0件。出力は最小443・中央値2,092.5・最大6,886トークン。リクエスト時間は中央値52.46秒、合計1,141.70秒。[採点器の記録](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-humaneval-on/configs/grader-policy.json) / [基準解の結果](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-humaneval-on/configs/canonical-controls.json)

4条件の正答数はBFCL Thinking OFF／ONが71／80、70／80、HumanEval OFF／ONが18／20、20／20。Q4_K_M・F16対照との差は順に−3、−2、0、+1問で、**4条件すべて品質基準を通過**した。64K境界試験と同じモデルハッシュ、実行ファイル、配置、MTP OFFを照合した。品質試験全体の2,183メモリサンプルで最小空きRAM3.31 GiB、最大専用VRAM 7,075 MiB。保護停止なしで正常終了した。この構成は反復測定の品質・境界条件を満たした。次の候補はCPU MoE 29層・キャッシュ0・マイクロバッチ512。[4条件の集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1/summary.json) / [メモリ時系列](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1/logs/memory.jsonl) / [正常終了の記録](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1/configs/cleanup.json) / [境界試験](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-speed/summary.json)

### 29層・キャッシュなし・マイクロバッチ512の品質、BFCL Thinking OFF

2026-11-27 20:25:32 JSTに固定80問を完了し、**72／80問正答**。Q4_K_M・F16対照74／80に対する事前の下限は70／80。実行プロファイルは64K境界試験と同じIQ3_M、GPU Q8_0 K/V、mmap、CPU MoE 29層、キャッシュ0、マイクロバッチ512、MTP OFF。モデル別名を除き80件のリクエストは対照と一致し、固定版AST採点器で全応答と保存成績を再照合した。Q4_K_Mと両者正答71問、両者誤答5問、対照のみ正答3問、候補のみ正答1問。この判定はThinking OFFの1条件分。[候補の集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-bfcl-off/summary.json) / [候補の問題別採点](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-bfcl-off/summaries/bfcl-cases.json) / [Q4_K_M対照](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-off/summary.json)

4カテゴリは各18／20。終了理由は `tool_calls` 60件、`stop` 20件。思考欄の観測、出力上限到達、空回答、出力パーサーエラーは0件。出力トークン数は最小9・中央値64.5・最大934、リクエスト時間は中央値3.53秒、合計381.43秒。ツール関数自体は実行していない。80件のリクエストは30層・キャッシュあり構成ともモデル別名を除いて一致。両者正答71問、両者誤答8問で、`irrelevance_26` は29層・キャッシュなしの構成のみ正答した。[30層・キャッシュありの集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-bfcl-off/summary.json) / [`irrelevance_26` の生応答](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-bfcl-off/raw/irrelevance_26.json)

### 29層・キャッシュなし、Thinking ONで上限に到達した設問

2026-11-27 21:05:31 JST、BFCL Thinking ONの34問目 `multiple_108` がHTTP 200で完了した。応答時間は1,952.20秒（32分32.20秒）。実入力559、実出力64,000、合計64,559トークン、入力キャッシュ0。思考欄あり、APIの終了理由は `length`。サーバーログのtask 24841では64,000出力、生成32.82 tok/s、`truncated = 0`。ツール呼び出し1,179件のうち、完全なJSON引数を持つ1,178件はすべて同じ関数と引数だった。最後の1件は引数の文字列が閉じておらず、固定版AST採点器の再採点でも不合格。生応答 `raw/multiple_108.json` のSHA-256は `ea251ba0467b60c53d7372fda89957e966c8190d2f7977bf3e78d030b28b5b0e`。続く設問の応答も保存された。

同じ設問の30層・キャッシュありのThinking ONも64,000出力で1,805.12秒、ツール呼び出し1,172件で不合格。両Thinking ONのリクエストはモデル別名を除き一致した。29層・キャッシュなしのThinking OFFは54出力・3.45秒、Q4_K_M・F16対照のThinking ONは587出力・20.09秒で、各1件のツール呼び出しで正答した。これは同じ1設問の各1回の観測。IQ3_Mの2構成はCPU MoE層数とキャッシュ設定が異なる。[29層のThinking OFF生応答](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-bfcl-off/raw/multiple_108.json) / [30層のThinking ON生応答](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-bfcl-on/raw/multiple_108.json) / [Q4_K_M対照の生応答](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-on/raw/multiple_108.json)

### 29層・キャッシュなし・マイクロバッチ512の品質、BFCL Thinking ON

2026-11-27 21:23:05 JSTに固定80問を完了し、**70／80問正答**。Q4_K_M・F16対照72／80に対する下限68／80を満たした。モデル別名を除くリクエストは対照と一致し、固定版AST採点器で80件を再採点した。両者正答68問、両者誤答6問、対照のみ正答4問、候補のみ正答2問。正答の内訳はsimple_python 19／20、multiple 17／20、parallel 17／20、irrelevance 17／20。[候補の集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-bfcl-on/summary.json) / [候補の問題別採点](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-bfcl-on/summaries/bfcl-cases.json) / [Q4_K_M対照](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-on/summary.json)

80件すべてで思考欄を観測。終了理由は `tool_calls` 62件、`stop` 17件、`length` 1件。空回答とサーバーの出力パーサーエラーは0件。出力は最小105・中央値562.5・最大64,000トークン、リクエスト時間は中央値16.66秒、合計3,439.93秒。上限に達した `multiple_108` は合計時間の56.75%。ほか79件の合計は1,487.72秒。保存した生応答は先に記録したSHA-256と一致した。[出力上限に達した生応答](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-bfcl-on/raw/multiple_108.json)

30層・キャッシュありのThinking ONとも、リクエストはモデル別名を除き同一。正答数は両方70／80で、両者正答69問、両者誤答9問。29層・キャッシュなしのみ `parallel_70`、30層・キャッシュありのみ `parallel_173` で正答した。29層・キャッシュなしのThinking OFFとONでは両者正答67問、両者誤答5問、OFFのみ正答5問、ONのみ正答3問。続けて同じ起動でHumanEvalの2条件を測定する。[30層・キャッシュありのThinking ON](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-bfcl-on/summary.json) / [29層・キャッシュなしのThinking OFF](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-bfcl-off/summary.json)

### 29層・キャッシュなし・マイクロバッチ512の品質、HumanEval Thinking OFF

2026-11-27 21:25:51 JSTに固定20問を完了し、標準Windows採点器で **19／20問正答**。Q4_K_M・F16対照は18／20、候補下限は17／20。モデル別名を除くリクエストは対照および30層・キャッシュあり構成と一致した。3構成とも `HumanEval/62` が不合格で、`HumanEval/163` は29層・キャッシュなしのみ正答した。保存応答から再抽出したコードは採点対象と一致し、固定採点器の基準解は20／20。同じコードを旧採点器にかけた参考値は19／20。[候補の集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-humaneval-off/summary.json) / [候補の問題別採点](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-humaneval-off/summaries/cases.json) / [Q4_K_M対照](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-humaneval-off/summary.json) / [30層・キャッシュありの集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-humaneval-off/summary.json)

全20件が `stop` で終了。思考欄、出力上限到達、最終コードの欠落、出力パーサーエラーは0件。出力は最小53・中央値184・最大1,502トークン、リクエスト時間は中央値6.07秒、合計155.88秒。BFCL Thinking OFF／ONとHumanEval Thinking OFFの3条件が品質基準を満たし、同じ起動でHumanEval Thinking ONへ進んだ。[採点器の記録](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-humaneval-off/configs/grader-policy.json) / [基準解の結果](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-humaneval-off/configs/canonical-controls.json)

### 29層・キャッシュなし・マイクロバッチ512の品質、HumanEval Thinking ONと全体判定

2026-11-27 21:49:58 JSTに固定20問を完了し、標準Windows採点器で **20／20問正答**。Q4_K_M・F16対照は19／20、候補下限は18／20。モデル別名を除き対照および30層・キャッシュあり構成とリクエストが一致した。30層構成も20／20で、`HumanEval/163` は両IQ3_M構成が正答し、対照が不合格だった。保存応答から再抽出したコードは採点対象と一致し、固定採点器の基準解は20／20。同じコードを旧採点器にかけた参考値は19／20。[候補の集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-humaneval-on/summary.json) / [候補の問題別採点](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-humaneval-on/summaries/cases.json) / [Q4_K_M対照](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-humaneval-on/summary.json)

全20件で思考欄を観測し、すべて `stop` で終了。出力上限到達、最終コードの欠落、サーバーの出力パーサーエラーは0件。出力は最小379・中央値2,551.5・最大6,064トークン。リクエスト時間は中央値69.55秒、合計1,435.97秒。[採点器の記録](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-humaneval-on/configs/grader-policy.json) / [基準解の結果](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-humaneval-on/configs/canonical-controls.json)

4条件の正答数はBFCL Thinking OFF／ONが72／80、70／80、HumanEval OFF／ONが19／20、20／20。対照との差は順に−2、−2、+1、+1問で、**4条件すべて品質基準を通過**した。64K境界試験とモデルハッシュ、実行ファイル、起動引数、MTP OFFを照合した。2,459メモリサンプルで最大専用VRAMは6,887 MiB、最小空きRAMは2.09 GiBで、2 GiBの基準まで約89 MiBだった。2.25 GiB未満は3サンプル、保護停止は0件。反復測定の品質・境界条件を満たした。次の試行は同じ29層・キャッシュなしでマイクロバッチ128の共通対照。[4条件の集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1/summary.json) / [メモリ時系列](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1/logs/memory.jsonl) / [サーバーの終了記録](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1/configs/cleanup.json) / [境界試験](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-speed/summary.json)

### 正答して自然終了した品質応答の所要時間

Q4_K_M・F16対照、IQ3_M 30層・キャッシュ512 MiB、IQ3_M 29層・キャッシュなしの3起動で、モデル別名を除く設問リクエストのハッシュを照合した。各条件で3構成すべてが正答し、出力が `stop` または `tool_calls` で終了して使用量を取得できた設問に絞った。秒と生成トークン数は各構成の中央値。最後の列は同じ設問で30層構成の秒数を29層構成の秒数で割り、その比の中央値を取った値と、30層構成が速かった設問数。各設問は各構成で1回。[Q4_K_Mの4条件](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1/summary.json) / [30層・キャッシュありの4条件](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1/summary.json) / [29層・キャッシュなしの4条件](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1/summary.json)

| 品質負荷 | 共通の設問数 | Q4_K_M対照（秒／出力） | IQ3_M 30層・キャッシュあり（秒／出力） | IQ3_M 29層・キャッシュなし（秒／出力） | 30層÷29層の対応中央値、30層が速かった数 |
|---|---:|---:|---:|---:|---:|
| BFCL Thinking OFF | 70 | 5.50／64.5 | 3.58／71 | 3.53／64.5 | 0.974、54／70 |
| BFCL Thinking ON | 67 | 22.48／670 | 12.34／404 | 15.80／531 | 0.939、48／67 |
| HumanEval Thinking OFF | 18 | 5.88／181.5 | 5.53／181 | 6.07／184 | 0.937、18／18 |
| HumanEval Thinking ON | 19 | 54.85／2,029 | 49.42／1,962 | 72.18／2,658 | 0.802、15／19 |

HumanEval Thinking ONでは両IQ3_M構成が20／20で、3構成に共通して正答した19問では30層・キャッシュありが設問ごとの時間比の中央値で約19.8%短かった。30層構成はCPU側へ置くexpertの層数とキャッシュ設定が異なり、Thinking ONの出力長も変わった。この比較は自然に終わった正答例の所要時間を示す。各構成の上限到達・誤答は全件集計に保存した。採用時の速度順位は独立した入力・固定出力長での反復に基づく。[速度の評価手順](PLAN.md)

### 共通対照・マイクロバッチ128の品質、BFCL Thinking OFF

2026-11-27 21:59:01 JSTに固定80問を完了し、**72／80問正答**。Q4_K_M・F16対照は74／80、下限は70／80。80件のリクエストは対照とモデル別名を除いて同一で、固定版AST採点器で全応答を再採点した。対照と両者正答70問、両者誤答4問、対照のみ正答4問、共通対照のみ正答2問。共通対照は境界試験と同じIQ3_M、CPU MoE 29層、キャッシュ0、mmap、GPU Q8_0 K/V、MTP OFF。[共通対照の集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-off-r1-bfcl-off/summary.json) / [問題別採点](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-off-r1-bfcl-off/summaries/bfcl-cases.json) / [Q4_K_M対照](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-off/summary.json)

正答内訳はsimple_python 18／20、multiple 19／20、parallel 18／20、irrelevance 17／20。終了理由は `tool_calls` 62件、`stop` 18件。思考欄、出力上限到達、空回答と出力パーサーエラーは0件。出力は最小9・中央値68.5・最大981トークン、リクエスト時間は中央値5.22秒、合計504.34秒。ツール関数自体は実行していない。

同じ29層でマイクロバッチ512にした構成との差は実行引数の `-ub` のみで、リクエストは同一だった。両者正答71問、両者誤答7問。128のみが `multiple_22`、512のみが `irrelevance_26` に正答した。両構成が正答し自然終了した71問では、設問ごとの応答時間比512÷128の中央値は0.713、512が短かったのは68問。各条件1起動で、生成長も設問ごとに実測した自然終了時の比較。続けて共通対照のThinking ONを実行する。[512の集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-bfcl-off/summary.json)

### マイクロバッチ128でのThinking ON長時間事例の照合

2026-11-27 22:06:26 JST、共通対照はBFCL Thinking ONの `multiple_108` に20.02秒で正答した。559入力、618出力、計1,177トークン、入力キャッシュ0、思考欄あり。終了理由は `tool_calls` で、完全なJSON引数を持つ呼び出しが1件だった。起動時の配置が同じ29層・キャッシュなしでマイクロバッチ512にした試行では、同じ設問が64,000出力・1,952.20秒で上限に達し、不合格だった。モデルハッシュ、実行ファイルと実引数を照合し、両起動の引数で異なるのは `-ub 128` と `-ub 512`。Thinking ONのリクエスト、実入力数559、固定採点器は一致した。30層・キャッシュあり・512も64,000出力で不合格、Q4_K_M・F16対照は587出力・20.09秒で正答。各条件1回の設問単位の観測。共通対照の生応答 `raw/multiple_108.json` のSHA-256は `0226b66c7b795909232e2d1754f2f8d840052377ad717bda7d69f7f732988064`。[29層・512の生応答](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-bfcl-on/raw/multiple_108.json) / [30層・512の生応答](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-bfcl-on/raw/multiple_108.json) / [Q4_K_M対照の生応答](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-on/raw/multiple_108.json)

Q4_K_M・F16対照がThinking ONで上限に達した `simple_python_57` は、同じリクエストでIQ3_Mの3構成すべてが1件の呼び出しで正答した。29層・128は560出力・18.05秒、29層・512は763出力・21.67秒、30層・キャッシュあり・512は194出力・6.34秒。29層・128の生応答 `raw/simple_python_57.json` のSHA-256は `b26d232d4d036de801d7add97844502c0a4ac752278f1b51c1224f5490420068`。共通対照はその後の設問も継続して収録した。[29層・512の生応答](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-bfcl-on/raw/simple_python_57.json) / [30層・512の生応答](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-bfcl-on/raw/simple_python_57.json) / [Q4_K_M対照の生応答](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-on/raw/simple_python_57.json)

### 共通対照・マイクロバッチ128の品質、BFCL Thinking ON

2026-11-27 22:25:13 JSTに固定80問を完了し、**70／80問正答**。Q4_K_M・F16対照の72／80に対する下限68／80を満たした。モデル別名を除いたリクエストは80件とも対照と一致し、固定版AST採点器で全件の成績を再照合した。対照と両者正答68問、両者誤答6問、対照のみ正答4問、共通対照のみ正答2問。正答内訳はsimple_python 19／20、multiple 18／20、parallel 16／20、irrelevance 17／20。[共通対照の集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-off-r1-bfcl-on/summary.json) / [問題別採点](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-off-r1-bfcl-on/summaries/bfcl-cases.json) / [Q4_K_M対照](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-on/summary.json)

全80件で思考欄を観測。終了理由は `tool_calls` 63件と `stop` 17件。出力上限到達、空回答と出力パーサーエラーは0件。出力は最小106・中央値509・最大1,842トークン。リクエスト時間は中央値17.08秒、合計1,559.30秒。先に記録した `multiple_108` と `simple_python_57` のSHA-256は保存した生応答と一致した。[multiple_108の生応答](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-off-r1-bfcl-on/raw/multiple_108.json) / [simple_python_57の生応答](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-off-r1-bfcl-on/raw/simple_python_57.json)

同じ29層・キャッシュなしの512と比べ、両者正答69問、両者誤答9問。128のみが `multiple_108`、512のみが `parallel_59` に正答した。正答して自然終了した共通69問では、時間比512÷128の対応中央値は0.880、512で短かったのは47問。出力トークン数の中央値は128が480、512が544。全80問の合計は128が1,559.30秒、512が3,439.93秒で、両条件から同じ `multiple_108` を除いた79問の合計は1,539.29秒と1,487.72秒だった。各条件1起動の自然応答の観測。引き続き共通対照のHumanEvalを測定する。[512の全件集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-bfcl-on/summary.json)

### 共通対照・マイクロバッチ128の品質、HumanEval Thinking OFF

2026-11-27 22:28:32 JSTに固定20問を完了し、標準Windows採点器で **19／20問正答**。Q4_K_M・F16対照は18／20、共通対照の下限は17／20。モデル別名を除くリクエストはQ4_K_Mと29層・キャッシュなしの512構成と一致した。512構成とは全20問の合否が一致し、両構成で `HumanEval/62` が不合格、`HumanEval/163` が正答だった。応答からの再抽出コードは採点対象と一致し、固定採点器の基準解は20／20。旧採点器で同じコードを採点した参考値は19／20。[共通対照の集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-off-r1-humaneval-off/summary.json) / [問題別採点](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-off-r1-humaneval-off/summaries/cases.json) / [Q4_K_M対照](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-humaneval-off/summary.json) / [512の集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-humaneval-off/summary.json)

20件すべてが `stop` で終了。思考欄、出力上限到達、最終コードの欠落と出力パーサーエラーは0件。出力は最小53・中央値190.5・最大2,126トークン、リクエスト時間は中央値6.08秒、合計188.96秒。共通対照はBFCL Thinking OFF／ON、HumanEval Thinking OFFの3条件を通過し、残るHumanEval Thinking ONの収録に進んだ。[採点器の記録](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-off-r1-humaneval-off/configs/grader-policy.json) / [基準解の結果](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-off-r1-humaneval-off/configs/canonical-controls.json)

### 共通対照・マイクロバッチ128の品質、HumanEval Thinking ONと反復への入場

2026-11-27 22:52:45 JSTに固定20問を完了し、標準Windows採点器で **20／20問正答**。Q4_K_M・F16対照19／20に対する下限18／20を満たした。モデル別名を除くリクエストはQ4_K_Mと29層・キャッシュなしの512構成に一致し、512構成も全20問正答した。対照が不合格だった `HumanEval/163` は両方のIQ3_M構成が正答。生応答から再抽出したコードは採点対象と一致し、基準解は20／20、同じコードの旧採点器での参考値は19／20。[共通対照の集計](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-off-r1-humaneval-on/summary.json) / [問題別採点](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-off-r1-humaneval-on/summaries/cases.json) / [Q4_K_M対照](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-humaneval-on/summary.json)

全20件の思考欄を観測し、すべて `stop` で終了。出力上限到達、最終コードの欠落、出力パーサーエラーは0件。出力は最小379・中央値2,293・最大6,342トークン。リクエスト時間は中央値61.87秒、合計1,442.62秒。64K境界試験とモデル・実行ファイルのハッシュ、実引数を照合した。1,697メモリサンプルで最大専用VRAM 6,817 MiB、空きRAMは最小3.50 GiB。保護停止は0件。[共通対照の4条件](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-off-r1/summary.json) / [採点器の記録](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-off-r1-humaneval-on/configs/grader-policy.json) / [メモリ時系列](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-off-r1/logs/memory.jsonl)

第1品質ブロックはIQ3_Mの3構成がすべて完走し、各200応答を保存した。表の各列は正答数。速度分母のマイクロバッチ128も境界・品質の採用条件を満たした。22:53:00 JSTに `period-006-placement-confirmation-20261127-firstverified` が始まり、全3構成を入場させた。確認用データを使う4負荷を5回、各回で構成順を固定シードの乱数で変え、1構成ごとに独立起動する。[第1品質ブロック全件](../../runs/period-006-placement-quality-20261127-firstverified/summary.json) / [境界からの入場記録](../../runs/period-006-placement-quality-20261127-firstverified/configs/quality-candidate-admission.json) / [反復入力](../../datasets/placement64k/v1/confirmation.json)

| 量子化・CPU MoE・キャッシュ・マイクロバッチ | BFCL OFF／80 | BFCL ON／80 | HumanEval OFF／20 | HumanEval ON／20 |
|---|---:|---:|---:|---:|
| Q4_K_M・32層・なし・128（F16品質対照） | 74 | 72 | 18 | 19 |
| 事前の合格ライン | 70 | 68 | 17 | 18 |
| IQ3_M・30層・512 MiB・512 | 71 | 70 | 18 | 20 |
| IQ3_M・29層・なし・512 | 72 | 70 | 19 | 20 |
| IQ3_M・29層・なし・128 | 72 | 70 | 19 | 20 |

### IQ3_Mの確認入力、独立5回の反復結果

2026-11-27 22:53:00〜11-28 00:43:06 JSTに3構成を各5回、計15起動で測った。全60リクエストの実入出力数、確認用データのハッシュ、同じ負荷のリクエストハッシュ、境界試験時との起動条件を生データから照合した。全起動が空きRAM・専用VRAM・ページ入力の条件を通過。表の時間は秒で、各5回の中央値［最小–最大］。指数は4負荷それぞれの中央値を共通対照の中央値で割った比の幾何平均。起動と予熱の時間は速度指数に含めない。[順位の機械可読出力](confirmation-firstverified-ranking.json) / [反復試験の計画](PLAN.md)

| IQ3_MのCPU MoE・キャッシュ・マイクロバッチ | 4,096／256 | 32,768／256 | 61,440／256 | 128／2,048 | 遅延指数 | 最小空きRAM（GiB） | 最大専用VRAM（MiB） |
|---|---:|---:|---:|---:|---:|---:|---:|
| 30層・512 MiB・512 | 14.05［13.94–15.01］ | 73.91［72.32–74.26］ | 135.55［134.99–136.44］ | 47.90［44.02–49.14］ | 0.478393 | 4.07 | 7,057 |
| 29層・なし・512 | 14.54［14.32–15.65］ | 71.31［70.46–72.01］ | 130.60［130.48–132.41］ | 55.82［55.16–56.26］ | 0.492202 | 4.02 | 6,849 |
| 29層・なし・128 | 29.72［29.71–31.42］ | 203.44［202.41–204.24］ | 382.28［382.12–384.26］ | 55.70［55.55–56.16］ | 1.000000 | 4.17 | 6,791 |

IQ3_Mの総合首位は30層・キャッシュあり。次点の29層・キャッシュなし・512より指数が2.81%低く、対応する5回の時間比の幾何平均は0.9511、0.9487、0.9736、0.9854、0.9679だった。差は3%以内で、順位の逆転は0回。事前の同等判定による候補は30層の1構成だった。負荷別の中央値では30層が4K入力と2,048出力、29層・512が32K入力と60K入力で最速。60Kの初トークン時間は30層127.90秒、29層・512は122.28秒。2,048出力での生成速度中央値は43.43と37.16 tok/s。[各回の時間・TTFT・生成速度](confirmation-firstverified-ranking.json)

キャッシュなしの2構成は、いずれも5回で全4負荷の生成トークン列が一致した。キャッシュありは第1回と第2回の負荷順・出力・終了時カウンターが一致。第3、第5回では第1回に対し4負荷の出力が分岐し、第4回では順序が同じ先頭2負荷の出力が一致した。短文、32K、60K、2,048出力の異なるトークン列の数は順に3、3、4、4。キャッシュは1回の起動の中で、同じ入力の再利用を無効にした各リクエストをまたいで使われる。表は予熱を含む起動全体の `ubatch <= 8` 区分。キャッシュヒット率と実測のCPU担当は終了ログから計算した。

| 回 | 負荷順 | ヒット | ミス | CPUで処理したミス | ヒット率 |
|---|---|---:|---:|---:|---:|
| 1 | 32K → 4K → 60K → 2,048出力 | 327,652 | 365,686 | 347,002 | 47.26% |
| 2 | 32K → 4K → 60K → 2,048出力 | 327,652 | 365,686 | 347,002 | 47.26% |
| 3 | 60K → 2,048出力 → 4K → 32K | 258,469 | 434,874 | 412,728 | 37.28% |
| 4 | 32K → 4K → 2,048出力 → 60K | 256,779 | 436,565 | 414,348 | 37.03% |
| 5 | 4K → 60K → 2,048出力 → 32K | 272,740 | 420,605 | 399,187 | 39.34% |

反復ブロックIDは `period-006-placement-confirmation-20261127-firstverified`。完走した15起動の生データで順位を再計算し、実行時の保存順位と一致した。[起動別の生データ](../../runs/period-006-placement-confirmation-20261127-firstverified/summary.json) / [反復への入場記録](../../runs/period-006-placement-confirmation-20261127-firstverified/configs/confirmation-admission.json) / [後続の順序変更と条件](PLAN.md)

### Q4_K_M・F16 KVの64K境界と反復への入場

2026-11-28 01:14:26 JST、Q4_K_M・CPU MoE 32層・`load-mode none`・マイクロバッチ128・MTP OFFが境界試験を完走した。品質対照に使ったモデルハッシュ・実行ファイル・起動引数と一致。1スロット65,536、CUDA0のF16 K/Vは1,280 MiB。固定長は64,512入力＋768出力、合計65,280を切り詰めなく処理し、3値の抽出が完全一致した。時間456.63秒、TTFT431.90秒。IQ3_M共通対照と固定長のリクエストハッシュが一致した。[境界の集計](../../runs/period-006-placement-capacity-20261127-q4-comparison-q4-f16-cpu32-pinned-r1-speed/summary.json) / [固定長の生データ](../../runs/period-006-placement-capacity-20261127-q4-comparison-q4-f16-cpu32-pinned-r1-speed/raw/near_limit.json)

Thinking ONは64,452入力、303出力、合計64,755トークンで3値が完全一致した。思考欄あり、入力キャッシュ0、HTTP 200・`stop` で終了し、応答は441.87秒。IQ3_Mの共通対照と、モデル別名を除いたチャットリクエストと64,452個の入力トークンIDが一致した。[Thinking ONの生データ](../../runs/period-006-placement-capacity-20261127-q4-comparison-q4-f16-cpu32-pinned-r1-speed/raw/near_limit_thinking.json) / [起動ログ](../../runs/period-006-placement-capacity-20261127-q4-comparison-q4-f16-cpu32-pinned-r1/logs/llama-server.log)

426メモリサンプルの最小空きRAMは4.90 GiB、最大専用VRAMは7,355 MiB。固定長・Thinking ONのページ入力は各26サンプル、最大835／6,706ページ/秒で、1,024ページ/秒以上の3連続は観測されなかった。先行ブロックの保存作業は固定長試行中の00:59:54〜01:02:50 JSTと重なった。事前基準を満たし、01:14:28 JSTにQ4_K_MとIQ3_M共通対照を同じ確認用4負荷で各5回、独立起動する速度測定が始まった。今回の境界データの複製と照合は、反復第1起動中の01:15:54〜01:15:58 JSTに行った。[境界ブロック](../../runs/period-006-placement-capacity-20261127-q4-comparison/summary.json) / [反復への入場記録](../../runs/period-006-placement-capacity-20261127-q4-comparison/configs/confirmation-admission.json) / [Q4_K_Mのメモリ時系列](../../runs/period-006-placement-capacity-20261127-q4-comparison-q4-f16-cpu32-pinned-r1/logs/memory.jsonl)


### Q4_K_M・F16 KV対照との5回比較

2026-11-28 01:14:28〜03:22:47 JSTに、Q4_K_M・CPU MoE 32層・`load-mode none`・F16 K/V・マイクロバッチ128と、IQ3_M・CPU MoE 29層・mmap・Q8_0 K/V・マイクロバッチ128を各5回独立起動した。両構成とも1スロット65,536、expertキャッシュなし、MTP OFF。確認用4負荷は全40件完走。モデル別名を除くリクエストと実トークン数を照合し、5回の生成トークン列は構成内でいずれの負荷も一致した。両量子化で配置とKV精度も変わるため、以下は起動プロファイル全体の比較。[反復ブロック](../../runs/period-006-placement-confirmation-20261127-q4-comparison/summary.json) / [再計算可能な順位・各回の数値](confirmation-q4-comparison-ranking.json)

| 実入力／実出力 | Q4_K_M 秒、中央値（最小–最大） | IQ3_M共通対照 秒、中央値（最小–最大） | Q4／共通対照 |
| --- | ---: | ---: | ---: |
| 4,096／256 | 33.93（33.90–34.02） | 29.71（29.59–30.68） | 1.142 |
| 32,768／256 | 239.01（238.91–239.11） | 203.35（201.61–203.49） | 1.175 |
| 61,440／256 | 451.16（451.05–451.41） | 381.87（380.99–382.30） | 1.181 |
| 128／2,048 | 54.97（54.80–55.45） | 55.23（54.81–55.98） | 0.995 |

4負荷の時間比の幾何平均はQ4_K_Mが1.12081。60KでのTTFT中央値は442.97／373.62秒、2,048出力での生成速度中央値は37.81／37.56 tok/s。専用VRAMはQ4_K_Mが最大7,353 MiB、IQ3_Mが6,791 MiB。最小空きRAMは5.02／4.28 GiBで、負荷中の有効ページ入力サンプルは起動当たり最低45／38、持続的なページ入力は0件。01:15:54〜01:15:58 JSTの境界データ保存はQ4_K_M初回開始付近、02:30:24〜02:30:26 JSTの補足計画コミットはQ4_K_M第3回の32K試行中に実行した。[Q4_K_M第3回のメモリ](../../runs/period-006-placement-confirmation-20261127-q4-comparison-q4-f16-cpu32-pinned-r3/logs/memory.jsonl) / [IQ3_M共通対照第3回のメモリ](../../runs/period-006-placement-confirmation-20261127-q4-comparison-iq3m-q8-cpu29-off-r3/logs/memory.jsonl)

先行IQ3_M反復と今回の双方で、共通対照の起動構成・確認用リクエストが一致した。共通対照の中央値の変化は負荷順に−0.03%、−0.04%、−0.11%、−0.84%。各ブロック内の共通対照を分母にした指数は、IQ3_Mの30層・512 MiBキャッシュ・マイクロバッチ512が0.47839、今回のQ4_K_Mが1.12081。各対応回の指数を同じ方法で補正したQ4_K_M／IQ3_M比は2.3844、2.4078、2.3450、2.3239、2.3385。ブロック間の比較を通じて、今回のQ4_K_MがIQ3_Mの確認済み首位を上回る負荷はなかった。03:23:03 JSTにQ4_K_Mのマイクロバッチ512を調べる補足ブロックを開始した。[先行IQ3_Mの順位](confirmation-firstverified-ranking.json) / [補足行列](configs/placement-matrix-q4-ub512.json)


### Q4_K_Mのマイクロバッチ512探索

2026-11-28 03:23:03〜03:41:50 JSTに、Q4_K_M・F16 K/V・`load-mode none` の31層と32層、IQ3_M・Q8_0 K/V・30層・512 MiBキャッシュの共通対照を、512マイクロバッチで各4負荷1回測定した。すべて65,536トークン・1スロット・MTP OFF。短文と長い生成を同じ起動で測り、別起動で32Kと60Kを測った。各モデル別名を除く探索リクエストの一致、Q4_K_Mの128プロファイルとの差が `-ub` のみであることを再確認した。[初期ブロック](../../runs/period-006-placement-triage-20261128-q4-ub512/summary.json) / [長文ブロック](../../runs/period-006-placement-longscreen-20261128-q4-ub512/summary.json) / [4負荷結合の集計](reports/q4-ub512-screening.json)

| 構成 | 4K 秒 | 32K 秒 | 60K 秒 | 2,048出力 秒 | 総合指数 | 最大VRAM MiB | 最小空きRAM GiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| IQ3_M・30層・512 MiBキャッシュ | 15.69 | 69.50 | 126.79 | 49.52 | 1.0000 | 7,057 | 4.42 |
| Q4_K_M・31層 | 15.01 | 74.98 | 138.30 | 54.24 | 1.0538 | 7,911 | 5.64 |
| Q4_K_M・32層 | 15.56 | 77.16 | 142.38 | 55.67 | 1.0858 | 7,413 | 5.13 |

対応するQ4_K_Mの128試行に対して、512の60K応答時間は31層が34.22%、32層が34.19%に短縮した。2,048出力はそれぞれ99.37%、99.40%。いずれも各条件1回の探索値。31層の4Kが同じブロックで最速のため、事前ルールに従って64K境界と品質・反復の判定に進める。31層の専用VRAMは上限まで21 MiB。32層は負荷別最速と総合指数1.03以内のどちらの入場条件にも該当しなかった。[判定方法](PLAN.md) / [31層の4Kと2,048出力](../../runs/period-006-placement-triage-20261128-q4-ub512-q4-f16-cpu31-pinned-ub512-r1-speed/summary.json)


### IQ3_Mのマイクロバッチ512での配置探索

2026-11-28 03:41:54〜04:24:56 JSTにIQ3_MのQ8_0 K/V、65,536トークン・1スロット、マイクロバッチ512、MTP OFFで8構成を測った。各構成を2回起動し、4Kと長い生成を1起動、32Kと60Kを別起動で各1回計測。モデル別名を除く探索用リクエストと、既存2対照の実行プロファイルを照合した。初期試験のランチャーに接頭辞付きブロック名を渡し、実行スクリプトが同じ接頭辞を追加した。予定した8件の初期データは実際のIDで完走。03:55:28 JSTに予定名を探した長文ランチャーが起動前に停止し、03:55:33 JSTに実際の初期IDを参照して最初の長文計測を開始した。初期測定のやり直しや長文の重複起動は発生していない。[初期ブロック](../../runs/period-006-placement-triage-period-006-placement-triage-20261128-iq3-ub512-memory/summary.json) / [長文ブロック](../../runs/period-006-placement-longscreen-20261128-iq3-ub512-memory/summary.json) / [結合結果](reports/iq3-ub512-memory-screening.json)

| CPU MoE層・expertキャッシュ・読み込み | 4K 秒 | 32K 秒 | 60K 秒 | 2,048出力 秒 | 総合指数 | 最大VRAM MiB | 最小空きRAM GiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 30層・512 MiB・mmap | 14.81 | 69.50 | 126.64 | 49.76 | 1.0000 | 7,057 | 4.69 |
| 29層・0・mmap | 15.24 | 67.30 | 121.97 | 55.26 | 1.0160 | 6,849 | 4.72 |
| 28層・0・mmap | 14.38 | 64.90 | 118.41 | 53.89 | 0.9789 | 7,243 | 4.72 |
| 27層・0・mmap | 14.00 | 63.81 | 115.46 | 52.30 | 0.9550 | 7,573 | 4.66 |
| 26層・0・mmap | 13.69 | 61.55 | 112.38 | 51.67 | 0.9320 | 7,903 | 4.66 |
| 29層・512 MiB・mmap | 14.63 | 67.67 | 123.65 | 48.10 | 0.9761 | 7,387 | 4.68 |
| 28層・512 MiB・mmap | 14.04 | 65.94 | 120.49 | 47.40 | 0.9503 | 7,783 | 4.69 |
| 29層・0・none | 13.25 | 60.95 | 112.46 | 54.57 | 0.9348 | 6,849 | 9.65 |

探索の総合最小は26層・キャッシュなし。29層・`none` は同じ29層の `mmap` 構成に対し、最小空きRAMが4.72→9.65 GiB、60Kの総時間が121.97→112.46秒。26層・キャッシュなしより専用VRAMピークが1,054 MiB小さかった。短文と32Kの最小値は29層・`none`、60Kは26層・キャッシュなし、2,048出力は28層・512 MiBキャッシュ。追加6構成がすべてメモリ基準と事前の速度条件を満たした。26層の残りは29 MiBで、今回観測したレイヤー1層分のVRAM増加330〜396 MiBを下回る。Q4_K_M・31層も含め、計7構成を65,536トークンの境界確認へ送る。[新候補の行列](configs/placement-matrix-followup-ub512.json) / [採否条件](PLAN.md)


### マイクロバッチ512の7構成で64K境界を確認

2026-11-28 04:40:05〜05:16 JST、追加したIQ3_M 6構成とQ4_K_M 1構成をそれぞれ独立起動した。全構成で65,536トークン・1スロットを確認し、固定長64,512入力＋768出力（計65,280）を処理した。Thinking ONは64,452入力＋303出力（計64,755）、HTTP 200・`stop` で、思考欄と最終JSONを取得。両試験とも先頭・中央・末尾の指定値が完全一致した。すべて既定のRAM・VRAM基準を満たし、有効ページ入力サンプルは14〜18件、持続的なページ入力は0件。[境界全件](../../runs/period-006-placement-capacity-20261128-ub512-followup/summary.json) / [品質試験への通過判定](reports/ub512-followup-capacity-admission.json)

| 構成 | 固定長 秒 | Thinking ON 秒 | 最大専用VRAM MiB | 最小空きRAM GiB | 負荷中の有効ページ入力サンプル |
| --- | ---: | ---: | ---: | ---: | ---: |
| IQ3_M・26層・キャッシュなし | 135.12 | 120.09 | 7,903 | 3.49 | 15 |
| IQ3_M・29層・キャッシュなし・none | 135.33 | 119.89 | 6,849 | 9.49 | 14 |
| IQ3_M・28層・512 MiBキャッシュ | 142.12 | 128.09 | 7,783 | 4.55 | 15 |
| IQ3_M・27層・キャッシュなし | 139.47 | 122.83 | 7,573 | 4.52 | 15 |
| IQ3_M・29層・512 MiBキャッシュ | 146.76 | 131.61 | 7,387 | 4.55 | 16 |
| IQ3_M・28層・キャッシュなし | 142.52 | 126.02 | 7,243 | 4.56 | 15 |
| Q4_K_M・31層・キャッシュなし・none | 161.97 | 147.32 | 7,911 | 5.81 | 18 |

同じIQ3_M・CPU MoE 29層・キャッシュなし・512の保存済み境界試行を照合すると、実引数で異なるのは `--load-mode mmap` → `none` のみ。CUDA0のモデルバッファは両方5,464.21 MiB、ホストのモデルバッファは同じ10,636.40 MiBで、ログ上の配置名が `CPU_Mapped` → `CUDA_Host` に変わった。固定長の負荷中中央値は空きRAM 4.26→9.65 GiB、プロセスのワーキングセット16.06→11.13 GiB、Private Bytes 7.95→18.32 GiB。Thinking ONでは順に4.12→9.65、16.20→11.14、7.96→18.33 GiB。各条件1起動、日付をまたぐ比較。Private Bytesは物理RAMの空きとは別のWindows指標で、集計ファイルの共有GPUメモリ欄は両方nullだった。生ログで得られたPID別のWDDM値は後述する。[mmapの時系列](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu29-ub512-r1/logs/memory.jsonl) / [ピン留めの時系列](../../runs/period-006-placement-capacity-20261128-ub512-followup-iq3m-q8-cpu29-none-ub512-r1/logs/memory.jsonl)

05:16:33 JST、7構成を計画に従ってBFCL・HumanEvalのThinking OFF／ONに送った。最初はIQ3_Mの26層・キャッシュなし。速度順位は境界と品質を通過した起動プロファイルの確認用4負荷・独立5回から再計算する。

7構成と先行のIQ3_M・29層・マイクロバッチ512の境界対照で、fixtureのSHA-256と、モデル別名を除く固定長・Thinking ON両方のリクエストを照合した。境界データの複製・照合は05:17:43〜05:18:05 JSTで、IQ3_Mの26層・キャッシュなしの品質試験起動と重なった。


### 追加構成の品質試験の途中経過

2026-11-28 05:18:50 JST、IQ3_M・CPU MoE 26層・キャッシュなしの最初のBFCL Thinking OFFが保護停止した。上限7,932 MiBに対し、専用VRAM 7,939 MiBが終了前の4サンプルで記録された。空きRAMの最小値は4.20 GiB。BFCLは34件の生記録が残り、4条件を完走する品質基準には到達していない。先に行った同一プロファイルの境界試験では専用VRAM最大7,903 MiBだった。境界データの複製・照合を同じ品質起動中の05:17:43〜05:18:05 JSTに行っており、Gitコミットもこの起動と重なった。[保護停止の記録](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu26-ub512-r1/configs/cleanup.json) / [専用VRAMとRAMの時系列](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu26-ub512-r1/logs/memory.jsonl) / [BFCL部分データ](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu26-ub512-r1-bfcl-off/manifest.json) / [パスの匿名化](../../publication/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu26-ub512-r1-redactions.json)

続くIQ3_M・CPU MoE 29層・キャッシュなし・`load-mode none` はBFCL Thinking OFFの全80問を完走し、72問正答。モデル別名を除くリクエストはQ4_K_M対照、同じ29層・マイクロバッチ512のmmapと全件一致し、固定採点器で全生応答を再採点した。mmapとは全80問の合否が一致。両構成が正答した72問で `none` の時間比の対応中央値は0.965、短かったのは64問。Q4_K_M対照との両者正答は71問、`none` のみ正答1問、対照のみ正答3問。出力上限到達は0件。Thinking ONとHumanEvalの2条件は別に確認する。[スコア](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu29-none-ub512-r1-bfcl-off/summary.json) / [問題別の採点](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu29-none-ub512-r1-bfcl-off/summaries/bfcl-cases.json)

今回の品質途中経過の複製・検証は05:44:02〜05:44:12 JSTで、ピン留め29層のThinking ONと重なった。


#### ピン留め29層の品質4条件が完了

2026-11-28 06:48:37 JST、IQ3_M・CPU MoE 29層・キャッシュなし・`load-mode none` の品質試験を正常終了した。BFCL Thinking OFF／ONは72／80、70／80。HumanEval OFF／ONは19／20、20／20。Q4_K_M・F16対照との差は順に−2、−2、+1、+1で、4条件すべての採用基準を通過した。モデルハッシュと実行プロファイルは境界試験と一致し、モデル別名を除く200件のリクエストを対照および同じ29層・キャッシュなし・512のmmapと照合した。mmapと4条件の正答数が一致し、BFCLは両条件とも設問単位で合否が一致した。品質起動全体の2,427メモリサンプルで、最小空きRAMは8.88 GiB、最大専用VRAMは6,887 MiB。保護停止なし。[品質全件の集計](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu29-none-ub512-r1/summary.json) / [メモリ時系列](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu29-none-ub512-r1/logs/memory.jsonl)

BFCL Thinking ONの `multiple_108` が同条件で唯一の出力上限到達だった。559入力、64,000出力、1,908.41秒、ツール呼び出し1,179件で `length` 終了し、不合格。mmapの512では1,952.20秒で同じ上限に達した。両構成が正答した70問の対応時間比の中央値は `none` ／mmapで0.971、`none` の方が短かったのは69問。各構成1起動の観測。[Thinking ONの集計](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu29-none-ub512-r1-bfcl-on/summary.json) / [`multiple_108` の生データ](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu29-none-ub512-r1-bfcl-on/raw/multiple_108.json) / [HumanEval OFF](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu29-none-ub512-r1-humaneval-off/summary.json) / [HumanEval ON](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu29-none-ub512-r1-humaneval-on/summary.json)

ピン留め29層の残りの品質データの複製・照合は06:50:16〜06:50:24 JSTで、次のキャッシュあり28層の品質試験と重なった。


#### キャッシュあり28層の品質4条件が完了

2026-11-28 08:37:09 JST、IQ3_M・CPU MoE 28層・mmap・512 MiBキャッシュ・CPUミス担当率95%を正常終了した。BFCL Thinking OFF／ONは71／80、70／80。HumanEval OFF／ONは18／20、20／20。Q4_K_M・F16対照との差は順に−3、−2、0、+1で、4条件すべて採用基準を満たした。境界試験と同じモデル・実行ファイル・起動引数を確認し、固定採点と出力を照合した。先行のキャッシュあり30層との差は実引数の `--n-cpu-moe 30` → `28`。品質全体の2,941メモリサンプルで、最小空きRAM4.15 GiB、最大専用VRAM 7,799 MiB。保護停止なし。[4条件の結果](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu28-cache512-share95-ub512-r1/summary.json) / [メモリ時系列](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu28-cache512-share95-ub512-r1/logs/memory.jsonl) / [先行30層](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1/summary.json)

Thinking OFFは先行30層と全80問の合否が一致し、共に正答した71問の対応時間比中央値は0.956。Thinking ONは共に正答68問、各構成のみ正答が2問ずつ、共に不正解8問。同じ68問の対応時間比中央値は0.944。80問の総応答時間は28層が4,663.14秒、30層が3,122.45秒で、出力上限到達は28層が2件、30層が1件。この比較は各構成1起動。[Thinking OFFの問題別採点](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu28-cache512-share95-ub512-r1-bfcl-off/summaries/bfcl-cases.json) / [Thinking ONの問題別採点](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu28-cache512-share95-ub512-r1-bfcl-on/summaries/bfcl-cases.json)

| 同じ入力の設問 | 28層の応答 | 30層の応答 |
| --- | --- | --- |
| `multiple_108`（559入力） | 19.67秒、751出力、1呼び出し、正答 | 1,805.12秒、64,000出力、1,172呼び出し、上限到達で不合格 |
| `parallel_26`（406入力） | 1,722.50秒、64,000出力、呼び出し0、上限到達で不合格 | 55.32秒、2,172出力、2呼び出し、不合格 |
| `parallel_163`（495入力） | 1,750.40秒、64,000出力、呼び出し0、上限到達で不合格 | 17.20秒、612出力、3呼び出し、正答 |

各設問を再採点し、モデル別名を除くリクエストを照合した。28層の上限到達2件は思考欄のみで最終回答とツール呼び出しがなかった。両構成から表の同じ3問を除いた77問の合計は、28層が1,170.58秒、30層が1,244.80秒。この参考値も打ち切りを含む全問の結果と一緒に残す。[multiple_108の生データ](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu28-cache512-share95-ub512-r1-bfcl-on/raw/multiple_108.json) / [parallel_26の生データ](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu28-cache512-share95-ub512-r1-bfcl-on/raw/parallel_26.json) / [parallel_163の生データ](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu28-cache512-share95-ub512-r1-bfcl-on/raw/parallel_163.json)

28層の品質データの複製・照合は08:38:22〜08:38:31 JSTで、次のキャッシュなし27層の品質起動と重なった。


#### キャッシュなし27層の品質4条件が完了

2026-11-28 10:02:50 JST、IQ3_M・CPU MoE 27層・mmap・キャッシュなしを正常終了した。BFCL Thinking OFF／ONは72／80、72／80。HumanEval OFF／ONは19／20、20／20。Q4_K_M・F16対照との差は順に−2、0、+1、+1で、4条件すべて採用基準を通過した。境界試験と同じモデル・実行ファイル・プロファイルで、固定の採点と200件のリクエストを確認した。品質全体の2,316メモリサンプルで、最小空きRAM4.16 GiB、最大専用VRAM 7,611 MiB。保護停止なし。[4条件の結果](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu27-ub512-r1/summary.json) / [メモリ時系列](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu27-ub512-r1/logs/memory.jsonl)

同じマイクロバッチ512・キャッシュなしのmmap 29層とは、BFCL Thinking OFFで全80問の合否が一致した。共に正答した72問で応答時間比の対応中央値は0.947、27層で短かったのは67問。Thinking ONは共に正答69問、27層のみ正答3問、29層のみ正答1問、共に不正解7問。共に正答した69問で対応時間比中央値は0.936。全80問の時間は27層が3,220.95秒、29層が3,439.93秒。両構成の出力上限到達は各1問で、設問が異なった。各構成1起動。[27層のThinking ON](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu27-ub512-r1-bfcl-on/summaries/bfcl-cases.json) / [mmap 29層のThinking ON](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu29-ub512-r1-bfcl-on/summaries/bfcl-cases.json)

`parallel_26` は406入力・64,000出力、1,853.16秒、最終回答とツール呼び出しなしで上限に達した。キャッシュあり28層でも同じ設問が上限に達している。一方、27層は `multiple_108` に12.13秒（403出力、1呼び出し）、`parallel_163` に31.69秒（1,168出力、3呼び出し）で正答した。モデル別名を除くリクエストは対照と一致し、問題別の生応答を固定の採点器で再確認した。[parallel_26の生データ](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu27-ub512-r1-bfcl-on/raw/parallel_26.json) / [multiple_108の生データ](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu27-ub512-r1-bfcl-on/raw/multiple_108.json) / [parallel_163の生データ](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu27-ub512-r1-bfcl-on/raw/parallel_163.json)

27層の品質データの複製・照合は10:04:14〜10:04:23 JSTで、次のキャッシュあり29層の品質起動と重なった。


#### キャッシュあり29層の品質4条件が完了

2026-11-28 10:54:30 JST、IQ3_M・CPU MoE 29層・mmap・512 MiBキャッシュ・CPUミス担当率95%を正常終了した。BFCL Thinking OFF／ONは73／80、71／80。HumanEval OFF／ONは19／20、19／20。Q4_K_M・F16対照との差は順に−1、−1、+1、0で、4条件すべて採用基準を通過した。境界試験と同じモデル・実行ファイル・起動引数であることと、Q4_K_M対照と同じ200件のリクエストを照合した。全4条件で出力上限到達と最終出力の欠落は0件。1,393メモリサンプルで最小空きRAM4.27 GiB、最大専用VRAM 7,419 MiB。保護停止なし。HumanEvalの不合格はOFFが `HumanEval/62`、ONが `HumanEval/151`。[4条件の結果](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu29-cache512-share95-ub512-r1/summary.json) / [メモリ時系列](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu29-cache512-share95-ub512-r1/logs/memory.jsonl)

同じ512 MiB・95%キャッシュの先行30層とのBFCL比較では、Thinking OFFを共に正答した71問で対応時間比の中央値が0.971。29層だけが `irrelevance_26` と `irrelevance_188` に正答した。Thinking ONは共に正答70問、共に不正解9問、29層だけ正答1問。共に正答した70問の時間比中央値は0.983。全80問の時間は29層が1,352.49秒、30層が3,122.45秒。各構成1起動の観測。[29層の問題別採点](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu29-cache512-share95-ub512-r1-bfcl-on/summaries/bfcl-cases.json) / [30層の問題別採点](../../runs/period-006-placement-quality-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1-bfcl-on/summaries/bfcl-cases.json)

29層だけが正答した `multiple_108` は559入力、429出力、1呼び出し、12.36秒。30層は同リクエストで64,000出力に達して1,805.12秒だった。両構成から同じ1問を除いた79問の合計は29層が1,340.13秒、30層が1,317.32秒。先行のキャッシュあり28層で上限に達した `parallel_26` は38.58秒で自然終了して不合格、`parallel_163` は32.43秒で正答した。入力を照合し、各生応答を固定採点器で再確認した。[multiple_108の生データ](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu29-cache512-share95-ub512-r1-bfcl-on/raw/multiple_108.json) / [parallel_26の生データ](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu29-cache512-share95-ub512-r1-bfcl-on/raw/parallel_26.json) / [parallel_163の生データ](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu29-cache512-share95-ub512-r1-bfcl-on/raw/parallel_163.json)

キャッシュあり29層の品質データの複製・照合は10:56:04〜10:56:13 JSTで、次のキャッシュなし28層の品質起動と重なった。


#### キャッシュなし28層の品質4条件が完了

2026-11-28 11:49:43 JST、IQ3_M・CPU MoE 28層・mmap・キャッシュなしを正常終了した。BFCL Thinking OFF／ONは71／80、71／80。HumanEval OFF／ONは19／20、19／20。Q4_K_M・F16対照との差は順に−3、−1、+1、0で、4条件すべて採用基準を通過した。境界試験と同じモデル・実行ファイル・プロファイルで、対照と同じ200件のリクエストを照合した。全条件で出力上限到達、最終出力の欠落、保護停止は0件。品質全体の1,491メモリサンプルで、最小空きRAM4.14 GiB、最大専用VRAM 7,257 MiB。[4条件の結果](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu28-ub512-r1/summary.json) / [メモリ時系列](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu28-ub512-r1/logs/memory.jsonl)

同じ28層・同じ入力のキャッシュありと比べると、BFCL Thinking OFFは全80問の合否が一致し、双方が正答した71問の対応時間比中央値（キャッシュなし／あり）は1.040。Thinking ONでは双方が正答70問、キャッシュなしのみ正答1問、双方が不正解9問。双方が正答した70問の対応時間比中央値は1.068。全80問の応答時間はキャッシュなし1,344.53秒、キャッシュあり4,663.14秒。キャッシュありで出力上限に達した同じ2問を双方から除いた78問では1,283.70秒と1,190.24秒。各構成1起動。両方の集計を残し、自然応答で極端に長くなる設問の影響を確認できるようにした。[キャッシュなしThinking ON](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu28-ub512-r1-bfcl-on/summaries/bfcl-cases.json) / [キャッシュありThinking ON](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu28-cache512-share95-ub512-r1-bfcl-on/summaries/bfcl-cases.json)

`multiple_108` は6.65秒・182出力・1呼び出しで正答。`parallel_26` は42.83秒・1,584出力・2呼び出しで自然終了した不正解。`parallel_163` は18.00秒・637出力・3呼び出しで正答した。同一リクエストの生応答を固定の採点器で再確認した。[multiple_108](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu28-ub512-r1-bfcl-on/raw/multiple_108.json) / [parallel_26](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu28-ub512-r1-bfcl-on/raw/parallel_26.json) / [parallel_163](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu28-ub512-r1-bfcl-on/raw/parallel_163.json)

#### Q4_K_Mの31層で品質4条件が完了

2026-11-28 12:52:38 JST、Q4_K_M・CPU MoE 31層・F16 K/V・ピン留め・マイクロバッチ512を正常終了した。BFCL Thinking OFF／ONは75／80、74／80。HumanEval OFF／ONは18／20、20／20。32層・128マイクロバッチのQ4_K_M・F16品質対照との差は順に+1、+2、0、+1で、4条件すべて採用基準を満たした。同じ31層プロファイルの境界時とモデル・実行ファイル・起動引数を照合し、対照と同じ200件のリクエストを確認した。全条件の打ち切り、最終出力欠落、保護停止は0件。1,677メモリサンプルで、最小空きRAM5.45 GiB、最大専用VRAM7,911 MiB。[4条件の結果](../../runs/period-006-placement-quality-20261128-ub512-followup-q4-f16-cpu31-pinned-ub512-r1/summary.json) / [メモリ時系列](../../runs/period-006-placement-quality-20261128-ub512-followup-q4-f16-cpu31-pinned-ub512-r1/logs/memory.jsonl)

同一GGUF・F16 K/Vの32層・128マイクロバッチ対照に対し、BFCL Thinking OFFの共に正答した74問で対応時間比中央値は0.679。Thinking ONの共に正答した71問では0.909だった。Thinking ONの80問の応答時間合計は1,742.20秒と3,723.25秒。対照で上限に達した `simple_python_57` は31層で7.10秒・212出力・1呼び出しで正答した。両構成から同じ設問を除いた79問では、1,735.10秒と1,838.62秒。CPU配置とマイクロバッチが両方異なるプロファイルの各1起動を比較した。[31層のThinking ON](../../runs/period-006-placement-quality-20261128-ub512-followup-q4-f16-cpu31-pinned-ub512-r1-bfcl-on/summaries/bfcl-cases.json) / [32層のThinking ON](../../runs/period-006-placement-quality-20261127-q4-pinned-q4-f16-cpu32-pinned-r1-bfcl-on/summaries/bfcl-cases.json) / [31層のsimple_python_57](../../runs/period-006-placement-quality-20261128-ub512-followup-q4-f16-cpu31-pinned-ub512-r1-bfcl-on/raw/simple_python_57.json)

#### 補足反復への入場

境界を通過した追加7構成のうち、6構成が4つの品質基準と資源基準を通過した。26層は専用VRAMの保護停止で品質試験を完走できなかった。12:52:47 JSTから、通過した6構成と先行首位のIQ3_M・CPU MoE 30層・512 MiBキャッシュを同じ確認用4負荷で各5回、計35回独立起動する比較を始めた。負荷順と候補順は事前の規則で変え、コンテキストはすべて入力・思考・最終回答を含む65,536トークン・1スロット。[品質ブロック](../../runs/period-006-placement-quality-20261128-ub512-followup/summary.json) / [反復への入場判定](reports/ub512-followup-confirmation-admission.json)
n


### 補足反復確認の結果

2026-11-28 12:52:47〜15:52:21 JSTに7構成を各5回独立起動し、確認用4負荷を計140件収録した。全試行が4負荷を完走し、同一の確認用fixture、モデル別名を除いたリクエスト、実入出力トークン数を照合した。表の時間は応答全体の5回の中央値。資源欄は5起動全体の最小空き物理RAM・最大専用VRAM。総合指数は同ブロックのピン留め29層を分母にした4負荷の時間比の幾何平均。[実行順と全試行への索引](../../runs/period-006-placement-confirmation-20261128-ub512-followup/summary.json) / [中央値・ばらつき・TTFT・各回の時間と品質](reports/ub512-followup-confirmation-ranking.json) / [全起動の資源・トークン・ページ入力監査](reports/ub512-followup-confirmation-resource-audit.json)

| 採用基準を満たした構成 | 4,096→256 秒 | 32,768→256 秒 | 61,440→256 秒 | 128→2,048 秒 | 総合指数 | 専用VRAM MiB | 空きRAM GiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| IQ3_M・28層・キャッシュ512 MiB | **13.35** | 70.63 | 128.48 | **46.38** | **0.98419** | 7,783 | 4.40 |
| IQ3_M・29層・キャッシュなし・ピン留め | 13.67 | **65.39** | **121.10** | 55.32 | 1.00000 | 6,849 | 9.28 |
| IQ3_M・27層・キャッシュなし | 13.83 | 67.46 | 123.99 | 52.93 | 1.00550 | 7,573 | 4.35 |
| IQ3_M・29層・キャッシュ512 MiB | 13.67 | 71.81 | 132.23 | 48.21 | 1.01102 | 7,394 | 4.40 |
| IQ3_M・28層・キャッシュなし | 14.10 | 69.16 | 126.83 | 54.24 | 1.02877 | 7,243 | 4.44 |
| Q4_K_M・31層・キャッシュなし・ピン留め | 15.59 | 80.96 | 149.81 | 54.38 | 1.14459 | 7,911 | 5.30 |

IQ3_Mのキャッシュあり28層は、ピン留め29層に対し総合指数で1.58%低く、各回の4負荷幾何平均も全5回で低かった。ピン留め29層の同番号回の時間比は順に1.02062、1.01405、1.01656、1.00460、1.00681。総合指数が首位の3%以内だった他の2構成にも反転がなかった。基準通過した6構成のうち、短文と2,048出力はキャッシュあり28層、32Kと60Kはピン留め29層が最速。60KのTTFTは121.16秒と112.77秒、2,048出力の生成速度は44.83 tok/sと37.44 tok/sだった。[同等群と負荷別最速の判定](reports/ub512-followup-confirmation-ranking.json)

旧対照のIQ3_M・30層・キャッシュ512 MiBは、第2回の32,768入力リクエスト内で3連続のページ入力を観測した。開始から3.324、20.943、38.788秒の順に40,719、7,296、1,247ページ/秒。メモリ採用条件は同一リクエストで1,024ページ/秒以上が3連続に達しないこと。第2回の空き物理RAMは最低4.67 GiB、専用VRAMは最大7,057 MiBで、ページ入力はWindowsのシステム全体のカウンター。第1、3、4、5回のページ入力は基準内だった。旧対照4負荷の中央値は14.09、73.70、135.08、47.52秒。いずれの応答も保存し、旧対照全体を本ブロックの採用対象から外した。[第2回の生ログ](../../runs/period-006-placement-confirmation-20261128-ub512-followup-iq3m-q8-cpu30-cache512-share95-ub512-r2/logs/memory.jsonl) / [対応する32K応答](../../runs/period-006-placement-confirmation-20261128-ub512-followup-iq3m-q8-cpu30-cache512-share95-ub512-r2-speed/raw/medium.json)

元の自動集計は旧対照の基準違反で終了した。第3回の進行中、14:06 JSTのコミット 51526a3a で固定した規則に従い、候補6構成の中で境界試験の専用VRAMピークが最小（6,849 MiB）のピン留め29層を分母に選んだ。選定には遅延値を使わず、測定の取り直しも行っていない。反復の35起動と、そのうち基準に合格した6構成の集計を別々に検証できる。[分母の選定根拠](reports/ub512-followup-reference-selection.json)

境界試験の読み込み方式の記述を補足する。集計ファイルの共通フィールドの共有GPUメモリはnullだったが、生のWindows WDDMサンプルには起動PIDの計上値がある。全起動中に採れた17／16件から、29層のmmap／ピン留めで各サンプルの計上インスタンスを合計すると、プロセス共有GPUメモリの最大は160／10,798 MiB。両構成とも起動ログ上のホストモデル重みは10,636.40 MiBで、ピン留め時はCUDA_Hostに計上された。WDDMの共有メモリはホスト側の利用量を示し、専用VRAMと別指標。CPU温度・クロックは今回のWindows収集項目に含まれない。GPU温度・クロック・負荷、システム全体のCPU負荷、ページ入力、プロセスのワーキングセットとPrivate Bytesは時系列に含む。[WDDMを含む実測監査](reports/ub512-followup-confirmation-resource-audit.json)

先行反復との比較に使った30層の同番号4組で、今回／先行の所要時間比の中央値は負荷順に1.00060、0.99788、0.99719、0.99254。旧29層・キャッシュなし・mmapの補正後総合指数は1.05670で、採用構成の3%以内に入る先行候補はなかった。短文のみ旧29層の個別回の補正範囲14.278〜15.899秒と首位の個別回の範囲13.300〜14.291秒が重なる。旧29層の5回の中央値に4組の補正係数の最小／最大を適用した範囲は14.497〜14.766秒で、首位の中央値13.352秒および個別回の最大14.291秒を上回る。他の負荷でも補正後の先行中央値の下限は各負荷最速の実測上限を上回り、負荷別の中央値順位は補正範囲内で変わらなかった。範囲は保存済み観測値に基づく感度点検。[対応回、補正方法に用いる係数、個別回と中央値の範囲](reports/ub512-followup-cross-block-calibration.json)

生成数は全140負荷で指定と一致した。温度0・シード42でもキャッシュあり3構成は同一構成の5回で出力列が分岐し、採用構成の負荷別の異なる出力列は3、3、4、4種だった。キャッシュなし4構成は各負荷で5回の出力列が一致した。自然応答の出力上限到達と合わせ、固定長速度の解釈に用いる。[実出力ハッシュと全開始・終了時刻](reports/ub512-followup-confirmation-resource-audit.json)n