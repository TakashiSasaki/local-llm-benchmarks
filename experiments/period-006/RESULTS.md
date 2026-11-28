# tufa15でのQwen3.6-35B-A3Bの採用構成

Windows 11、Ryzen 9 7940HS（8コア16スレッド）、RAM 32 GiB、RTX 4070 Laptop（専用8,188 MiB）で、1スロット65,536トークンのテキスト推論を比較した。llama.cppはb12751（532d67426）のCUDA 12.4版を使用。この版で対象機能が動作したため、実験のための追加アップデートはしていない。Hugging FaceのBartowskiの固定リビジョンからIQ3_MとQ4_K_Mを取得し、バイト数とSHA-256を照合した。画像用のmmprojは省略した。[目標・方法・採用基準](PLAN.md) / [モデル取得](ACQUISITION.md) / [PCと実行バイナリ](environment/mtp-speed-20261127.json)

## 速度とメモリ

**4負荷を等重みとした総合最速はIQ3_M・CPU MoE 28層・GPU expertキャッシュ512 MiB・MTP OFF。** CPUスレッドは生成・バッチとも8。論理バッチとマイクロバッチを512にし、GPU上のK/VをQ8_0、Flash AttentionをON、ホスト重みをmmapとする。32K・60K入力の最速はIQ3_M・CPU MoE 29層・ピン留め（`--load-mode none`）・キャッシュなし。同じ固定入力・出力で各5回独立起動した中央値。[全7構成の実行順](../../runs/period-006-placement-confirmation-20261128-ub512-followup/summary.json) / [6適格構成の順位](reports/ub512-followup-confirmation-ranking.json)

| 実負荷 | 28層・キャッシュ512 MiB | 29層・ピン留め |
| --- | ---: | ---: |
| 4,096入力／256出力 | **13.35秒** | 13.67秒 |
| 32,768入力／256出力 | 70.63秒 | **65.39秒** |
| 61,440入力／256出力 | 128.48秒 | **121.10秒** |
| 128入力／2,048出力 | **46.38秒** | 55.32秒 |
| 60Kで初トークンまで | 121.16秒 | **112.77秒** |
| 2,048出力の生成速度 | **44.83 tok/s** | 37.44 tok/s |
| 5起動の最大専用VRAM／最小空き物理RAM | 7,783 MiB／4.40 GiB | **6,849 MiB／9.28 GiB** |

キャッシュあり28層は総合指数0.98419。ピン留め29層に対して5回とも4負荷の時間比の幾何平均が低かった。長文入力を重視するとピン留め29層は60Kで約7.38秒短く、専用VRAMは934 MiB少ない。Q4_K_M・F16 KVの31層は品質4条件を通過し、総合指数1.14459、専用VRAMは最大7,911 MiB。30層キャッシュありは第2回の持続的なページ入力で採用基準外。旧対照除外後の分母は、境界時の専用VRAMピークが適格候補で最小だったピン留め29層を使った。[先行実験との補正比較](reports/ub512-followup-cross-block-calibration.json) / [全35起動の資源と応答](reports/ub512-followup-confirmation-resource-audit.json)

## 64Kと品質

両構成とも65,536トークン・1スロット、context shift無効で、64,512入力＋768出力（計65,280）を切り詰めず処理した。別のThinking ONチャットでは64,452入力＋303出力（計64,755）で、思考欄を取得し、完了理由は `stop`。両試験で先頭・中央・末尾に置いた3値を完全一致で回収した。65,536はテンプレート、入力、思考、最終回答が共有する容量。[28層の境界](../../runs/period-006-placement-capacity-20261128-ub512-followup-iq3m-q8-cpu28-cache512-share95-ub512-r1-speed/summary.json) / [29層の境界](../../runs/period-006-placement-capacity-20261128-ub512-followup-iq3m-q8-cpu29-none-ub512-r1-speed/summary.json)

採用構成はBFCL Thinking OFF／ONで71／80と70／80、HumanEvalで18／20と20／20。ピン留め29層はBFCLが72／80と70／80、HumanEvalが19／20と20／20。両方ともQ4_K_M・F16対照に対する事前の許容幅内だった。品質は各構成1起動で、採用構成のBFCL Thinking ONには64,000出力の上限到達が2件あった。キャッシュありでは固定シードと温度0でも繰り返しの出力列が分岐した。固定出力で測った速度と、自然応答の品質・出力長は、それぞれの測定値で判断する。[28層の品質全件](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu28-cache512-share95-ub512-r1/summary.json) / [29層の品質全件](../../runs/period-006-placement-quality-20261128-ub512-followup-iq3m-q8-cpu29-none-ub512-r1/summary.json)

