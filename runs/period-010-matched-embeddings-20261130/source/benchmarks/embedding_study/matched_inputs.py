"""Derive shared local comparison inputs from the immutable period-009 receipts."""
import argparse
import gzip
import io
import json
from pathlib import Path

import tiktoken

from assets import ASSETS, model_location
from datasets import digest, jsonl
from collect import load, save
from tokenization import MAX_TOKENS, MODELS, LlamaVocabulary, render, wordpiece


def adjust(title, body, role, tokens, encoding, local):
    original = render("minilm", role, title, body)
    end = encoding.decode(tokens[:MAX_TOKENS], errors="ignore").rstrip()
    if not original.startswith(end):
        raise ValueError("Tokenizer boundary is not a prefix of the source")
    if title and role == "doc":
        title, body = (title, end[len(title) + 1:]) if len(end) > len(title) else (end, "")
    else:
        body = end
    while title or body:
        rendered = {model: render(model, role, title, body) for model in MODELS}
        encoded = {model: local[model][0](value) for model, value in rendered.items()}
        external_length = len(encoding.encode_ordinary(rendered["minilm"]))
        if 0 < external_length <= MAX_TOKENS and all(0 < len(ids) <= MAX_TOKENS for ids in encoded.values()):
            return {
                "title": title, "text": body, "rendered": rendered,
                "tokens": {model: len(ids) for model, ids in encoded.items()},
                "unknown": {model: ids.count(local[model][1]) for model, ids in encoded.items()},
            }, external_length
        if body:
            body = body[:-1].rstrip()
        else:
            title = title[:-1].rstrip()
    raise ValueError(f"No nonempty common input for {role}")


def prepare_group(source, output, expected, encoding, local, distinct):
    if digest(source) != expected["sha256"]:
        raise ValueError(f"Changed baseline preparation: {source.name}")
    name = source.name.removesuffix(".jsonl.gz")
    role = "query" if name.endswith(".q") else "doc" if name.endswith(".d") else "sts"
    partial = output.with_suffix(".tmp")
    counts = {"rows": 0, "source_over_cap": 0, "matched_tokens": 0, "max_matched_tokens": 0}
    with partial.open("wb") as file, gzip.GzipFile(mode="wb", fileobj=file, filename="", mtime=0, compresslevel=3) as stream:
        with io.TextIOWrapper(stream, encoding="utf-8", newline="\n") as writer:
            for row in jsonl(source):
                tokens = encoding.encode_ordinary(row["rendered"]["minilm"])
                length = len(tokens)
                counts["rows"] += 1
                if length > MAX_TOKENS:
                    counts["source_over_cap"] += 1
                    update, length = local_adjustment(role, row, tokens, encoding, local)
                    row.update(update)
                if not 0 < length <= MAX_TOKENS or not all(0 < n <= MAX_TOKENS for n in row["tokens"].values()):
                    raise ValueError(f"Invalid matched tokens: {name}/{row['id']}")
                counts["matched_tokens"] += length
                counts["max_matched_tokens"] = max(counts["max_matched_tokens"], length)
                distinct[row["rendered"]["minilm"]] = length
                row["matched_cl100k_tokens"] = length
                writer.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    if counts["rows"] != expected["count"]:
        raise ValueError(f"Changed baseline row population: {name}")
    partial.replace(output)
    return {**counts, "baseline_sha256": expected["sha256"], "matched_sha256": digest(output)}


def local_adjustment(role, row, tokens, encoding, local):
    title, body = row["title"], row["text"]
    adjusted, length = adjust(title, body, role, tokens, encoding, local)
    if not title.startswith(adjusted["title"]) or not body.startswith(adjusted["text"]):
        raise ValueError(f"Input is outside its original text range: {row['id']}")
    return adjusted, length


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("baseline-prepared", "baseline-receipt", "prepared", "receipt", "runtime", "models", "minilm"):
        parser.add_argument("--" + field, type=Path, required=True)
    args = parser.parse_args()
    if args.prepared.resolve() == args.baseline_prepared.resolve():
        raise ValueError("Matched preparation needs a separate output directory")
    baseline = load(args.baseline_receipt)
    encoder = tiktoken.get_encoding("cl100k_base")
    vocab = LlamaVocabulary(args.runtime.resolve())
    args.prepared.mkdir(parents=True, exist_ok=True)
    distinct = {}
    try:
        local = {
            model: vocab.tokenizer(args.models / ASSETS[model][2][0]) for model in ("minicpm", "gemma")
        }
        local.update({model: wordpiece(model_location(model, args.models, args.minilm))
                      for model in ("minilm", "fastembed")})
        groups = {}
        for name, expected in sorted(baseline.items()):
            filename = name + ".jsonl.gz"
            groups[name] = prepare_group(args.baseline_prepared / filename, args.prepared / filename,
                                         expected, encoder, local, distinct)
            print(name, groups[name], flush=True)
    finally:
        vocab.close()
    receipt = {
        "baseline_receipt_sha256": digest(args.baseline_receipt),
        "tokenizer": {"name": encoder.name, "tiktoken_version": tiktoken.__version__},
        "cap": MAX_TOKENS, "groups": groups,
        "rows": sum(row["rows"] for row in groups.values()),
        "rows_requiring_shortening": sum(row["source_over_cap"] for row in groups.values()),
        "unique_texts": len(distinct), "unique_cl100k_tokens": sum(distinct.values()),
    }
    save(args.receipt, receipt)
    print(json.dumps({key: value for key, value in receipt.items() if key != "groups"}))


if __name__ == "__main__":
    main()
