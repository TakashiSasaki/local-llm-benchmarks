"""Audit a completed period-009 run and render comparison tables from saved evidence."""
import argparse
from collections import defaultdict
import json
from math import isfinite
from pathlib import Path
import re

import numpy as np

from collect import CONDITIONS, DIMENSIONS, MODES, SEED, batches, selected
from datasets import digest, jsonl, read_tasks
from scoring import summarize_quality, summarize_timing
from tokenization import MAX_TOKENS, render as render_input
from local_llm_benchmarks.study import load, save, validate_run

TASKS = {"faq": 2048, "jaqket": 997, "miracl-ja": 797, "miracl-en": 787, "miracl-zh": 391,
         **{f"belebele-{q}-{d}": 900 for q in ("ja", "en", "zh") for d in ("ja", "en", "zh")}}
GROUPS = {
    "faq.q": 2048, "faq.d": 22794, "jaqket.q": 997, "jaqket.d": 65802,
    "jsts.a": 1457, "jsts.b": 1457, "miracl-ja.q": 797, "miracl-ja.d": 79700,
    "miracl-en.q": 787, "miracl-en.d": 78700, "miracl-zh.q": 391, "miracl-zh.d": 39100,
    **{f"belebele-{l}.{r}": n for l in ("ja", "en", "zh") for r, n in (("q", 900), ("d", 488))},
}
OBSERVED_DIMENSIONS = {**DIMENSIONS, "minicpm": 1536}


def audit_source_scores(run, groups, tasks, sts):
    expected = {
        (task.id, qid): ({doc: value for doc, value in rel.items() if value > 0},
                         (task.clusters or {}).get(qid))
        for task in tasks for qid, rel in task.qrels.items()
    }
    label_count = len(expected)
    for row in jsonl(run / "raw/relevance.jsonl.gz"):
        key = row["task"], row["id"]
        if expected.pop(key, None) != (row["positive"], row["cluster"]):
            raise ValueError(f"Unexpected relevance or resampling labels for {key}")
    if expected:
        raise ValueError("Missing relevance labels from the fixed inputs")

    task_by_id = {task.id: task for task in tasks}
    rank_count = 0
    for path in sorted((run / "raw/ranks").glob("*/*.jsonl.gz")):
        task = task_by_id[path.name.removesuffix(".jsonl.gz")]
        seen = set()
        corpus = groups[task.corpus].keys()
        for row in jsonl(path):
            qid, rank = row["id"], row["rank"]
            if qid in seen or qid not in task.qrels:
                raise ValueError(f"Unexpected or duplicate query in {path.name}/{qid}")
            seen.add(qid)
            doc_ids = {doc for doc, _ in rank}
            if len(rank) != 100 or len(doc_ids) != 100 or not doc_ids <= corpus:
                raise ValueError(f"Invalid top-100 document IDs in {path.name}/{qid}")
            if task.candidates is not None and doc_ids != set(task.candidates[qid]):
                raise ValueError(f"Wrong reranking candidate set in {path.name}/{qid}")
            if not all(isfinite(value) for _, value in rank) or rank != sorted(rank, key=lambda p: (-p[1], p[0])):
                raise ValueError(f"Invalid scores or rank order in {path.name}/{qid}")
        if seen != task.qrels.keys():
            raise ValueError(f"Missing ranked queries in {path}")
        rank_count += len(seen)

    pair_count = 0
    for path in sorted((run / "raw/sts").glob("*.jsonl.gz")):
        remaining = dict(sts)
        for row in jsonl(path):
            if row["id"] not in remaining or remaining.pop(row["id"]) != row["human"]:
                raise ValueError(f"Unexpected JSTS pair or label in {path.name}/{row['id']}")
            if not -1.000001 <= row["cosine"] <= 1.000001:
                raise ValueError(f"Invalid cosine in {path.name}/{row['id']}")
        if remaining:
            raise ValueError(f"Missing JSTS pairs in {path}")
        pair_count += len(sts)
    return {"relevance_rows": label_count, "rank_rows": rank_count, "sts_rows": pair_count}


