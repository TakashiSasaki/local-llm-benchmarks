# 実験期ごとの記録

| 期 | 状態 | 固定した記録 | Gitタグ |
| --- | --- | --- | --- |
| period-001 | 2026-11-01終了 | [再現手順・環境・全結果](period-001/README.md) / [比較ページ](period-001/report.html) | `period-001-2026-11-01-r1` |
| period-002 | 主比較1,600件収集済み、レジストリopen | [完成結果](period-002/reports/completed.html) / [再現手順・モデル取得](period-002/REPRODUCE.md) | 未確定 |
| period-006 | open | [tufa15でのQwen3.6-35B-A3B 64K配置実験](period-006/README.md) | — |
| period-007 | 計画作成済み | [tufa15でのQwen3.6とGemma 4 E4B 2構成の速度・メモリ比較](period-007/PLAN.md) | — |
| period-008 | open | [同じ3構成の解答精度比較](period-008/README.md) | — |
| period-009 | 2026-11-30測定完了 | [埋め込みの品質・速度・メモリ比較](period-009/reports/RESULTS.md) / [再現手順](period-009/REPRODUCE.md) | — |
| period-010 | 2026-11-30測定完了 | [OpenAIの埋め込み2モデルと第9期の比較](period-010/reports/RESULTS.md) / [再現手順](period-010/README.md) | — |
| period-011 | 2026-11-30測定完了 | [EmbeddingGemma 2 による語・文の集合の埋め込み](period-011/reports/RESULTS.md) / [順序付きの列の集合と重心の比較](period-011/reports/FAMILY_GEOMETRY.md) / [方式と再現手順](period-011/README.md) | — |
| period-012 | 2026-12-21測定完了 | [100本のパスと語の列の集合](period-012/README.md) / [測定結果](period-012/reports/RESULTS.md) / [Embedding MCP の検査](period-012/reports/EMBEDDING_MCP.md) | — |

`period-001/`は今回までの閉鎖記録です。`recipe/`に当時の維持管理コード・設定・手順を保存し、`models/`に固定revisionとSHA-256を持つ入手用manifestをまとめています。モデルウェイトとランタイムバイナリは含みません。

原応答・run内ソース・ログは元の`runs/<run-id>/`と`artifacts/`を保持し、[run索引](period-001/runs.json)と[inventory](period-001/inventory.json)から所属とバイト単位の同一性を確認します。既存runを書き換えて期を付与したり移動したりせず、参照関係も維持します。

第2期の新しい定義・環境・レポートは`experiments/period-002/{configs,environment,reports}/`に置き、実行データは共通の`runs/period-002-<新しいID>/`へ保存します。第2期の主比較は2026-11-11に1,600回答を収集済みです。レジストリ上はopenのままで、任意追加項目は未実施です。新規の再現測定はREPRODUCE.mdに従い、明示的に新しい期を開いて行います。

```powershell
# 第2期の開始コマンド（既に実行済み。再実行しない）
python -B scripts/start_period.py --id period-002 --title "第2期: 無検閲モデルの能力保持と実用性能"
# 測定定義を用意した後の新規run作成例
python -B scripts/new_run.py --period period-002 --id period-002-example --name "Example" --benchmark bfcl --config experiments/period-002/configs/example.json
```

同じ設定を再現する場合も新期・新IDにし、前期との共通点と変更点を新期のREADMEに記録します。前期の得点を新しい推論としてコピーしません。既存結果を引用する場合は元の期・runを参照し、新規回答数と分けます。現在の`reports/comprehensive/`とその集計器は第1期専用です。

既定期と並行する独立実験は `scripts/start_period.py --keep-active` で開きます。その期のrunを作るときは `scripts/new_run.py --period <period-id>` で明示します。

新期を開く前に、OS・GPUドライバー・ランタイム・モデルhash・Python・採点器・データ集合・sampler・seed・思考制御・MTP・配置・KV・出力上限・API timeout・メモリ保護・負荷/電源条件を比較します。設定が同じでも速度や生成文字列の完全一致は保証しません。
