# 埋め込みモデルの実験記録の移転先

この PC では `C:\embedding-model-benchmarks` に独立した Git リポジトリを作りました。`README.md` は期別の案内、`index.html` は個別の実験一覧です。新しい埋め込み実験は移転先で管理します。

| 移転内容 | 移転先の相対パス |
| --- | --- |
| 第4期の Gemma 4 と EmbeddingGemma 2 の同時配信 | `experiments/period-004/reports/GEMMA_EMBEDDING_DUAL_GPU_ROUTER_20261122.md` |
| 同時配信で使ったモデルのハッシュ | `runs/period-004-gemma-embedding-dual-gpu-router-20261122/configs/model-hashes.json` |
| 第9〜12期の計画・結果・再現手順 | `experiments/period-009/` から `experiments/period-012/` |
| 計20件の実験データと測定時のソース | `runs/<run-id>/` |
| ベンチマークと MCP 検算 | `benchmarks/embedding_study/`、`integrations/embedding-mcp/` |
| 分離元と移転先のコミットIDの対応 | `docs/commit-map.tsv` |

生成モデル側には第4期の BFCL・HumanEval などが残ります。生成モデルの比較にも使う[同時配信用スクリプト](../serving/gemma-dual-gpu/README.md)は、[運用用テンプレート](../serving/gemma-dual-gpu/models.ini)で引き続き動作します。過去の実験に封入した `source/` の内容やモデル本体の場所は変えていません。

分離前の全記録はこのリポジトリの `bdcd75266ad4b9d1ab5f2b188b86515b8ed65034` から読めます。移転先が手元にない場合にも参照できます。

```powershell
git show bdcd75266ad4b9d1ab5f2b188b86515b8ed65034:experiments/period-012/reports/RESULTS.md
git log bdcd75266ad4b9d1ab5f2b188b86515b8ed65034 -- benchmarks/embedding_study/
```
