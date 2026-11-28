# 第8期の固定評価データ

- `gsm8k.json` はOpenAIのGSM8Kテスト分割から選んだ32問です。固定したアップストリームのコミット、原ファイルのSHA-256、添字の選択規則をJSONに記録しています。元の問題文と数値解答は添付の `LICENSE-GSM8K` のMITライセンスで配布します。[GSM8Kの固定リビジョン](https://github.com/openai/grade-school-math/tree/3101c7d5072418e28b9008a6636bde82a006892c)
- PythonはHumanEval+ v0.1.10全164問を使用します。公式リリースのgzipとEvalPlusの固定コミットは第8期の条件定義を参照してください。BFCLは`6ea5797`に固定した既存80問を使用します。[HumanEval+とBFCLの設定](../../../experiments/period-008/configs/comparison.json)／[BFCLデータ](../../bfcl/6ea5797/manifest.json)
- `documents.json` はこの実験用に作った架空の日本語記録です。短縮版は設問に関係する記録と近い名前の照合対象を含みます。長文版は同じ記録を同じ順序に置き、第7期の日本語日誌960件を指定の位置に挟みます。設問の末尾と正解は共通です。合成記録には本リポジトリのMITライセンスが適用されます。[日誌の組み立て規則](../../tufa15-matched-speed/v1/blueprint.json)
