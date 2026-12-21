# Embedding MCP のエンジン変更後の再検査

[最初の検査](../period-012-embedding-mcp-paths-20261221/README.md) の途中で識別子の変更を検知した。モデル SHA-256、上流のコミット、4スレッドは同じ。今回のエンジンは `0.9.0-dev+local.3ef0b35015f0`。入力はすべて同じ架空のパス。旧版のレイアウトIDを使うと INVALID_ARGUMENT。新しい `inspect_input` のトークンIDを比較し、レイアウトIDだけを更新して測定した。

- [12入力の照合](summaries/versions.csv) で埋め込みは全件がバイト単位で一致した。[同一版の再送](summaries/controls.csv) も5/5件が一致した。閉じた10本の逆順誤差は0.00307、100本を親ごとに連続配置した場合は0.00390。
- [16・17・100件](summaries/set-limits.csv) の応答はいずれも先頭16件と一致。規則65番目の追加によるL2は0で、64番目への挿入では0.26257。100本の下6層開放は198規則のうち64件が解決された。原因がクライアント側かサーバー側かは未確定。
- 100本のうち青に属する4件だけを変えたとき、赤の jaguar のベクトルは両文脈とも不変。全体を逆順にすると0.01677、0.01784変化した。逆順でも `match_text` とトークン範囲 [1170,1172) の指示が一致した。エンジン変更に伴って `pool_span` がオブジェクトから配列に変わった。両版とも `resolved_spans.pool_span` を参照できる。
- 初回の `check-match-jaguar-0.json` にある補助フィールド actual は旧形式を想定した収集側が誤って全文を連結している。同じ要求を再送した `check-auto-jaguar-0-match.json` で対象語を確認した。両者の request・response・token_ids は完全一致する。採点には token_ids と解決区間を使った。

再採点はルートで次を実行する。前の run の生データも読み取り専用で参照する。

```powershell
python -B integrations/embedding-mcp/scripts/path_recheck.py --run period-012-embedding-mcp-recheck-20261221 --mode verify
```

取り直す場合は新しい run を作り、最初の検査と同じ手順で layout を再取得する。[raw](raw/) の original と repeat は `embed` の同一要求、set は `embed_set`。青の変更は4件を control0.txt から control3.txt に置き換えており、逆順ではグループ順とその中の順番がともに変わる。モデル内の原因の切り分けは[実装依頼](../../experiments/period-012/EMBEDDING_MCP_PROMPT.md)に含めた。
