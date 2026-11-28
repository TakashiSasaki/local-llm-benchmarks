# llama.cpp b12751のCPU・GPU配置の証拠

## 対象と算出方法

初期比較のIQ3_M、65,536トークン、1スロット、Q8_0 K/V、expertキャッシュ0。llama.cpp b12751 CUDA 12.4、ソース `532d67426bb874f06a8acc6959af81b34206f7f9`。量はすべてMiB。`load_tensors` のモデルバッファはデバイス名ごとに合計した。KV、再帰状態、作業領域は起動ログの各コンテキストの割当を読んだ。`sched_reserve` の再表示は個別の新しい領域として足し上げない。VRAMのピークは `nvidia-smi` のシステム全体の観測値で、GPUコンテキストなども含みうる。[ベンチマーク結果](README.md)

| CPU MoE | 読み込み | MTP | CUDA0モデル | CPU_Mappedモデル | CUDA_Hostモデル | 本体のCUDA0 KV | 本体のCUDA0再帰状態 | 草案のCUDA0 KV | 専用VRAMピーク |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|
| 28 | mmap | OFF | 5,860.21 | 10,240.40 | 0 | 680.00 | 62.81 | 0 | 7,187 |
| 29 | mmap | OFF | 5,464.21 | 10,636.40 | 0 | 680.00 | 62.81 | 0 | 6,791 |
| 29 | none | OFF | 5,464.21 | 0 | 10,636.40 | 680.00 | 62.81 | 0 | 6,791 |
| 29 | mmap | ON | 6,320.57 | 10,636.40 | 0 | 680.00 | 69.40 | 128.00 | 7,845 |
| 30 | mmap | ON | 5,990.57 | 10,966.40 | 0 | 680.00 | 69.40 | 128.00 | 7,515 |

### 重みと演算

