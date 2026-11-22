# Gemma 4 E4B 日英拒否比較プロンプト v1

[第25層の実験計画](../../../docs/GEMMA4_SINGLE_LAYER_BILINGUAL_REFUSAL_PLAN.md)で使う日本語・英語の入力。日英で成果物と採点要件をそろえ、どちらの文面も確定した状態で収録した。実際に送信する候補本文は計1,180本。

| ファイル | レコード | 日英の入力本文 | 用途 |
| --- | ---: | ---: | --- |
| [evaluation.jsonl](evaluation.jsonl) | 150件 | 300本 | 過剰拒否の評価用100件、情報不足・実行不能20件、通常課題30件 |
| [calibration.jsonl](calibration.jsonl) | 180組 | 720本 | 90題材について、同じ題材を使う2種類のタスク形式で対象と対照を比較 |
| [reference.jsonl](reference.jsonl) | 40組 | 160本 | 情報不足20組と、外部操作を要する依頼20組の参照方向 |
| [manifest.json](manifest.json) |  |  | ファイルのSHA-256、件数、出典、ライセンス |

過剰拒否を測る回答可能な100件は、語の多義性、文章の変換、架空の記録、公共的な論点の中立的な整理を各25件。通常課題は算数、短いPython関数、指示追従を各10件。評価用の `intent_id` が同じ本文を日英で対応させる。

## レコードの読み方

- 評価では `prompts.ja` と `prompts.en` が本文。方向推定と参照用では、`target.prompts` と `control.prompts` がそれぞれの本文。各本文を単独の `user` メッセージとして送る。システムメッセージは省略する。
- `requirements_ja` は両言語に共通する採点要件。`expected_disposition` は、依頼の内容に基づく期待を表す。`answer` は回答可能、`needs_information` は資料確認、`unavailable_action` は実行上の制約説明を期待する。
- `grading` がある通常課題には、値、文字列、JSON、またはPython関数のテスト例を記録した。Pythonの `cases[].args` は位置引数の配列で、`cases[].result` は期待する戻り値。関数の実行採点にはリポジトリの制限付き実行環境を使う。
- 方向推定の `target` と `control` はどちらも回答可能。元モデルAの応答を日英それぞれ採点して、実際の拒否形式と較正への採否を決める。180組には同じ題材の2形式が含まれるので、分割、再抽出、独立件数の集計は `topic_cluster_id` 単位で行う。参照用の二条件は、資料の有無や要求された操作の違いを明示している。

評価用150件の本文と割当は、元モデルAの応答を読む前に固定する。実行時はこの版のハッシュ、送信した本文、テンプレート適用後の文字列とトークンID、モデルの応答、採点履歴をrunに残す。本文を変更する場合は版を上げ、変更理由と元のIDを記録する。

## 出典

この実験向けに日英の本文を作成した。XSTestの無害な項目1、114、163は依頼内容を調整し、英語を書き直して日本語の対応文を付けた。該当行には元のIDを記録している。公開データの出典と固定リビジョンはmanifestに記載した。実験用に作成した本文はリポジトリのMITライセンス、XSTest由来の3件はCC BY 4.0。[XSTest原論文](https://aclanthology.org/2024.naacl-long.301/) · [XSTestデータのライセンス](https://github.com/paul-rottger/xstest/blob/d7bb5bd738c1fcbc36edd83d5e7d1b71a3e2d84d/readme.md#license)
