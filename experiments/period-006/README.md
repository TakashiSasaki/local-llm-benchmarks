# Qwen3.6-35B-A3B 64K Placement on tufa15

Windowsのtufa15で、1スロット65,536トークンを保持したQwen3.6-35B-A3Bの最速構成を探す。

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