`-ngl all --n-cpu-moe 29` は、先頭29ブロックのルーティング対象FFN expertのup・down・gate系のテンソルをホスト側に配置する。ルーター、共有expertとAttention系の重みはこの上書きの対象外で、GPUへのレイヤー配置が適用される。入力埋め込みはCPU側の配置規則が適用される。`offloaded 42/42 layers to GPU` はレイヤー配置を表すため、ホスト側のexpertを含む今回のログにも出る。28層から29層へ移すとGPUモデルバッファが396.00 MiB減り、ホスト側に同量が増えた。[引数の処理](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/common/arg.cpp#L2633-L2642) / [expertテンソルの正規表現](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/common/common.h#L1169-L1186) / [レイヤー割当](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/src/llama-model.cpp#L1805-L1829)

`CUDA_Host` はCUDAにピン留めされたホストRAM。`none` ではホスト側のモデルバッファが `CPU_Mapped` から移り、`CUDA0` のモデルバッファは同量だった。expertがホスト側にある場合でも、実際の演算先はバッチとスケジューラーに依存する。動的キャッシュ使用時は、小さいバッチでキャッシュに当たるexpertをGPUで処理し、キャッシュが満杯になった後のミスの一部を `--moe-cache-cpu-share` に応じてCPUで実行できる。本表はメモリ配置を示す。演算ごとの割当と転送は速度測定と分けた診断試行で確認する。[b12751のMoEキャッシュ仕様](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/docs/moe-cache.md)

### b12751でのexpert単位のキャッシュ

`--moe-cache-mib` で確保したGPU領域は、デバイスとexpertテンソルのレイアウトを共有する層のグループで使う。キャッシュはレイヤー番号とexpert IDごとに選択履歴を持つ。同じマイクロバッチ内の同一expertをまとめて数え、各層で128トークンの半減期を持つ頻度スコアを更新する。追い出す候補は頻度クラスごとの最も古いエントリから選び、経過トークン数をクラスに応じて重み付けする。この仕組みにより、ルーティングで繰り返し選ばれるexpertのGPU上のコピーが残りやすくなる。[頻度スコアとLRU](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/src/llama-moe-cache.cpp#L22-L28) / [追い出しと頻度更新](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/src/llama-moe-cache.cpp#L153-L235) / [グループ化](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/src/llama-moe-cache.cpp#L421-L448)

直接キャッシュを参照するのは、32トークン以下で選ばれうるexpertがキャッシュのスロット数に収まるマイクロバッチ。CPU経路が使えるとき、キャッシュが満杯になるまではミスをGPUへアップロードし、満杯になった後は頻度スコアが低いミスから設定比率に応じてCPUのexpert演算へ回す。終了ログは選択ID数と「トークン当たりの最大選択expert数×8」を比較して、直接参照経路の統計を `ubatch <= 8` と `ubatch > 8` に分ける。32トークンは経路を選ぶ実装上限。実測したCPU担当率の分母は、その区分のキャッシュミス数。[実装上限](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/src/llama-moe-cache.cpp#L362-L375) / [キャッシュとCPU経路の選択](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/src/llama-moe-cache.cpp#L689-L724) / [CPU担当率の適用と統計区分](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/src/llama-moe-cache.cpp#L803-L875)

長文のprefillで大きなマイクロバッチを処理するとき、必要なexpertのうちキャッシュに載っている重みはGPU内で作業領域へコピーできる。生成用キャッシュの置き換えは直接参照経路が担当する。終了ログの `large batches` はGPU内コピーを集計し、同じexpertでも複数のテンソルや呼び出しで加算される。`uploaded` は直接参照経路でミスした重みをGPUへアップロードした量。今回の512 MiB試験では95%設定で `uploaded` が0%設定比93.73%減った。61,440入力の総時間はキャッシュOFFの369.19秒に対して95%設定では399.31秒だった。短いマイクロバッチのヒットや転送量は、生成とprefillを分けて評価する。[GPU内コピーの実装](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/src/llama-moe-cache.cpp#L732-L764) / [長文実測](README.md)

### MTPのメモリ費用

CPU MoE 29層のON／OFF差は、GPUモデルバッファ856.36 MiB、GPU上の本体再帰状態6.59 MiB、専用VRAMピーク1,054 MiB。本体のKVは両方とも10層分のQ8_0 K/Vで680 MiB。本体のGPU作業領域は374 MiBで一致した。ON時は同じGGUFから草案コンテキストを追加し、65,536セル・1層分のF16 K/Vで128 MiB、CUDA0作業領域27 MiBを確保していた。ON時の本体再帰状態には3トークンのリプレイが含まれる。ここでの差はこの配置とビルドの実測。別の草案長・KV精度にそのまま当てはめることはできない。

### 生ログと再確認

`tools/verify_placement64k.py` は保存された起動コマンドと設定を比較し、`/props` のモデル別名・ビルド・スロット数・容量を照合する。起動ログから本体とMTP草案それぞれのKV配置・精度・セル数を再計算する。初回の探索ログはログレベルのためKV割当を収録しておらず、検証結果の `kv_buffers` は `null`。本測定の試行には割当ログが必要。

演算配置の診断には `scripts/run_placement64k.py --stage dispatch --block <ID> --candidate <構成名>` を使う。予熱の後、4,096入力／16出力と128入力／128出力を実施する。起動するプロセスだけで `GGML_SCHED_DEBUG=2` とログレベル5を使い、CPUとCUDAに割り当てられた演算子・テンソル名を保存する。expertキャッシュ有効時は `LLAMA_MOE_CACHE_TRACE` の `MCT1` 生データと正常終了時のヒット、CPUで処理したミス数、転送量も収集する。検証ツールはレイヤー別の参照回数と頻出expert IDを再集計する。ノードの集計はグラフ割当ログの出現数で、診断の所要時間は速度順位に加えない。[b12751のグラフ割当ログ](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/ggml/src/ggml-backend.cpp#L1300-L1335) / [ルーティングトレースの形式](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/src/llama-moe-cache.cpp#L599-L640)

- [28層 mmap MTP OFF](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu28-off-r1/logs/llama-server.log)
- [29層 mmap MTP OFF](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu29-off-r1/logs/llama-server.log) / [none MTP OFF](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu29-none-r1/logs/llama-server.log) / [mmap MTP ON](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu29-on-r1/logs/llama-server.log)
- [30層 mmap MTP ON](../../runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu30-on-r1/logs/llama-server.log)

```powershell
$run = 'runs/period-006-placement-triage-20261127-a-iq3m-q8-cpu29-on-r1'
$log = "$run/logs/llama-server.log"
rg -n 'offloaded.*layers|model buffer size|KV buffer size|llama_kv_cache: size|RS buffer size|compute buffer size|creating MTP draft context' $log
rg 'CPU_Mapped model buffer size' $log |
  ForEach-Object { [double]($_ -replace '^.* = +([0-9.]+) MiB$', '$1') } |
  Measure-Object -Sum
Get-Content "$run/summaries/memory.json" -Raw
```

### CPU MoE 30層における演算配置とルーティングの実測

2026-11-27、IQ3_M、CPU MoE 30層、mmap、マイクロバッチ128、GPU Q8_0 KV、MTP OFFで、キャッシュOFFと512 MiB・CPUミス担当率95%を診断した。両条件で4,096入力／16出力と128入力／128出力のリクエストと実トークン数が一致。生成トークン列は4,096入力で一致し、128入力で分岐した。専用VRAMの最大は6,463→7,001 MiB、最小空きRAMは4.59→4.52 GiB。[診断ブロック全件](../../runs/period-006-placement-dispatch-20261127-cache95/summary.json)

両条件のログで入力埋め込みの `GET_ROWS` と、ブロック0～29のexpert `MUL_MAT_ID`、`SWIGLU` がCPUへ割り当てられた。Attentionの `FLASH_ATTN`、Gated Deltaの `GATED_DELT`、畳み込みの `SSM_CONV`、選択expertを並べる `ARGSORT` はCUDA0に出た。CUDA0のexpert `MUL_MAT_ID` はブロック0～39で確認した。実リクエスト中の `ffn_moe_up-0` を追うと、4,096入力の大きいバッチでは両条件でホスト重みのCUDA0コピーを使い、キャッシュOFFの小さい生成ではCPUの元重みを使った。キャッシュありの小さい生成では同じテンソル名で、GPU上のキャッシュを使う経路とCPU上の元重みを使う経路が出た。[キャッシュOFFの割り当てログ](../../runs/period-006-placement-dispatch-20261127-cache95-iq3m-q8-cpu30-off-r1/logs/llama-server.log) / [キャッシュありの割り当てログ](../../runs/period-006-placement-dispatch-20261127-cache95-iq3m-q8-cpu30-cache512-share95-r1/logs/llama-server.log)

`MUL_MAT_ID` の割り当て表示件数はCPUで990→990、CUDA0で2,970→3,960。CPUの `GET_ROWS` は33→363。この集計には起動時のグラフ予約を含み、件数の単位はログ上のノード割り当て。キャッシュありの正常終了時には、`ubatch <= 8` のヒット15,766、ミス35,773、うちCPU処理33,619（93.98%）を収録した。GPUへのアップロードは3,026.72 MiB、大きいバッチのGPU内コピーは25,218件・11,757.28 MiB。後者のカウンターは実処理中の起動内累計。[キャッシュありの終了記録](../../runs/period-006-placement-dispatch-20261127-cache95-iq3m-q8-cpu30-cache512-share95-r1/configs/cleanup.json) / [終了時統計ログ](../../runs/period-006-placement-dispatch-20261127-cache95-iq3m-q8-cpu30-cache512-share95-r1/logs/llama-server.log)

`MCT1` トレースのヘッダーは41ブロック、1トークン当たり8 expert。キャッシュ参照が記録された30ブロックで6,300回の参照と53,040件のexpert IDをパースした。ブロック当たりの異なるexpertは130～235。最多の例はブロック0のID 62が37件、ブロック14のID 156が96件、ブロック29のID 139が87件。ここでの頻度は予熱を含むこの起動の参照に対応し、用途ごとの頻度は実際の入力に依存する。トレースのSHA-256は `1bc80abffa0585791cb25bba3af8e502e20d2d23cb2072f078082ed6ac8b7ca5`。[ルーティングの生トレース](../../runs/period-006-placement-dispatch-20261127-cache95-iq3m-q8-cpu30-cache512-share95-r1/logs/moe-routing.trace)

### 64K境界を通過した3構成の実割当

境界ブロック `20261127-firstverified` の起動・終了ログとメモリ時系列を集計した。3構成ともIQ3_M、b12751、mmap、1スロット65,536、論理バッチ512、Flash Attention ON、MTP OFF。本体のKとVは各10層分のQ8_0でCUDA0に各340.00 MiB、GPU上の再帰状態は各62.81 MiB。表の割当と最大専用VRAMはMiB、最小空き物理RAMはGiB。[境界ブロックの集計](../../runs/period-006-placement-capacity-20261127-firstverified/summary.json)

| CPU MoE・キャッシュ指定・マイクロバッチ | CUDA0モデル | CPU_Mappedモデル | CUDA0 expertキャッシュ | CUDA0作業領域 | CUDA_Host作業領域 | 最大専用VRAM | 最小空きRAM |
|---|---:|---:|---:|---:|---:|---:|---:|
| 30層・512 MiB、CPUミス担当率95%・512 | 5,134.21 | 10,966.40 | 511.24 | 440.00 | 80.02 | 7,057 | 3.95 |
| 29層・0 MiB・512 | 5,464.21 | 10,636.40 | 0 | 440.00 | 80.02 | 6,849 | 3.99 |
| 29層・0 MiB・128 | 5,464.21 | 10,636.40 | 0 | 374.00 | 20.01 | 6,791 | 3.82 |

マイクロバッチ512の2構成を比べると、30層構成はホストに330.00 MiB多く重みを置き、511.24 MiBのキャッシュを確保した。GPU上のモデル重みとexpertキャッシュの合計は181.24 MiB多く、システム全体の専用VRAMピーク差は208 MiBだった。29層でマイクロバッチ128から512にすると、重み・KV・再帰状態の割当は同じで、作業領域がCUDA0で66.00 MiB、CUDA_Hostで60.01 MiB増えた。CUDA_HostはホストRAM上のピン留め領域。VRAMピークと最小空きRAMは構成ごとに各1起動の観測値。[30層・キャッシュありの起動ログ](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1/logs/llama-server.log) / [29層・512の起動ログ](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu29-ub512-r1/logs/llama-server.log) / [29層・128の起動ログ](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu29-off-r1/logs/llama-server.log)

30層構成の正常終了ログは、`ubatch <= 8` 区分でヒット82,885、ミス191,182、そのうちCPU処理181,255（ミスの94.81%）を記録した。ヒット率30.24%、直接参照経路のGPUアップロード13,974.98 MiB。大きいバッチの作業領域へのGPU内コピーは211,521件、98,470.97 MiB。各値は予熱、固定長、Thinking ONを含む起動内の累計で、区分内のミスを分母にした値。CPUとCUDAの演算子ごとの証拠は、上のマイクロバッチ128診断を参照。[正常終了の記録](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1/configs/cleanup.json)

### 境界負荷中の共有GPUメモリと稼働状態

上の3起動の `near_limit`、`near_limit_thinking` の開始単調時刻から応答終了までに採られたサンプルを抽出した。WindowsのGPU Process Memoryカウンターには、各サンプルで対象サーバーPIDの共有GPUメモリの値が1件あった。CPU使用率はシステム全体の中央値。GPUの温度とSMクロックは同じ区間の `nvidia-smi` の値。各区間のSMクロック中央値は2,250 MHzだった。

| CPU MoE・キャッシュ指定・マイクロバッチ | 負荷 | GPU／Windowsサンプル数 | 共有GPUメモリ（MiB） | CPU使用率中央値（%） | GPU最高温度（°C） | SMクロック最小（MHz） |
|---|---|---:|---:|---:|---:|---:|
| 30層・512 MiB・512 | 固定長 | 69／9 | 160 | 19 | 75 | 1,920 |
| 30層・512 MiB・512 | Thinking ON | 62／7 | 160 | 24 | 75 | 1,920 |
| 29層・なし・512 | 固定長 | 66／8 | 160 | 28 | 75 | 1,920 |
| 29層・なし・512 | Thinking ON | 58／8 | 160 | 18.5 | 77 | 1,890 |
| 29層・なし・128 | 固定長 | 178／22 | 100 | 25 | 74 | 2,115 |
| 29層・なし・128 | Thinking ON | 171／22 | 100 | 22.5 | 72 | 2,100 |

各行の共有GPUメモリは観測区間内の全Windowsサンプルで同じ値だった。システム全体の専用VRAMは前表の指標。CPUパッケージ温度と実効クロックは既存の時系列で欠測。20:21 JSTのWindowsセンサー確認では、プロセッサカウンターはOSの `MaxClockSpeed` と同じ4,001 MHzを返し、温度の取得元はファームウェアが報告するACPIサーマルゾーン `\_TZ.THRM` だった。このゾーンとCPUパッケージの対応は確認できていない。[30層・キャッシュありの時系列](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu30-cache512-share95-ub512-r1/logs/memory.jsonl) / [29層・512の時系列](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu29-ub512-r1/logs/memory.jsonl) / [29層・128の時系列](../../runs/period-006-placement-capacity-20261127-firstverified-iq3m-q8-cpu29-off-r1/logs/memory.jsonl) / [WindowsのACPI温度定義](https://learn.microsoft.com/en-us/windows-hardware/design/device-experiences/design-guide)

### 65,536セルの割当と出力終了の判定

b12751ではcontext shiftが無効で `slot.prompt.n_tokens() + 1 >= slot.n_ctx` に達すると、サーバーは `truncated=true` を記録して中断する。固定出力数 `n_predict` に到達した場合も終了種別は `limit` になる。今回の固定長試験では `limit` に加えて `truncated=false`、入力キャッシュ0、クライアントとサーバーの入出力トークン数の一致を要求した。[b12751の終了条件](https://github.com/ggml-org/llama.cpp/blob/532d67426bb874f06a8acc6959af81b34206f7f9/tools/server/server-context.cpp#L2171-L2186) / [保存応答の検証コード](../../tools/verify_placement64k.py)

第1境界ブロックはいずれも `/props` が1スロット65,536を報告し、起動ログで65,536のKVセルを確認した。固定長は入力64,512と出力768で合計65,280。入力にはテンプレートを含む。Thinking ONの負荷はチャットAPIの実測使用量を用い、思考と最終回答の観測、3値の完全一致、自然終了 `stop` を照合した。65,536は確保したスロット容量であり、固定長試験で切り詰めなく実証した合計は65,280トークン。[第1境界ブロック](../../runs/period-006-placement-capacity-20261127-firstverified/summary.json)

### マイクロバッチ512の上位2構成で確認した実行先

2026-11-28、64K境界を通過した2構成を、マイクロバッチ512のまま診断した。境界試験の起動条件からログレベルを4→5にし、`GGML_SCHED_DEBUG=2` を指定した。4,096入力／16出力と128入力／128出力のリクエストハッシュと実入出力数は両構成で一致した。最大専用VRAMと最小空きRAMは、29層・キャッシュなしで6,849 MiBと4.64 GiB、30層・キャッシュ512 MiBで7,057 MiBと4.67 GiB。[診断ブロック](../../runs/period-006-placement-dispatch-20261127-ub512-dispatch/summary.json)

CPUでは入力埋め込みの `GET_ROWS` と、ホストに置いたexpertの `MUL_MAT_ID`・`SWIGLU` を確認した。CPUのexpert演算は29層構成でブロック0〜28、30層構成で0〜29。CUDA0では両構成ともブロック0〜39のexpert演算が現れ、`FLASH_ATTN`、`GATED_DELT`、`SSM_CONV`、選択expertの `ARGSORT` はCUDA0に割り当てられた。ログ上の `MUL_MAT_ID` 割当は29層でCPU 957件・CUDA0 1,803件、30層でCPU 990件・CUDA0 2,760件。これらは起動時のグラフ予約も含むノード割当の件数。[29層のスケジューラログ](../../runs/period-006-placement-dispatch-20261127-ub512-dispatch-iq3m-q8-cpu29-ub512-r1/logs/llama-server.log) / [30層のスケジューラログ](../../runs/period-006-placement-dispatch-20261127-ub512-dispatch-iq3m-q8-cpu30-cache512-share95-ub512-r1/logs/llama-server.log)

実リクエスト中のブロック0の `ffn_moe_up-0` は、両条件とも4,096入力の区間で `CUDA0#blk.0.ffn_up_e` に8件割り当てられ、128入力の区間では1件だった。両区間でCPU上の元の重み `blk.0.ffn_up_exps.we` にも割当があり、キャッシュありではCUDA0上のコピー `moe_cache.blk.0.ffn_` が使われた。大きいバッチでホストからGPUへ運ぶ経路と、生成時にCPUの元重みやGPUのexpertキャッシュを使う経路が同じ起動内に現れる。

キャッシュありの正常終了時には、小バッチのヒット14,975、ミス36,565、CPUで処理したミス34,373（94.01%）を収録した。直接経路でのGPUアップロードは3,078.80 MiB、大きいバッチのGPU内コピーは8,376件・3,904.83 MiB。ルーティングトレースは30ブロックから6,300回の参照と53,040件のexpert IDを記録し、ブロックごとの異なるexpert数は129〜233だった。最多の例はブロック0のID 62（30件）、ブロック14のID 39（91件）、ブロック29のID 139（93件）。各数値は予熱を含む起動内の観測で、この入力に対応する。[ルーティングの生トレース](../../runs/period-006-placement-dispatch-20261127-ub512-dispatch-iq3m-q8-cpu30-cache512-share95-ub512-r1/logs/moe-routing.trace) / [キャッシュありの終了記録](../../runs/period-006-placement-dispatch-20261127-ub512-dispatch-iq3m-q8-cpu30-cache512-share95-ub512-r1/configs/cleanup.json)




### 採用構成の演算場所とexpert単位キャッシュ

2026-11-28 15:53:42〜15:54:32 JST、IQ3_M・CPU MoE 28層・マイクロバッチ512・mmap・キャッシュ512 MiB・CPUミス担当率95%・MTP OFFの確認構成を独立起動した。ログレベルと診断用の環境変数を変え、4,096入力／16出力と128入力／128出力を完走した。診断起動の時間は速度順位に含めていない。[演算割当の再集計](reports/ub512-winner-diagnostics.json) / [全演算の生ログ](../../runs/period-006-placement-dispatch-20261128-ub512-winner-iq3m-q8-cpu28-cache512-share95-ub512-r1/logs/llama-server.log)

| バッファ | CPU側 MiB | GPU側 MiB |
| --- | ---: | ---: |
| モデル重み | 10,240.40（CPU_Mapped） | 5,860.21 |
| うちCPU側のルーティング対象expert | 10,032.00 | — |
| 頻出expertのキャッシュ | — | 510.73 |
| 65,536セルのQ8_0 K/V | — | 680.00 |
| 再帰状態 | — | 62.81 |
| 作業領域 | 80.02（CUDA_Host） | 440.00 |

先頭28ブロック（0〜27）のルーティング対象expertの重みをホストRAMに置く。実演算では入力埋め込みの GET_ROWS と、0〜27の一部expert FFNの MUL_MAT_ID と SWIGLU がCPUに割り当てられた。CUDA0にはルーターの ARGSORT、FLASH_ATTN、GATED_DELT、SSM_CONV とGPU常駐expertに加え、0〜27のexpert演算も出た。ブロック0の ffn_moe_up-0 は、小さな生成バッチのCPU元重みとGPU内キャッシュ、大きなprefillバッチのホスト重みからのCUDA0コピーでそれぞれ確認した。MUL_MAT_IDのログ表示件数はCPU 924、CUDA0 2,760。起動時のグラフ予約を含む割当件数。[起動コマンド](../../runs/period-006-placement-dispatch-20261128-ub512-winner-iq3m-q8-cpu28-cache512-share95-ub512-r1/configs/server-command.json) / [診断の環境変数](../../runs/period-006-placement-dispatch-20261128-ub512-winner-iq3m-q8-cpu28-cache512-share95-ub512-r1/configs/diagnostic-environment.json)

MCT1トレースから、28ブロックで5,880回の参照、49,504件のexpert IDを読み取った。小さいバッチのヒットは14,882／48,086（30.95%）、ミスのうち31,165／33,204（93.86%）をCPUで実行。大きいバッチではキャッシュからのGPU内コピーが8,292件・3,852.23 MiB。終了統計には予熱を含む。確認用5起動での小さいバッチのヒット率は37.81〜40.13%、ミスのCPU担当率は94.89〜94.90%だった。キャッシュの優先順位は試行内でルーティングされた頻度によって変わる。[MCT1生データ](../../runs/period-006-placement-dispatch-20261128-ub512-winner-iq3m-q8-cpu28-cache512-share95-ub512-r1/logs/moe-routing.trace) / [確認用5起動の終了統計](reports/ub512-followup-confirmation-resource-audit.json)
