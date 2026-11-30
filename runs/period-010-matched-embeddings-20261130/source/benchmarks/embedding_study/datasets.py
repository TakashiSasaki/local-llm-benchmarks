"""Load and validate fixed benchmark inputs and prepare shared truncated text."""
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
import gzip
import hashlib
import io
import json

import pyarrow.parquet as pq

from assets import ASSETS, LANGS, model_location
from tokenization import LlamaVocabulary, common_input, wordpiece

TEST = "test-00000-of-00001.parquet"
DEV = "dev-00000-of-00001.parquet"


@dataclass
class Task:
    id: str
    queries: str
    corpus: str
    qrels: dict
    candidates: dict | None = None
    clusters: dict | None = None


def source(cache, asset):
    return cache / asset / ASSETS[asset][1]


def rows(path):
    for batch in pq.ParquetFile(path).iter_batches(batch_size=512):
        yield from batch.to_pylist()


def inputs(rows, key, field):
    result = {}
    for row in rows:
        ident = row[key]
        if ident in result:
            raise ValueError(f"Duplicate item: {ident}")
        result[ident] = row.get("title") or "", row[field]
    return result


def labels(rows):
    qrels = defaultdict(dict)
    for row in rows:
        qid, cid, rating = row["query-id"], row["corpus-id"], row["score"]
        if cid in qrels[qid]:
            raise ValueError(f"Duplicate qrel: {qid}/{cid}")
        qrels[qid][cid] = rating
    return dict(qrels)


def read_tasks(cache):
    groups = {}
    tasks = []
    faq = source(cache, "faq")
    groups["faq.q"] = inputs(rows(faq / "queries" / TEST), "_id", "text")
    groups["faq.d"] = inputs(rows(faq / "corpus" / TEST), "_id", "text")
    tasks.append(Task("faq", "faq.q", "faq.d", labels(rows(faq / "qrels" / TEST))))
    jmteb = source(cache, "jmteb") / "data"
    groups["jaqket.d"] = inputs(rows(jmteb / "jaqket-corpus/corpus.parquet"), "docid", "text")
    jq = list(rows(jmteb / "jaqket-query/test.parquet"))
    groups["jaqket.q"] = inputs(jq, "qid", "query")
    tasks.append(Task("jaqket", "jaqket.q", "jaqket.d",
                      {row["qid"]: dict.fromkeys(row["relevant_docs"], 1) for row in jq}))
    sts = list(rows(jmteb / "jsts/test.parquet"))
    groups["jsts.a"] = inputs(sts, "sentence_pair_id", "sentence1")
    groups["jsts.b"] = inputs(sts, "sentence_pair_id", "sentence2")

    miracl = source(cache, "miracl")
    for lang in LANGS:
        name = f"miracl-{lang}"
        groups[name + ".q"] = inputs(rows(miracl / f"{lang}-queries" / DEV), "_id", "text")
        groups[name + ".d"] = inputs(rows(miracl / f"{lang}-corpus" / DEV), "_id", "text")
        relevant = labels(rows(miracl / f"{lang}-qrels" / DEV))
        candidates = {row["query-id"]: row["corpus-ids"] for row in rows(miracl / f"{lang}-top_ranked" / DEV)}
        if set(candidates) != set(relevant) or any(
            len(candidate) != 100 or set(candidate) != set(relevant[qid])
            for qid, candidate in candidates.items()
        ):
            raise ValueError(f"MIRACL labels do not cover the fixed candidate set for {lang}")
        tasks.append(Task(name, name + ".q", name + ".d", relevant, candidates))

    passage_links = None
    for lang, locale in LANGS.items():
        queries, passages, links = {}, {}, {}
        path = source(cache, "belebele") / f"data/{locale}.jsonl"
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                row = json.loads(line)
                link = row["link"]
                qid = json.dumps([link, row["question_number"]], ensure_ascii=False, separators=(",", ":"))
                doc = "", row["flores_passage"]
                if qid in queries or (link in passages and passages[link] != doc):
                    raise ValueError(f"Duplicate or ambiguous parallel ID: {locale}/{qid}")
                queries[qid] = "", row["question"]
                passages[link] = doc
                links[qid] = link
        if passage_links is None:
            passage_links = links
        if links != passage_links or len(links) != 900 or len(passages) != 488:
            raise ValueError(f"Belebele alignment does not match the preregistered split: {locale}")
        groups[f"belebele-{lang}.q"] = queries
        groups[f"belebele-{lang}.d"] = passages
    qrels = {qid: {cid: 1} for qid, cid in passage_links.items()}
    for query_lang in LANGS:
        for doc_lang in LANGS:
            tasks.append(Task(f"belebele-{query_lang}-{doc_lang}", f"belebele-{query_lang}.q",
                              f"belebele-{doc_lang}.d", qrels, clusters=passage_links))

    for task in tasks:
        if not groups[task.queries].keys() == task.qrels.keys():
            raise ValueError(f"Query/qrel ID mismatch: {task.id}")
        corpus = groups[task.corpus]
        for qid, rels in task.qrels.items():
            if not all(cid in corpus for cid in rels):
                raise ValueError(f"Empty or missing relevance IDs: {task.id}/{qid}")
            if task.candidates is None and not any(level > 0 for level in rels.values()):
                raise ValueError(f"No positive qrels for an open retrieval question: {task.id}/{qid}")
    counts = {key: len(group) for key, group in groups.items()}
    expected = {"faq.q": 2048, "faq.d": 22794, "jaqket.q": 997, "jaqket.d": 65802,
                "jsts.a": 1457, "jsts.b": 1457, "miracl-en.q": 787,
                "miracl-ja.q": 797, "miracl-zh.q": 391}
    if any(counts[key] != count for key, count in expected.items()):
        raise ValueError(f"Pinned input count mismatch: {counts}")
    return groups, tasks, {row["sentence_pair_id"]: row["label"] for row in sts}


def jsonl(path):
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            yield json.loads(line)


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 << 20), b""):
            checksum.update(block)
    return checksum.hexdigest()


def prepare(args, groups, out):
    out.mkdir(parents=True, exist_ok=True)
    vocab = LlamaVocabulary(args.runtime)
    try:
        tokenizers = {key: vocab.tokenizer(args.models / ASSETS[key][2][0]) for key in ("minicpm", "gemma")}
        tokenizers.update({key: wordpiece(model_location(key, args.models, args.minilm))
                           for key in ("minilm", "fastembed")})
        trim = lru_cache(maxsize=16384)(lambda role, title, text: common_input(tokenizers, role, title, text))
        for name, group in groups.items():
            path = out / f"{name}.jsonl.gz"
            if path.is_file():
                # New prep directories are keyed by the source, asset and runtime hashes.
                continue
            part = path.with_suffix(".partial")
            role = "query" if name.endswith(".q") else "doc" if name.endswith(".d") else "sts"
            with part.open("wb") as binary, gzip.GzipFile(filename="", mode="wb", fileobj=binary,
                                                          mtime=0, compresslevel=3) as zipped:
                with io.TextIOWrapper(zipped, encoding="utf-8", newline="\n") as output:
                    for index, (ident, (title, text)) in enumerate(group.items(), 1):
                        rendered = trim(role, title, text)
                        output.write(json.dumps({"id": ident, **rendered}, ensure_ascii=False, separators=(",", ":")) + "\n")
                        if index % 5000 == 0:
                            print(f"Prepared {name}: {index}/{len(group)}", flush=True)
            part.replace(path)
            print(f"Prepared {name}: {len(group)}", flush=True)
    finally:
        vocab.close()
