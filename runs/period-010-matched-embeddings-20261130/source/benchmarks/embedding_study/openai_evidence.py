"""Verify period-010 evidence and reproduce scores and metered API charges offline."""

import argparse
from collections import Counter
from decimal import Decimal
import gzip
import json
import math
from pathlib import Path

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


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run", required=True, type=Path)
    p.add_argument("--data", required=True, type=Path)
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
    print(json.dumps({"quality": audit, "metered_usd": cost["total_metered_usd"]}))


if __name__ == "__main__":
    main()
