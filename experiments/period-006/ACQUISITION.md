# Qwen3.6-35B-A3Bのモデル取得記録

2026-11-27のtufa15。IQ3_Mを軽量側、Q4_K_Mを品質対照として用意する。両方とも [Bartowskiの固定リビジョン](https://huggingface.co/bartowski/Qwen_Qwen3.6-35B-A3B-GGUF/tree/5c2410d71524f4f72b023ce8daf7a80528226d5f) `5c2410d71524f4f72b023ce8daf7a80528226d5f`、Apache-2.0。保存先はGit管理外の `C:\LocalLLM\models`。

| 量子化 | ファイル | 期待するバイト数 | 期待するSHA-256 |
| --- | --- | ---: | --- |
| IQ3_M | `Qwen_Qwen3.6-35B-A3B-IQ3_M.gguf` | 17,791,661,696 | `aedaa7010e09065d3a4129a624e45804ccfa1950838e67ee935b87d1e71a3d1f` |
| Q4_K_M | `Qwen_Qwen3.6-35B-A3B-Q4_K_M.gguf` | 22,285,080,192 | `b46fedd33e0bfb0cae308aa3c158d0a4b2c4a1d2185a1ed6f093cdaf39064772` |

## 取得と検証の経過

- 10:04:10 JSTにIQ3_Mの取得を開始。Python 3.15.2、curl 8.22.0、並列数8、期待266範囲。
- 10:07:21 JSTにQ4_K_Mの独立した取得を開始。並列数20、期待333範囲。モデルごとのWindowsファイルロックで、各出力に書き込む処理を1つに保つ。
- 10:16:01 JSTの確認では、期待したバイト数を満たす範囲がIQ3_Mで55、Q4_K_Mで50。Q4_K_Mで少なくとも2件のHTTP転送タイムアウト（curl 28）を観測し、同じ固定URLの範囲取得を再試行した。この時点では両方の最終ファイルが未生成。
- 10:57 JSTにQ4_K_Mの333範囲を受信。連結後、11:06:35 JSTに最終GGUFの22,285,080,192バイトと表のSHA-256の一致を確認した。取得ジョブの終了コードは0。
- 11:06 JSTにIQ3_Mの初回ジョブはcurl 56（Schannelの通信切断）で終了。サイズが一致する範囲201件・約12.56 GiBが残った。初回ジョブ終了を確認してから、同じダウンローダー、同じURL・ハッシュ、並列数12、curlの最大再試行8回で再開した。既存範囲はサイズと `Content-Range` が一致した場合に再利用する。
- 11:22:09 JSTにIQ3_Mの再開ジョブが終了コード0で完了。266範囲を連結し、最終GGUFの17,791,661,696バイトと表のSHA-256の一致を確認した。ログ上のcurl 28はIQ3_Mで12行、Q4_K_Mで27行、curl 56はIQ3_Mで6行。これは通信エラーの出力行数で、モデルの起動失敗件数とは別。

両GGUFの合計は40,076,741,888バイト。テキスト処理用のため画像用 `mmproj` と別配布のMTP GGUFは取得していない。MTP予備測定ではQ4_K_M本体に含まれる層を使う。

各範囲はバイト数とHTTP `Content-Range` を照合する。連結後に全体サイズとSHA-256を照合し、成功時に `.part` を最終ファイル名へ変更する。走行時の取得スクリプトのSHA-256は `1b7ae6d6224f9549f1c3facae24a7cd86f409b2a9e0dc85cf64c516bd3f47c72`。コンソールログは `C:\LocalLLM\logs\qwen36-placement-acquisition-20261127.log` と `qwen36-placement-acquisition-20261127-q4.log` に保存する。

## 再取得コマンド

PowerShellでリポジトリルートから実行する。`$Python` には動作確認済みのWindows Python実体を指定する。

```powershell
& $Python -B scripts/download_pinned_model.py --manifest configs/models/qwen36-35b-iq3-m.json --model-dir C:\LocalLLM\models --connections 8
& $Python -B scripts/download_pinned_model.py --manifest configs/models/qwen36-35b-q4-k-m.json --model-dir C:\LocalLLM\models --connections 20
```
