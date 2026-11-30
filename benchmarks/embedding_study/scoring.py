"""Exact search, reproducible raw ranks, and paired inference for period-009."""
import argparse
from collections import defaultdict
import gzip
import io
from itertools import combinations
import json
from pathlib import Path
import unicodedata

import numpy as np
from scipy.stats import rankdata, spearmanr
from sklearn.feature_extraction.text import CountVectorizer
from threadpoolctl import threadpool_limits

from collect import CONDITIONS, MODES, SEED
from datasets import digest, jsonl, read_tasks
from local_llm_benchmarks.study import load, save

TOP = 100
DISCOUNT = 1.0 / np.log2(np.arange(2, 12))
API_MODELS = ("text-embedding-3-small", "text-embedding-3-large")


def writer(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".partial")
    with temporary.open("wb") as binary, gzip.GzipFile(mode="wb", fileobj=binary, mtime=0,
                                                       filename="", compresslevel=6) as compressed:
        with io.TextIOWrapper(compressed, encoding="utf-8", newline="\n") as output:
            for row in records:
                output.write(json.dumps(row, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")
    temporary.replace(path)


def vector_set(folder, group, truncate=None):
    original = np.load(folder / f"{group}.npy", mmap_mode="r")
    view = original[:, :truncate]
    magnitude = np.linalg.norm(view, axis=1, keepdims=True)
    if not np.isfinite(magnitude).all() or (magnitude <= 0).any():
        raise ValueError(f"Invalid vector norm: {folder.name}/{group}")
    return view / magnitude


def top_indices(score, limit):
    if len(score) > limit:
        cutoff = np.partition(score, -limit)[-limit]
        higher = np.flatnonzero(score > cutoff)
        tied = np.flatnonzero(score == cutoff)[:limit - len(higher)]
        indices = np.concatenate((higher, tied))
    else:
        indices = np.arange(len(score))
    return indices[np.lexsort((indices, -score[indices]))]


def score_rows(task, qids, docids, score_block, candidate_scores=None):
    index = {value: i for i, value in enumerate(docids)}
    if task.candidates is not None:
        for q, qid in enumerate(qids):
            names = sorted(task.candidates[qid])
            selection = [index[doc] for doc in names]
            scores = candidate_scores(q, selection) if candidate_scores else score_block(q, q + 1)[0, selection]
            yield {"id": qid, "rank": [[names[i], float(scores[i])] for i in top_indices(scores, TOP)]}
        return
    order = np.asarray(sorted(range(len(docids)), key=docids.__getitem__))
    for begin in range(0, len(qids), 32):
        matrix = score_block(begin, min(begin + 32, len(qids)))
        for qid, values in zip(qids[begin:begin + len(matrix)], matrix):
            ordered = values[order]
            best = top_indices(ordered, TOP)
            yield {"id": qid, "rank": [[docids[order[i]], float(ordered[i])] for i in best]}


def bigrams(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return [text[i:i + 2] for i in range(len(text) - 1)]


def lexical(prep, task):
    docs = ["\n".join((r["title"], r["text"])) if r["title"] else r["text"]
            for r in jsonl(prep / f"{task.corpus}.jsonl.gz")]
    queries = [r["text"] for r in jsonl(prep / f"{task.queries}.jsonl.gz")]
    vectorizer = CountVectorizer(analyzer=bigrams, dtype=np.float32)
    dfm = vectorizer.fit_transform(docs)
    query = vectorizer.transform(queries)
    query.data[:] = 1
    lengths = np.ravel(dfm.sum(axis=1))
    idf = np.log1p((len(docs) - dfm.getnnz(axis=0) + 0.5) / (dfm.getnnz(axis=0) + 0.5))
    coo = dfm.tocoo()
    norm = 1.2 * (0.25 + 0.75 * lengths / lengths.mean())
    coo.data = (2.2 * coo.data * idf[coo.col] / (coo.data + norm[coo.row])).astype(np.float32)
    doc = coo.tocsr()
    return (
        lambda begin, end: (query[begin:end] @ doc.T).toarray(),
        lambda q, indices: (query[q] @ doc[indices].T).toarray()[0],
    )


def ranks(args):
    groups, tasks, sts = read_tasks(args.data)
    labels_file = args.run / "raw/relevance.jsonl.gz"
    writer(labels_file, ({"task": task.id, "id": qid, "cluster": (task.clusters or {}).get(qid),
                          "positive": {d: v for d, v in rel.items() if v > 0}}
                         for task in tasks for qid, rel in sorted(task.qrels.items())))
    for variant in args.variants:
        folder = args.work / "vectors" / ("gemma" if variant == "gemma256" else variant)
        dims = 256 if variant == "gemma256" else None
        for task in tasks:
            out = args.run / "raw/ranks" / variant / (task.id + ".jsonl.gz")
            if out.is_file():
                continue
            if variant == "bm25":
                if task.clusters is not None and task.queries.removesuffix(".q") != task.corpus.removesuffix(".d"):
                    continue
                matrix, part = lexical(args.work / "prepared", task)
            else:
                data_files = [folder / f"{name}.npy" for name in (task.queries, task.corpus)]
                if not all(p.is_file() for p in data_files):
                    continue
                qvec, dvec = (vector_set(folder, name, dims) for name in (task.queries, task.corpus))
                matrix = lambda begin, end: qvec[begin:end] @ dvec.T
                part = lambda q, indices: dvec[indices] @ qvec[q]
            writer(out, score_rows(task, list(groups[task.queries]), list(groups[task.corpus]), matrix, part))
            print(f"Ranked {variant}/{task.id}", flush=True)
        sts_path = args.run / "raw/sts" / (variant + ".jsonl.gz")
        if not sts_path.exists() and all((folder / f"jsts.{side}.npy").is_file() for side in "ab"):
            a, b = (vector_set(folder, f"jsts.{side}", dims) for side in "ab")
            scores = np.einsum("ij,ij->i", a, b)
            writer(sts_path, ({"id": qid, "human": sts[qid], "cosine": float(s)}
                              for qid, s in zip(groups["jsts.a"], scores, strict=True)))


def query_metrics(order, qrels):
    if not qrels:
        return np.zeros(6)
    gain = np.array([qrels.get(cid, 0) for cid, _ in order])
    hit = gain > 0
    ideal = sorted(qrels.values(), reverse=True)[:10]
    ndcg = (gain[:10] @ DISCOUNT[:len(gain[:10])]) / (ideal @ DISCOUNT[:len(ideal)])
    rr = 1 / (np.flatnonzero(hit[:10])[0] + 1) if hit[:10].any() else 0
    ap = ((np.cumsum(hit[:10]) / np.arange(1, len(hit[:10]) + 1)) @ hit[:10]) / min(len(qrels), 10)
    return np.asarray([ndcg, hit[:5].sum() / len(qrels), hit[:20].sum() / len(qrels),
                       rr, ap, hit.sum() / len(qrels)])


def intervals(values, clusters=None, seed=SEED):
    rng = np.random.default_rng(seed)
    if clusters is None:
        groups = np.arange(len(values))
    else:
        _, groups = np.unique(clusters, return_inverse=True)
    total = np.bincount(groups, weights=values)
    sizes = np.bincount(groups)
    sampled = []
    for _ in range(20):
        ix = rng.integers(0, len(sizes), size=(500, len(sizes)))
        sampled.extend(total[ix].sum(axis=1) / sizes[ix].sum(axis=1))
    return np.asarray(sampled)


def sts_intervals(a, b, human):
    rng = np.random.default_rng(SEED)
    values = []
    for _ in range(100):
        sample = rng.integers(0, len(human), (100, len(human)))
        scores = [rankdata(data[sample], axis=1) for data in (a, b, human)]
        centered = [s - s.mean(axis=1, keepdims=True) for s in scores]
        norm = [s / np.linalg.norm(s, axis=1, keepdims=True) for s in centered]
        values.extend(np.einsum("ij,ij->i", norm[0] - norm[1], norm[2]))
    return np.asarray(values)


def ci(values):
    return np.quantile(values, [.025, .975]).tolist()


def summarize_quality(run):
    metric_names = ("ndcg_at_10", "recall_at_5", "recall_at_20", "mrr_at_10", "map_at_10", "recall_at_100")
    relevance = defaultdict(dict)
    for line in jsonl(run / "raw/relevance.jsonl.gz"):
        relevance[line["task"]][line["id"]] = line
    scores, differences, macro = {}, {}, {}
    measured = defaultdict(dict)
    for path in sorted((run / "raw/ranks").glob("*/*.jsonl.gz")):
        variant = path.parent.name
        task = path.name.removesuffix(".jsonl.gz")
        rels = relevance[task]
        ranks_by_id = {p["id"]: p["rank"] for p in jsonl(path)}
        if rels.keys() != ranks_by_id.keys():
            raise ValueError(f"Missing ranks for {variant}/{task}")
        ranked = np.asarray([query_metrics(ranks_by_id[qid], info["positive"]) for qid, info in rels.items()])
        clusters = [item["cluster"] for item in rels.values()]
        scores.setdefault(variant, {})[task] = {
            **dict(zip(metric_names, ranked.mean(axis=0))),
            "queries": len(rels), "candidate_sets_without_positives": sum(not x["positive"] for x in rels.values()),
            "ndcg_at_10_ci95": ci(intervals(ranked[:, 0], clusters if clusters[0] is not None else None)),
            "top10_with_tied_scores": sum(len({s for _, s in rank[:10]}) < min(10, len(rank)) for rank in ranks_by_id.values()),
        }
        measured[task][variant] = ranked[:, 0]
    for task, outcomes in measured.items():
        clusters = [item["cluster"] for item in relevance[task].values()]
        differences[task] = {}
        for a, b in combinations(sorted(outcomes), 2):
            delta = outcomes[a] - outcomes[b]
            differences[task][a + "-" + b] = {"delta": float(delta.mean()),
                                             "ci95": ci(intervals(delta, clusters if clusters[0] is not None else None))}
    grouped_tasks = {
        "miracl": [f"miracl-{lang}" for lang in ("ja", "en", "zh")],
        "belebele_same": [f"belebele-{lang}-{lang}" for lang in ("ja", "en", "zh")],
        "belebele_cross": [f"belebele-{q}-{d}" for q in ("ja", "en", "zh")
                           for d in ("ja", "en", "zh") if q != d],
    }
    macro_differences = {}
    for group, tasks in grouped_tasks.items():
        variants = set.intersection(*(set(measured[k]) for k in tasks))
        for a, b in combinations(sorted(variants), 2):
            deltas = [measured[k][a] - measured[k][b] for k in tasks]
            if group == "miracl":
                sample = np.mean([intervals(delta, seed=SEED + index)
                                  for index, delta in enumerate(deltas)], axis=0)
            else:
                cluster = [r["cluster"] for r in relevance[tasks[0]].values()]
                if any(list(relevance[k]) != list(relevance[tasks[0]]) for k in tasks):
                    raise ValueError(f"Unpaired language IDs: {group}")
                sample = intervals(np.mean(deltas, axis=0), cluster)
            macro_differences.setdefault(group, {})[a + "-" + b] = {
                "delta": float(np.mean([delta.mean() for delta in deltas])),
                "ci95": ci(sample),
            }
    for variant, tables in scores.items():
        language_groups = {
            "miracl": [k for k in tables if k.startswith("miracl-")],
            "belebele_same": [k for k in tables if k.startswith("belebele-") and k.split("-")[1] == k.split("-")[2]],
            "belebele_cross": [k for k in tables if k.startswith("belebele-") and k.split("-")[1] != k.split("-")[2]],
        }
        macro[variant] = {name: float(np.mean([tables[k]["ndcg_at_10"] for k in keys]))
                          for name, keys in language_groups.items() if len(keys) == (6 if name.endswith("cross") else 3)}
        cross = {}
        for task in language_groups["belebele_cross"]:
            _, source, target = task.split("-")
            mono = f"belebele-{target}-{target}"
            if mono not in tables:
                continue
            delta = measured[task][variant] - measured[mono][variant]
            clusters = [r["cluster"] for r in relevance[task].values()]
            cross[f"{source}-{target}_vs_{target}-{target}"] = {"delta": float(delta.mean()),
                                                                "ci95": ci(intervals(delta, clusters))}
        if cross:
            macro[variant]["paired_cross_differences"] = cross
    sts_results, sts_data, sts_diff = {}, {}, {}
    for path in sorted((run / "raw/sts").glob("*.jsonl.gz")):
        variant = path.name.removesuffix(".jsonl.gz")
        data = sorted(jsonl(path), key=lambda x: x["id"])
        model = np.asarray([r["cosine"] for r in data])
        human = np.asarray([r["human"] for r in data])
        sts_results[variant] = {"spearman": float(spearmanr(model, human).statistic), "pairs": len(data),
                                "tied_scores": len(data) - len(np.unique(model))}
        sts_data[variant] = (model, human)
    for a, b in combinations(sorted(sts_data), 2):
        predictor, human = sts_data[a]
        other, labels = sts_data[b]
        if not np.array_equal(human, labels):
            raise ValueError("Mismatched human labels")
        sts_diff[a + "-" + b] = {"delta": sts_results[a]["spearman"] - sts_results[b]["spearman"],
                                "ci95": ci(sts_intervals(predictor, other, human))}
    return {"retrieval": scores, "retrieval_differences": differences, "language_macro": macro,
            "language_macro_differences": macro_differences,
            "jsts": sts_results, "jsts_differences": sts_diff}


def summarize_timing(run):
    observations = defaultdict(list)
    selection_file = run / "configs/timing_selection.json"
    selection = load(selection_file) if selection_file.exists() else None
    for file in sorted((run / "raw/timing").glob("*.json")):
        raw = load(file)
        summary = {"trial": raw["trial"], "status": raw["status"]}
        observations[(raw["model"], raw["device"])].append(summary)
        if raw["status"] != "ok":
            summary["reason"] = raw["reason"]
            continue
        single = [r for r in raw["requests"] if r["group"] == "query"]
        doc = [r for r in raw["requests"] if r["group"] == "document"]
        if len(single) != 128 or len(doc) != 32 or any(len(r["ids"]) != 8 for r in doc):
            raise ValueError(f"Incomplete timing rows: {file.name}")
        for group, key in ((single, "query_ids"), (doc, "doc_ids")):
            if selection is None or [ident for r in group for ident in r["ids"]] != selection[key]:
                raise ValueError(f"Timing inputs changed: {file.name}/{key}")
        samples = raw["memory"]
        if len(samples) < 2:
            raise ValueError(f"Missing sampled memory: {file.name}")
        p50, p95 = 1000 * np.quantile([r["elapsed_s"] for r in single], [0.5, 0.95])
        summary.update({
            "single_p50_ms": p50, "single_p95_ms": p95,
            "documents_s": 256 / sum(r["elapsed_s"] for r in doc),
            "document_tokens_s": sum(r["tokens"] for r in doc) / sum(r["elapsed_s"] for r in doc),
        })
        if raw["device"] == "api":
            summary.update({
                "peak_client_rss_mib": max(r["client_rss_bytes"] for r in samples) / 2**20,
                "measured_request_retries": sum(r["request_attempts"] - 1 for r in single + doc),
            })
        else:
            summary.update({
                "startup_s": raw["ready_s"],
                "peak_gpu_mib": max(r["gpu_used_bytes"] for r in samples) / 2**20,
                "peak_gpu_delta_mib": (max(r["gpu_used_bytes"] for r in samples) - samples[0]["gpu_used_bytes"]) / 2**20,
                "peak_process_rss_mib": max(r["process_tree_rss_bytes"] for r in samples) / 2**20,
                "peak_process_private_mib": max(r["process_tree_private_bytes"] for r in samples) / 2**20,
                "min_available_ram_mib": min(r["ram_available_bytes"] for r in samples) / 2**20,
            })
    result = {}
    conditions = [*CONDITIONS, *((name, "api") for name in API_MODELS if (name, "api") in observations)]
    for key in conditions:
        all_trials = observations[key]
        row = {"trials": all_trials}
        valid = [v for v in all_trials if v["status"] == "ok"]
        if valid:
            row["median"] = {k: float(np.median([r[k] for r in valid]))
                             for k in sorted(valid[0].keys() - {"status", "trial"})}
        result["-".join(key)] = row
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("rank", "aggregate", "all"))
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--data", type=Path)
    parser.add_argument("--variants", nargs="+", choices=(*MODES, "gemma256", "bm25", *API_MODELS),
                        default=[*MODES, "gemma256", "bm25"])
    args = parser.parse_args()
    with threadpool_limits(limits=8):
        if args.stage in ("rank", "all"):
            ranks(args)
        if args.stage in ("aggregate", "all"):
            result = {"quality": summarize_quality(args.run), "timing": summarize_timing(args.run)}
            save(args.run / "summaries/aggregate.json", result)


if __name__ == "__main__":
    main()
