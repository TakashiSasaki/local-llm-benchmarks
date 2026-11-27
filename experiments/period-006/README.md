# Qwen3.6-35B-A3B 64K Placement on tufa15

Windowsのtufa15で、1スロット65,536トークンを保持したQwen3.6-35B-A3Bの最速構成を探す。

- [実験計画・ゴール・採用基準](PLAN.md)
- [モデル取得記録](ACQUISITION.md)
- [MTP予備測定の結果と全試行の証拠](MTP_SPEED_20261127.md)
- [IQ3_M取得用マニフェスト](../../configs/models/qwen36-35b-iq3-m.json) / [Q4_K_M取得用マニフェスト](../../configs/models/qwen36-35b-q4-k-m.json)

期は `period-006`。測定のrunは `--period period-006` を指定し、`runs/period-006-<id>/` に保存する。

## 2026-11-27 64K境界の探索結果

探索run `period-006-iq3m-q8-cpu29-mtp-on-screen-20261127` は、b12751、IQ3_M、Q8_0 K/V、CPU MoE 29層、mmap、expertキャッシュ0、MTP ONで、65,536トークンの1スロットを確認した。64,512入力から768出力を394.64秒で収録し、先頭・中央・末尾の3値を完全一致で抽出。TTFTは372.85秒、MTPは745 draft中518を採用した。入力キャッシュ0、予期した固定出力上限で終了、トランケーションなし。11:47 JST時点で取得した235メモリサンプルの最小空きRAMは2.43 GiB、最大専用VRAMは7,847 MiB。

生データ `raw/near_limit.json` のSHA-256は `2f3300e6afdc4ed1373c3ab43ea8ce1048000b715208795aa511649f0636e410`。元runは収集中のため実験用作業ツリー `.local/period-006-clean/runs/` にある。時計・メモリ値は途中時点の観測で、後続の全負荷確認と別に扱う。
