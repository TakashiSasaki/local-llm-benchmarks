# Gemma 4 と EmbeddingGemma 2 の同時配信

llama.cpp b11960 の CUDA 版で、モデルごとのプロセスを1台のルーターから利用します。Gemma 4 E4B IT Q4_K_M 本体と MTP アシスタント、テキスト用 EmbeddingGemma 2 Q8_0 の重みをすべて CUDA0 に配置します。コンテキストは Gemma 4 が65,536トークン（F16 KV）、EmbeddingGemma 2 が2,048トークンです。スロットは各1つです。埋め込み入力は特殊トークンを含めて1件あたり1,024トークンまでです。[測定レポート](../../experiments/period-004/reports/GEMMA_EMBEDDING_DUAL_GPU_ROUTER_20261122.md)

## 接続

クライアントの Base URL は従来の `http://<LAN または Tailscale の IPv4>:18080/v1` です。`GET /v1/models` で一覧を取得できます。

| 用途 | API | リクエストの `model` |
|---|---|---|
| チャット | `POST /v1/chat/completions` | `gemma-4-e4b-mtp` |
| テキスト埋め込み | `POST /v1/embeddings` | `embeddinggemma-2` |

`GET /health` はルーターへの疎通を確認します。モデルのロード状態は `service.ps1 status` で確認できます。ネットワーク側では推論向けの HTTP API を提供し、モデルのロードやダウンロードといった管理操作は `127.0.0.1:18081` に限定します。既存のLAN・Tailscale用ファイアウォールルールを使います。API キーは不要です。ブラウザー版 llama.cpp Web UI は無効です。

## 起動・停止

PowerShell 7.4 以上でリポジトリのルートから実行します。起動前に `18080` と `18081` を解放してください。ワークスペースの `bin\b11960-cuda12.4` にランタイムを、`models` に測定と同じ3つのGGUFを置きます。[ウェイトとSHA-256](../../runs/period-004-gemma-embedding-dual-gpu-router-20261122/configs/model-hashes.json)

```powershell
.\serving\gemma-dual-gpu\service.ps1 start
.\serving\gemma-dual-gpu\service.ps1 status
.\serving\gemma-dual-gpu\service.ps1 stop
```

ランタイムの既定パスはリポジトリと同じ親フォルダー内です。別の配置では `-Workspace`、Python の既定パスが存在しない環境では `-Python` で実行ファイルを指定します。起動時に両モデルのロードが完了してからプロキシを開きます。状態ファイルとログはワークスペースの `serving\gemma-dual-gpu` に保存されます。起動は手動です。

Gemma 4 単独配信に戻す場合は、上記の `stop` を実行してから、ワークスペースの `serving\gemma4-e4b-mtp\start.ps1` を起動します。既定は5層改変版です。この測定で使った従来版の128K単独配信を起動するときは `-Stock` を指定します。