def audit_timing(run, work):
    queries, docs = selected(work / "prepared")
    if load(run / "configs/timing_selection.json") != {
        "seed": SEED, "query_ids": [row["id"] for row in queries], "doc_ids": [row["id"] for row in docs],
    }:
        raise ValueError("Timing selection differs from the fixed input sample")
    plans = {(model, device, trial) for model, device in CONDITIONS for trial in range(1, 4)}
    folder = run / "raw/timing"
    if {path.stem for path in folder.glob("*.json")} != {
        f"{model}-{device}-{trial}" for model, device, trial in plans
    }:
        raise ValueError("Timing evidence does not cover the planned trials")
    expected = [("query", batch) for batch in batches(queries, 1)]
    expected += [("document", batch) for batch in batches(docs, 8)]
    successes = requests = 0
    for model, device, trial in sorted(plans):
        label = f"{model}-{device}-{trial}"
        data = load(folder / f"{label}.json")
        if (data["model"], data["device"], data["trial"]) != (model, device, trial):
            raise ValueError(f"Timing identity differs for {label}")
        if data["status"] == "error" and data.get("reason"):
            continue
        if data["status"] != "ok" or data["clock"] != "perf_counter" or not data["command"]:
            raise ValueError(f"Invalid timing configuration or status for {label}")
        if not isfinite(data["ready_s"]) or data["ready_s"] <= 0:
            raise ValueError(f"Invalid startup time for {label}")
        for actual, (group, batch) in zip(data["requests"], expected, strict=True):
            if (actual["group"] != group or actual["ids"] != [row["id"] for row in batch] or
                actual["tokens"] != sum(row["tokens"][model] for row in batch) or
                not isfinite(actual["elapsed_s"]) or actual["elapsed_s"] <= 0):
                raise ValueError(f"Unexpected timing request in {label}")
        samples = data["memory"]
        elapsed = [row["t_s"] for row in samples]
        if len(elapsed) < 2 or elapsed != sorted(elapsed) or any(not isfinite(x) or x < 0 for x in elapsed):
            raise ValueError(f"Invalid sampled memory times for {label}")
        for row in samples:
            if any(type(amount) is not int or amount < 0 for key, amount in row.items() if key.endswith("_bytes")):
                raise ValueError(f"Invalid sampled memory values for {label}")
        successes += 1
        requests += len(data["requests"])
    return {"timing_trials": len(plans), "timing_successes": successes, "timed_requests": requests}


def audit_raw(run, work, scores):
    labels = scores["quality"]
    for variant in (*MODES, "gemma256"):
        if set(labels["retrieval"].get(variant, ())) != TASKS.keys():
            raise ValueError(f"Missing quality tasks for {variant}")
        for task, size in TASKS.items():
            if labels["retrieval"][variant][task]["queries"] != size:
                raise ValueError(f"Wrong evaluation population for {variant}/{task}")
        if labels["jsts"][variant]["pairs"] != 1457:
            raise ValueError(f"Incomplete JSTS: {variant}")
    eligible = {task for task in TASKS if not task.startswith("belebele-") or task.split("-")[1] == task.split("-")[2]}
    if set(labels["retrieval"].get("bm25", ())) != eligible:
        raise ValueError("BM25 same-language rows are incomplete")
    for model, device in CONDITIONS:
        trials = scores["timing"][f"{model}-{device}"]["trials"]
        if sorted(t["trial"] for t in trials) != [1, 2, 3]:
            raise ValueError(f"Missing timing repeats: {model}/{device}")
        if any(t["status"] != "ok" and not t.get("reason") for t in trials):
            raise ValueError(f"Unexplained timing failure: {model}/{device}")
    if not all("median" in scores["timing"][key + "-cpu"] for key in MODES):
        raise ValueError("CPU results are required to compare all four deployments")

    inputs = inspect_prepared(work)
    for group, size in GROUPS.items():
        for variant in MODES:
            vector_file = work / "vectors" / variant / f"{group}.npy"
            reference = load(run / "raw/vectors" / variant / f"{group}.json")
            signature = reference["signature"]
            if (reference["group"] != group or reference["rows"] != size or
                signature["checksum"] != inputs[group]["sha256"] or
                signature["model"] != variant or signature["device"] != MODES[variant] or
                signature["batch"] != 32):
                raise ValueError(f"Collection identity mismatch for {variant}/{group}")
            if vector_file.stat().st_size != reference["bytes"] or digest(vector_file) != reference["sha256"]:
                raise ValueError(f"Vector identity mismatch for {variant}/{group}")
            vectors = np.load(vector_file, mmap_mode="r")
            if vectors.shape != (size, OBSERVED_DIMENSIONS[variant]) or vectors.dtype != np.float32:
                raise ValueError(f"Unexpected vector dimensions or dtype for {variant}/{group}")
    return inputs