## RAM、VRAMと実際の演算

採用構成はホストRAMにモデル重み10,240.40 MiBをmmapし、そのうち10,032 MiBが先頭28ブロックのルーティング対象expert。GPUにはモデル重み5,860.21 MiB、expertキャッシュ510.73 MiB、K/V 680 MiB、再帰状態62.81 MiB、作業領域440 MiBを割り当てた。CPUは入力埋め込みの参照と一部のexpert FFNを実行し、GPUはAttention、ルーター、Gated Delta、常駐・キャッシュ済みのexpertを処理する。大きいprefillではホストの選択expertをGPUへ転送する経路も動いた。小さいバッチでGPUキャッシュのヒット率は確認用5起動で37.81〜40.13%。キャッシュ満杯後のミスをCPUに回す設定は95%で、全ミスに対する実測CPU担当率は94.89〜94.90%だった。[演算ログとキャッシュ統計](PLACEMENT_EVIDENCE.md)

ピン留め29層は、ホストモデル重み10,636.40 MiBをCUDA_Hostに置く。WindowsのPID別共有GPUメモリのピークは同じ29層のmmap 160 MiBに対して10,798 MiB。両条件とも同じGPUモデルバッファ5,464.21 MiBで、Windowsがホスト側に計上する共有GPUメモリと専用VRAMの値を区別した。[WDDM計上値の集計](reports/ub512-followup-confirmation-resource-audit.json)

採用構成でのMTP ONは、予熱で草案72トークン中38を採用した。専用VRAMが7,939 MiBに達し、実験上限7,932 MiBを3サンプル連続で超えたため、4Kリクエストの最初の応答イベントの前に保護停止した。メモリ基準内で4負荷を完走した29層・キャッシュなし・mmapでは、MTP ONで4Kが3.89%短く、2,048出力が7.57%長く、総合時間比は1.02017。今回の採用値はMTP OFF。[MTP ON／OFFの実験記録](MTP_SPEED_20261127.md)

## 保存済み引数での起動と再集計

リポジトリルートのPowerShellで、採用構成の実引数をそのまま使える。採用記録のポート8089はループバック専用。実験時のバイナリとモデルの保存先を参照する。[採用構成の全引数](../../runs/period-006-placement-confirmation-20261128-ub512-followup-iq3m-q8-cpu28-cache512-share95-ub512-r1/configs/server-command.json) / [ピン留め29層の全引数](../../runs/period-006-placement-confirmation-20261128-ub512-followup-iq3m-q8-cpu29-none-ub512-r1/configs/server-command.json)

```powershell
$record = 'runs/period-006-placement-confirmation-20261128-ub512-followup-iq3m-q8-cpu28-cache512-share95-ub512-r1/configs/server-command.json'
$command = [string[]](Get-Content -LiteralPath $record -Raw | ConvertFrom-Json).args
$serverExe = $command[0]
$serverArgs = $command[1..($command.Count - 1)]
& $serverExe @serverArgs
```

順位の再計算は推論を再実行せず、保存済みの境界・品質・速度を読み直す。以下はリポジトリルートでの実行コマンド。

```powershell
python -B -X utf8 tools/rank_placement64k.py `
  --confirmation-block period-006-placement-confirmation-20261128-ub512-followup `
  --capacity-block period-006-placement-capacity-20261128-ub512-followup `
  --capacity-block period-006-placement-capacity-20261127-firstverified `
  --quality-block period-006-placement-quality-20261128-ub512-followup `
  --quality-block period-006-placement-quality-20261127-q4-pinned `
  --quality-block period-006-placement-quality-20261127-firstverified `
  --reference iq3m-q8-cpu29-none-ub512 `
  --quality-reference q4-f16-cpu32-pinned
```

[時系列と全試行の索引](README.md) / [採用構成の演算・MTP監査](reports/ub512-winner-diagnostics.json) / [終了時のプロセス確認](environment/final-service-state.json)
