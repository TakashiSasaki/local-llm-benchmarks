# Qwen3.6-35B-A3B 64K Placement on tufa15

Windowsのtufa15で、1スロット65,536トークンを保持したQwen3.6-35B-A3Bの最速構成を探す。

- [実験計画・ゴール・採用基準](PLAN.md)
- [モデル取得記録](ACQUISITION.md)
- [IQ3_M取得用マニフェスト](../../configs/models/qwen36-35b-iq3-m.json) / [Q4_K_M取得用マニフェスト](../../configs/models/qwen36-35b-q4-k-m.json)

期は `period-006`。測定のrunは `--period period-006` を指定し、`runs/period-006-<id>/` に保存する。
