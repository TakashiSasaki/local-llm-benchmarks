# Embedding MCP で100パスを扱う

2026年12月21日、Codex の Embedding MCP ツールを通して架空の文字列だけを測定した。モデルは `embeddinggemma2`、エンジンは `0.9.0-dev+local.eaa182bb1702`、4スレッド。モデルの SHA-256 と実行情報は [集計](summary.json) にある。実際のパッケージのパスは送信していない。調査終了を complete、一部の要求がそのまま適用されなかったことを partial として記録した。

## 読み方

- [独立平均](summaries/independent.csv) は302件の異なるテキストを永続ジョブで埋め、重複を除いたパスを等重みにした。各埋め込みは768次元の正規化済み float32。受信後は float64 で集計した。100件の平均のノルムは0.91449。逆順と重複追加はL2が0、2件交換は0.001850。
- [集合API](summaries/set-limits.csv) の17件・100件の応答はいずれも16件で、先頭16件と同じID。100件の本来の重心とのL2は0.08043。事前に件数を確認し、独立平均を使う場合は全パスの個別の単位ベクトルから計算する。
- [手動の境界と位置](summaries/packed.csv) ではトークン全体を一括平均した。100件の下6層開放は198規則中64件しか確認できないため、完全に指定を適用できた比較から除外する。境界検査の要求・応答は [rule-limit.json](raw/rule-limit.json)。
- [親ごとの連続配置](summaries/folders.csv) と [100件の語義](summaries/folder-senses.csv) は、同じ親の外だけを全層で遮断した。位置はファイルごとにリセットした。辞書順への整列による一致と、整列を行わない場合の逆順誤差を分けた。対象スパンにおける両方向正解は7/12語。[短い入力](summaries/sense-summary.csv)・[語ごとの差](summaries/senses.csv)・[5件と100件の同じ先頭グループの比較](summaries/controls.csv)。
- [新版での再検査](../period-012-embedding-mcp-recheck-20261221/README.md) は別の実行。FP32 のローカルモデルと数値を混ぜない。

## 再採点と取り直し

リポジトリのルートで Python 3.12 と NumPy 2.5.5 を使う。再採点にはモデルも通信も不要。

```powershell
python -B integrations/embedding-mcp/scripts/path_replay.py --run period-012-embedding-mcp-paths-20261221 --mode verify
```

[全要求と応答](raw/) を [SHA-256](configs/raw-sha256.json) と突き合わせ、モデル・エンジン、件数、トークン、区間、適用規則、表のバイト列を検証する。サーバー時計の時刻値はそのまま保存した。実験日時は manifest のクライアント時計による。

新規測定は新しい run で行う。以下は再実行時の入力の組み方。

1. `job-request.json` の request の inputs を `submit_embedding_job` に渡す。新しい一意の再試行キーを指定し、`embedding_job_status` で完了を確認、`embedding_job_results` で最初から next_cursor が空になるまで32件ずつ取得する。index の連番と総数を検査する。variants.json は各集合のパス名を与える。
2. `endpoints.json` の sets と `set-shifted.json` の request は `embed_set`、pair は `embed`。上限超過は境界検査のためだけに用いる。small/large の layout を `inspect_input` で取り直し、全入力で token_ids が合う場合にだけ、新しい layout_id で保存された mask と position_ids を使う。rule-limit の4件も同様。
3. `sense-*.json` は各語について6個の anchors と items 内の params の2組をそれぞれ `embed_batch` に渡した。各候補の同一語に相当する部分だけをプールする。3例文ずつ単位化して平均し、再正規化した語義重心と比べる。
4. `folder-*.json` には実際の文字列・トークンID・規則を含めた。`<eos><bos>` は境界を調べた上での合成テキスト専用の回避策。[補助関数](../../integrations/embedding-mcp/scripts/folder_request.py) の inspect_request → `inspect_input` → embed_request → `embed` → check_reply の順に使う。1親512トークン、全体2048トークン、64規則以内を確認し、異なる layout_id や解決数の不足を拒否する。MCP 内部の forward 回数は応答から確認できない。