def inspect_prepared(work, originals=None):
    if originals is not None and originals.keys() != GROUPS.keys():
        raise ValueError("Prepared and original datasets cover different input groups")
    inputs = {}
    for group, size in GROUPS.items():
        path = work / "prepared" / f"{group}.jsonl.gz"
        ordered = iter(originals[group].items()) if originals is not None else None
        role = "query" if group.endswith(".q") else "doc" if group.endswith(".d") else "sts"
        tokens = defaultdict(int)
        unknown = defaultdict(int)
        maxima = defaultdict(int)
        count = trimmed = 0
        for row in jsonl(path):
            count += 1
            if ordered is not None:
                original = next(ordered, None)
                if original is None:
                    raise ValueError(f"Unexpected prepared row in {group}/{row['id']}")
                original_id, (title, text) = original
                title, text = title.strip(), text.strip()
                if (row["id"] != original_id or not title.startswith(row["title"]) or
                    not text.startswith(row["text"]) or len(title) != row["source_title_chars"] or
                    len(text) != row["source_text_chars"]):
                    raise ValueError(f"Prepared row differs from the original in {group}/{row['id']}")
            if any(row[key].keys() != MODES.keys() for key in ("rendered", "tokens", "unknown")):
                raise ValueError(f"Prepared model coverage differs in {group}/{row['id']}")
            trimmed += (len(row["text"]) < row["source_text_chars"] or
                        len(row["title"]) < row["source_title_chars"])
            for variant in MODES:
                number = row["tokens"][variant]
                unknown_number = row["unknown"][variant]
                if not 0 < number <= MAX_TOKENS or not 0 <= unknown_number <= number:
                    raise ValueError(f"Invalid token count in {group}/{row['id']}/{variant}")
                if row["rendered"][variant] != render_input(variant, role, row["title"], row["text"]):
                    raise ValueError(f"Different model input in {group}/{row['id']}/{variant}")
                unknown[variant] += unknown_number
                tokens[variant] += number
                maxima[variant] = max(maxima[variant], number)
        if count != size or (ordered is not None and next(ordered, None) is not None):
            raise ValueError(f"Invalid prepared row count for {group}")
        inputs[group] = {"sha256": digest(path), "bytes": path.stat().st_size, "count": count,
                         "shortened": trimmed, "max_input_tokens": dict(maxima),
                         "total_input_tokens": dict(tokens), "unknown_tokens": dict(unknown)}
    return inputs


def minilm_parity(run, work):
    result = {"embeddings": {}, "rank_overlap": {}}
    for group in ("faq.q", "jaqket.q", "belebele-ja.q", "belebele-en.q", "belebele-zh.q"):
        vectors = [np.load(work / "vectors" / model / f"{group}.npy").astype(np.float64)
                   for model in ("minilm", "fastembed")]
        magnitudes = [np.linalg.norm(v, axis=1) for v in vectors]
        cosine = np.einsum("ij,ij->i", *vectors) / (magnitudes[0] * magnitudes[1])
        result["embeddings"][group] = {"rows": len(cosine), "minimum": float(cosine.min()),
                                       "median": float(np.median(cosine)),
                                       "p05": float(np.quantile(cosine, .05))}
    for task in TASKS:
        a, b = ({r["id"]: [cid for cid, _ in r["rank"][:10]]
                 for r in jsonl(run / "raw/ranks" / model / f"{task}.jsonl.gz")}
                for model in ("minilm", "fastembed"))
        if a.keys() != b.keys():
            raise ValueError(f"MiniLM ranking IDs differ: {task}")
        result["rank_overlap"][task] = {
            "mean_top10_overlap": float(np.mean([len(set(a[key]) & set(b[key])) / 10 for key in a])),
            "identical_top10_order": sum(a[key] == b[key] for key in a),
            "query_count": len(a),
        }
    return result


def runtime_logs(work):
    result = {}
    files = [*work.glob("quality-*.log"), *(work / "timing-logs").glob("*.log")]
    for path in sorted(files):
        observed = []
        with path.open(encoding="utf-8", errors="replace") as stream:
            for number, line in enumerate(stream):
                if number >= 600:
                    break
                if re.search(r"offload|pooling.type|n_ctx_per_seq|n_ctx_slot|n_slots|n_threads|"
                             r"n_ubatch|n_batch|using device|model loaded", line):
                    observed.append(line.strip())
        result[path.name] = {"sha256": digest(path), "bytes": path.stat().st_size, "observed": observed}
    return result


