"""Verify period-010 evidence and reproduce scores and metered API charges offline."""

import argparse
from collections import Counter
from decimal import Decimal
import gzip
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from datasets import read_tasks
from evidence import TASKS, audit_source_scores
from scoring import API_MODELS
from local_llm_benchmarks.study import load, save


RATES = {
    API_MODELS[0]: {"batch": "0.01", "synchronous": "0.02"},
    API_MODELS[1]: {"batch": "0.065", "synchronous": "0.13"},
}


def usage_rows(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as stream:
        yield from map(json.loads, stream)


def batch_usage(run, model, plan):
    totals = Counter()
    ranges = []
    started, finished = [], []
    for shard in plan:
        number = shard["number"]
        directory = run / "raw/openai-batch" / model
        result = load(directory / f"{number:02d}.json")
        counts = Counter()
        for index, attempt in enumerate(result["attempts"]):
            receipt = attempt["ingest"]
            totals["jobs"] += 1
            started.append(attempt["created_at"])
            end = attempt[attempt["status"] + "_at"]
            if end is not None:
                finished.append(end)
            reported, ledger = {}, set()
            for row in usage_rows(directory / f"{number:02d}-{index}-usage.jsonl.gz"):
                ident = row["custom_id"]
                if ident in ledger or ident not in attempt["submitted_requests"]:
                    raise ValueError(f"Unexpected batch ledger ID {model}/{ident}")
                ledger.add(ident)
                if row["http_status"] == 200:
                    left, right = row["index_range"]
                    if row["response_model"] != model or not left < right or row["api_tokens"] != row["expected_tokens"]:
                        raise ValueError(f"Bad successful batch output {model}/{ident}")
                    reported[ident] = row["api_tokens"]
                    ranges.append((left, right))
            if (set(reported) != set(receipt["completed"]) or set(attempt["submitted_requests"]) - ledger !=
                set(receipt["missing_requests"]) or sum(reported.values()) != receipt["api_tokens"] or
                ledger - reported.keys() != set(receipt["error_requests"])):
                raise ValueError("Batch result and usage ledger disagree")
            counts.update(input_tokens=sum(reported.values()), successful_requests=len(reported))
            totals["unsuccessful_request_attempts"] += len(attempt["submitted_requests"]) - len(reported)
        if counts != {"input_tokens": shard["tokens"], "successful_requests": shard["request_count"]}:
            raise ValueError(f"Batch accounting does not cover the frozen shard: {model}/{number}")
        totals.update(counts)
    end = 0
    for left, right in sorted(ranges):
        if left != end:
            raise ValueError(f"Missing or duplicate quality vectors at {model}/{left}")
        end = right
    if end != sum(shard["rows"] for shard in plan):
        raise ValueError(f"Incorrect unique vector count for {model}")
    return dict(totals, unique_inputs=end, first_submitted_at_epoch=min(started), last_terminal_at_epoch=max(finished))


def timing_usage(run, model, selection, accounting):
    counts = Counter()
    expected = {"warmup": selection["query_ids"][:10], "query": selection["query_ids"], "document": selection["doc_ids"]}
    for number in range(1, accounting["trials_per_model"] + 1):
        name = f"{model}-api-{number}"
        result = load(run / "raw/timing" / (name + ".json"))
        if result["status"] != "ok" or result["trial"] != number or result["model"] != model:
            raise ValueError(f"Unfinished timing trial {name}")
        ledger = list(usage_rows(run / "raw/openai-timing-attempts" / (name + ".jsonl")))
        ok = [row for row in ledger if row.get("http_status") == 200]
        current = [row for row in ok if row["trial_attempt"] == result["trial_attempt"]]
        if (len(current) != len(result["requests"]) or
            any(r["api_tokens"] != r["expected_tokens"] or r["response_model"] != model for r in ok)):
            raise ValueError(f"Request usage mismatches the archived measurements in {name}")
        for logged, raw in zip(current, result["requests"], strict=True):
            if (logged["ids"] != raw["ids"] or logged["api_tokens"] != raw["tokens"] or
                logged["group"] != raw["group"] or not math.isfinite(raw["elapsed_s"]) or raw["elapsed_s"] <= 0):
                raise ValueError(f"Invalid timing request in {name}")
        for group, ids in expected.items():
            group_rows = [row for row in current if row["group"] == group]
            if ([value for line in group_rows for value in line["ids"]] != ids or
                [line["api_tokens"] for line in group_rows] != accounting["groups_per_trial"][group]["expected_tokens_by_request"]):
                raise ValueError(f"Wrong timing population: {name}/{group}")
        counts.update(trials=1, timed_requests=160, warmup_requests=10, successful_http_requests=len(ok),
                      failed_http_or_network_attempts=len(ledger) - len(ok),
                      network_attempts_without_usage=sum("network_error_type" in flag for flag in ledger),
                      input_tokens=sum(row["api_tokens"] for row in ok))
    return dict(counts)


def metered_cost(run):
    configs = run / "configs"
    plan = load(configs / "openai-batch-inputs.json")["models"]
    selection = load(configs / "timing_selection.json")
    timing = load(configs / "openai-timing-input-accounting.json")
    result = {"currency": "USD", "rate_date": "2026-11-30", "rates_per_million_input_tokens": RATES,
              "basis": "successful API-reported input tokens at published standard global rates, before tax and credits",
              "models": {}}
    total = Decimal(0)
    for model, rates in RATES.items():
        evidence = {"batch": batch_usage(run, model, plan[model]), "synchronous": timing_usage(run, model, selection, timing)}
        for mode, rate in rates.items():
            charge = Decimal(evidence[mode]["input_tokens"]) * Decimal(rate) / Decimal(1_000_000)
            evidence[mode]["metered_usd"] = format(charge, "f")
            total += charge
        result["models"][model] = evidence
    return dict(result, total_metered_usd=format(total, "f"))


def vector_audit(run, work):
    cloud = work / "openai"
    receipt = load(run / "configs/openai-quality-input-accounting.json")
    input_groups = {}
    for group, expected in receipt["groups"].items():
        hashes = []
        fingerprint = hashlib.sha256()
        for row in usage_rows(work / "prepared" / f"{group}.jsonl.gz"):
            value = hashlib.sha256(row["rendered"]["minilm"].encode()).hexdigest()
            hashes.append(value)
            line = json.dumps([row["id"], value], separators=(",", ":")) + "\n"
            fingerprint.update(line.encode("ascii"))
        if len(hashes) != expected["logical_rows"] or fingerprint.hexdigest() != expected["id_to_text_sha256"]:
            raise ValueError(f"Evaluation row order changed: {group}")
        input_groups[group] = hashes
    distinct = sorted({value for hashes in input_groups.values() for value in hashes})
    if hashlib.sha256(b"".join(map(bytes.fromhex, distinct))).hexdigest() != receipt["distinct_input_sha256"]:
        raise ValueError("Distinct corpus fingerprint changed")
    positions = {value: slot for slot, value in enumerate(distinct)}
    expected_indices = {group: np.asarray([positions[value] for value in values], dtype=np.int32)
                        for group, values in input_groups.items()}
    for group, index in expected_indices.items():
        if not np.array_equal(index, np.load(cloud / "index" / f"{group}.npy")):
            raise ValueError(f"Persisted index differs from verified source IDs: {group}")
    result = {}
    for model in API_MODELS:
        unique = np.load(cloud / "unique" / f"{model}.npy", mmap_mode="r")
        count = 0
        for p in sorted((run / "raw/openai-batch" / model).glob("*-usage.jsonl.gz")):
            for row in usage_rows(p):
                if row["http_status"] != 200:
                    continue
                start, end = row["index_range"]
                if hashlib.sha256(unique[start:end].tobytes()).hexdigest() != row["vectors_sha256"]:
                    raise ValueError(f"Unique vector bytes changed: {model}/{row['custom_id']}")
                count += end - start
        if count != len(distinct) or len(unique) != count:
            raise ValueError(f"Incorrect number of verified unique vectors for {model}")
        for group, index in expected_indices.items():
            restored = np.load(work / "vectors" / model / f"{group}.npy", mmap_mode="r")
            if restored.shape != (len(index), unique.shape[1]) or restored.dtype != unique.dtype:
                raise ValueError(f"Unexpected materialized array: {model}/{group}")
            for start in range(0, len(index), 4096):
                end = start + 4096
                if not np.array_equal(restored[start:end], unique[index[start:end]]):
                    raise ValueError(f"Materialized row values changed: {model}/{group}/{start}")
        result[model] = {"verified_unique_rows": count, "restored_groups": len(expected_indices),
                         "verified_logical_rows": sum(map(len, expected_indices.values())), "dimensions": unique.shape[1]}
    return result


def tables(aggregate, cost):
    quality = aggregate["quality"]
    models = ["gemma", "minicpm", "minilm", "fastembed", *API_MODELS, "bm25"]
    title = {"gemma": "EmbeddingGemma 2 Q8_0", "minicpm": "MiniCPM5-1B Q4_K_M",
             "minilm": "MiniLM / Sentence Transformers", "fastembed": "MiniLM / FastEmbed", "bm25": "文字2-gram BM25"}
    lines = ["# 第10期の比較表", "", "## 固定評価データでの品質", "",
             "検索はnDCG@10、JSTSはSpearman順位相関。MIRACLの日英中とBelebeleの言語方向は等重みで平均した。", "",
             "| モデル | 日本語FAQ | JAQKET | JSTS | MIRACL 3言語 | Belebele同言語 | Belebele言語間 |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for model in models:
        retrieval, groups = quality["retrieval"][model], quality["language_macro"][model]
        values = [retrieval["faq"]["ndcg_at_10"], retrieval["jaqket"]["ndcg_at_10"],
                  quality["jsts"].get(model, {}).get("spearman"),
                  *(groups.get(name) for name in ("miracl", "belebele_same", "belebele_cross"))]
        lines.append("| " + " | ".join([title.get(model, model), *["—" if n is None else f"{n:.4f}" for n in values]]) + " |")

    def interval(contrasts, left, right):
        a, b = sorted((left, right))
        sample = contrasts[a + "-" + b]
        low, high = sample["ci95"]
        mid = sample["delta"]
        if left != a:
            mid, low, high = -mid, -high, -low
        return f"{mid:+.4f} [{low:+.4f}, {high:+.4f}]"

    small, large = API_MODELS
    contrasts = quality["retrieval_differences"]
    grouped = quality["language_macro_differences"]
    lines += ["", "## 品質差と対応あり95%信頼区間", "",
              "同じ評価例での差を10,000回のブートストラップで推定した。角括弧内は95%信頼区間。", "",
              "| 評価 | large − small | small − EmbeddingGemma 2 | large − EmbeddingGemma 2 |",
              "| --- | --- | --- | --- |"]
    for label, results in (("日本語FAQ", contrasts["faq"]), ("JAQKET", contrasts["jaqket"]),
                           ("JSTS", quality["jsts_differences"]), ("MIRACL 3言語", grouped["miracl"]),
                           ("Belebele同言語", grouped["belebele_same"]), ("Belebele言語間", grouped["belebele_cross"])):
        values = [interval(results, left, right) for left, right in ((large, small), (small, "gemma"), (large, "gemma"))]
        lines.append("| " + " | ".join([label, *values]) + " |")
    lines += ["", "## 単件応答と一括処理量", "",
              "単件p50、p95と8文書バッチの処理量は各試行の指標を3試行で中央値化した。API行のRAMはtufa15側のクライアントRSS。", "",
              "| 実行構成 | 単件p50 ms | 単件p95 ms | 文書/秒 | ピークRSS MiB | VRAM増分 MiB |",
              "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for condition, row in aggregate["timing"].items():
        model, device = condition.rsplit("-", 1)
        values = row["median"]
        rss = values["peak_client_rss_mib"] if device == "api" else values["peak_process_rss_mib"]
        vram = "—" if device == "api" else f"{values['peak_gpu_delta_mib']:.2f}"
        lines.append(f"| {title.get(model, model)} / {device} | {values['single_p50_ms']:.2f} | "
                     f"{values['single_p95_ms']:.2f} | {values['documents_s']:.2f} | {rss:.2f} | {vram} |")
    lines += ["", "## API使用量と料金", "",
              "APIが返した入力トークン数に公開単価を適用した。税・クレジット適用前の金額を示す。", "",
              "| モデル | Batch入力トークン | Batch料金 USD | 同期入力トークン | 同期料金 USD |",
              "| --- | ---: | ---: | ---: | ---: |"]
    for model, model_usage in cost["models"].items():
        batch, sync = model_usage["batch"], model_usage["synchronous"]
        lines.append(f"| {model} | {batch['input_tokens']:,} | {Decimal(batch['metered_usd']):.6f} | "
                     f"{sync['input_tokens']:,} | {Decimal(sync['metered_usd']):.6f} |")
    lines += ["", f"合計 **{Decimal(cost['total_metered_usd']):.6f} USD**。", ""]
    return "\n".join(lines)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run", required=True, type=Path)
    p.add_argument("--data", required=True, type=Path)
    p.add_argument("--verify-vectors-from", type=Path)
    args = p.parse_args()
    groups, tasks, sts = read_tasks(args.data)
    audit = audit_source_scores(args.run, groups, tasks, sts)
    aggregate = load(args.run / "summaries/aggregate.json")
    for model in API_MODELS:
        if set(aggregate["quality"]["retrieval"][model]) != set(TASKS):
            raise ValueError(f"Incomplete cloud quality: {model}")
        if aggregate["quality"]["jsts"][model]["pairs"] != 1457:
            raise ValueError(f"Incomplete cloud STS: {model}")
    if audit != {"relevance_rows": 13120, "rank_rows": 86440, "sts_rows": 8742}:
        raise ValueError(f"Wrong evaluation population: {audit}")
    cost = metered_cost(args.run)
    save(args.run / "summaries/openai-score-audit.json", audit)
    save(args.run / "summaries/openai-api-usage.json", cost)
    (args.run / "summaries/tables.md").write_text(tables(aggregate, cost), encoding="utf-8", newline="\n")
    if args.verify_vectors_from:
        save(args.run / "summaries/openai-vector-audit.json", vector_audit(args.run, args.verify_vectors_from))
    print(json.dumps({"quality": audit, "metered_usd": cost["total_metered_usd"]}))


if __name__ == "__main__":
    main()