def render(score):
    q = score["quality"]
    columns = ["faq", "jaqket", "miracl-ja", "miracl-en", "miracl-zh"]
    body = [
        "# tufa15 第9期 埋め込み測定表",
        "",
        "検索・再順位付けはnDCG@10、JSTSはSpearman順位相関。速度は各反復の集計値の中央値。",
        "",
        "| 構成 | 日本語FAQ | JAQKET | JSTS | MIRACL 日 | MIRACL 英 | MIRACL 中 | MIRACL 平均 | Belebele 同言語 | Belebele 言語間 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for variant in (*MODES, "gemma256", "bm25"):
        local = q["retrieval"][variant]
        macro = q["language_macro"][variant]
        scores = [local[k]["ndcg_at_10"] for k in columns]
        scores.insert(2, q["jsts"].get(variant, {}).get("spearman"))
        scores += [macro.get(k) for k in ("miracl", "belebele_same", "belebele_cross")]
        body.append("| " + " | ".join([variant, *("—" if x is None else f"{x:.4f}" for x in scores)]) + " |")
    body += ["", "## Belebeleの9方向", "",
             "| 構成 | 日→日 | 日→英 | 日→中 | 英→日 | 英→英 | 英→中 | 中→日 | 中→英 | 中→中 |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for variant in (*MODES, "gemma256"):
        row = [q["retrieval"][variant][f"belebele-{a}-{b}"]["ndcg_at_10"]
               for a in ("ja", "en", "zh") for b in ("ja", "en", "zh")]
        body.append("| " + " | ".join([variant, *(f"{x:.4f}" for x in row)]) + " |")
    body += ["", "## 応答時間とメモリ", "",
             "| 構成とデバイス | 成功回数 | p50 ms | p95 ms | 文書/秒 | プロセスRSS MiB | 専用VRAM増分 MiB |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    keys = ("single_p50_ms", "single_p95_ms", "documents_s", "peak_process_rss_mib", "peak_gpu_delta_mib")
    for condition, row in score["timing"].items():
        n = sum(r["status"] == "ok" for r in row["trials"])
        body.append("| " + " | ".join([condition, str(n), *(
            f"{row['median'][k]:.2f}" if n else "—" for k in keys)]) + " |")
    failures = [(condition, trial) for condition, row in score["timing"].items()
                for trial in row["trials"] if trial["status"] != "ok"]
    if failures:
        body += ["", "### 測定できなかった条件", ""]
        body += [f"- {condition}の反復{trial['trial']}。{trial['reason']}" for condition, trial in failures]
    body += ["", "プロセスRSSは計測対象とその子プロセスのworking setの合計。専用VRAMはGPU全体の起動前からの増分。"
             "どちらも各反復で100 ms間隔のサンプルから最大値を取り、表はその中央値。", ""]
    return "\n".join(body)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--inputs-only", action="store_true",
                   help="verify prepared rows against the pinned dataset files before the final audit")
    p.add_argument("--data", type=Path, help="pinned dataset cache, defaults to WORK/data")
    args = p.parse_args()
    validate_run(args.run)
    input_manifest = args.run / "configs/prepared_inputs.json"
    if args.inputs_only:
        groups, _, _ = read_tasks(args.data or args.work / "data")
        inputs = inspect_prepared(args.work, groups)
        if input_manifest.is_file() and load(input_manifest) != inputs:
            raise ValueError("Prepared files differ from the input manifest")
        if not input_manifest.is_file():
            save(input_manifest, inputs)
        print(f"Verified {sum(item['count'] for item in inputs.values())} prepared rows against the pinned originals")
        return
    score = {"quality": summarize_quality(args.run), "timing": summarize_timing(args.run)}
    if json.dumps(score, sort_keys=True) != json.dumps(load(args.run / "summaries/aggregate.json"), sort_keys=True):
        raise ValueError("Regenerated tables differ from the saved aggregate")
    inputs = audit_raw(args.run, args.work, score)
    ranks_checked = audit_source_scores(args.run, *read_tasks(args.data or args.work / "data"))
    timing_checked = audit_timing(args.run, args.work)
    if input_manifest.is_file() and load(input_manifest) != inputs:
        raise ValueError("Prepared files differ from the input manifest")
    if not input_manifest.is_file():
        save(input_manifest, inputs)
    save(args.run / "summaries/minilm_parity.json", minilm_parity(args.run, args.work))
    save(args.run / "configs/runtime_logs.json", runtime_logs(args.work))
    (args.run / "summaries/tables.md").write_text(render(score), encoding="utf-8")
    print("Reaggregated the raw results and verified the full input and ranking matrix")
    print(json.dumps({**ranks_checked, **timing_checked}))


if __name__ == "__main__":
    main()
