"""Collect period-010 matched embeddings using Batch quality and synchronous timing."""

import argparse
import base64
from collections import Counter
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
from time import perf_counter, sleep

import numpy as np
import psutil
import requests
import tiktoken


MODELS = {"text-embedding-3-small": 1536, "text-embedding-3-large": 3072}
API = "https://api.openai.com/v1"
TERMINAL = {"completed", "failed", "expired", "cancelled"}
REQUEST_SIZE = 64
SHARD_SIZE = 25000
PILOT_SIZE = 32
MAX_ACTIVE_TOKENS = 18_000_000
MAX_FILE_BYTES = 200_000_000


def utc():
    return datetime.now(timezone.utc).isoformat()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def load(path):
    return json.loads(path.read_bytes())


def save(path, item):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".partial")
    temp.write_bytes((json.dumps(item, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode())
    temp.replace(path)


def rows(path):
    with gzip.open(path, "rt", encoding="utf-8") as source:
        yield from map(json.loads, source)


def append(path, row):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as out:
        out.write(encode(row) + "\n")


def session(key_path):
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        match = re.search(r'^OPENAI_API_KEY\s*=\s*["\']?(sk-[A-Za-z0-9_-]{20,})["\']?\s*$',
                          key_path.read_text(encoding="utf-8"), re.MULTILINE)
        if not match:
            raise ValueError("OPENAI_API_KEY is missing from the authorized file")
        key = match[1]
    client = requests.Session()
    client.headers.update({"Authorization": "Bearer " + key})
    return client


def error_code(response):
    try:
        return response.json().get("error", {}).get("code")
    except (ValueError, AttributeError):
        return None


def status_error(response):
    code = error_code(response)
    raise RuntimeError(f"OpenAI HTTP {response.status_code}, code={code!r}")


def checked_get(client, path, **options):
    for attempt in range(5):
        try:
            result = client.get(API + path, timeout=(30, 120), **options)
            if result.ok:
                return result
            if result.status_code not in (408, 429, 500, 502, 503, 504):
                status_error(result)
        except requests.exceptions.RequestException:
            if attempt == 4:
                raise
        sleep(min(30, 2 ** attempt))
    status_error(result)


def embedding_body(model, inputs):
    return {"model": model, "input": inputs, "encoding_format": "base64"}


def decode_response(model, body, count):
    if body.get("model") != model or len(body["data"]) != count:
        raise ValueError("Embedding response model or count does not match the request")
    output = np.empty((count, MODELS[model]), dtype=np.float32)
    seen = set()
    for item in body["data"]:
        index = item["index"]
        if type(index) is not int or not 0 <= index < count or index in seen:
            raise ValueError("Invalid or duplicate embedding index")
        seen.add(index)
        value = np.frombuffer(base64.b64decode(item["embedding"], validate=True), dtype="<f4")
        if value.size != MODELS[model] or not np.isfinite(value).all() or not value.any():
            raise ValueError("Invalid embedding dimension or value")
        output[index] = value
    usage = body["usage"]
    if type(usage["prompt_tokens"]) is not int or usage["prompt_tokens"] != usage["total_tokens"]:
        raise ValueError("Malformed embedding usage")
    return output, usage["prompt_tokens"]


def prepare(args):
    receipt_path = args.run / "configs/matched-inputs.json"
    receipt = load(receipt_path)
    audit = load(args.run / "configs/openai-quality-input-accounting.json")
    if audit["matched_inputs_receipt_sha256"] != file_sha(receipt_path):
        raise ValueError("Frozen matched input receipt changed")
    if receipt["tokenizer"]["tiktoken_version"] != tiktoken.__version__:
        raise ValueError("Pinned tokenizer version is required")
    encoder = tiktoken.get_encoding(receipt["tokenizer"]["name"])
    texts, groups = {}, {}
    for group, expected in receipt["groups"].items():
        source = args.work / "prepared" / f"{group}.jsonl.gz"
        if file_sha(source) != expected["matched_sha256"]:
            raise ValueError(f"Matched source changed: {group}")
        ordered = []
        fingerprint = hashlib.sha256()
        for row in rows(source):
            text = row["rendered"]["minilm"]
            digest = sha(text.encode("utf-8"))
            if digest not in texts:
                length = len(encoder.encode_ordinary(text))
                if not 1 <= length <= receipt["cap"]:
                    raise ValueError(f"Invalid shared input length in {group}")
                texts[digest] = (text, length)
            ordered.append(digest)
            fingerprint.update((json.dumps([row["id"], digest], separators=(",", ":")) + "\n").encode("ascii"))
        if (len(ordered) != expected["rows"] or
            fingerprint.hexdigest() != audit["groups"][group]["id_to_text_sha256"]):
            raise ValueError(f"Prepared ID mapping changed: {group}")
        groups[group] = ordered
    ordered_hashes = sorted(texts)
    if (len(ordered_hashes) != audit["distinct_input_hashes"] or
        sha(b"".join(map(bytes.fromhex, ordered_hashes))) != audit["distinct_input_sha256"] or
        sum(length for _, length in texts.values()) != audit["distinct_input_tokens"]):
        raise ValueError("Deduplicated input differs from the frozen receipt")
    positions = {digest: i for i, digest in enumerate(ordered_hashes)}
    for group, ordered in groups.items():
        path = args.cloud / "index" / f"{group}.npy"
        path.parent.mkdir(parents=True, exist_ok=True)
        np.save(path, np.asarray([positions[h] for h in ordered], dtype=np.int32))
    cuts = [0, *range(PILOT_SIZE, len(positions), SHARD_SIZE), len(positions)]
    models = {}
    for model in MODELS:
        folder = args.cloud / "input" / model
        folder.mkdir(parents=True, exist_ok=True)
        entries = []
        for number, (start, end) in enumerate(zip(cuts, cuts[1:])):
            requests_in_file = []
            destination = folder / f"{number:02d}.jsonl"
            with destination.open("w", encoding="utf-8", newline="\n") as stream:
                for left in range(start, end, REQUEST_SIZE):
                    right = min(left + REQUEST_SIZE, end)
                    texts_and_lengths = [texts[key] for key in ordered_hashes[left:right]]
                    name = f"p10-{number:02d}-{left:06d}"
                    requests_in_file.append([name, left, right, sum(x[1] for x in texts_and_lengths)])
                    stream.write(encode({"custom_id": name, "method": "POST", "url": "/v1/embeddings",
                                         "body": embedding_body(model, [x[0] for x in texts_and_lengths])}) + "\n")
            if destination.stat().st_size > MAX_FILE_BYTES:
                raise ValueError("Batch input exceeds the per-file limit")
            entries.append({"number": number, "rows": end - start, "tokens": sum(x[3] for x in requests_in_file),
                            "sha256": file_sha(destination), "bytes": destination.stat().st_size,
                            "requests": requests_in_file})
        models[model] = entries
    plan = {"unique_rows": len(positions), "models": models, "input_sha256": audit["distinct_input_sha256"]}
    save(args.cloud / "plan.json", plan)
    save(args.run / "configs/openai-batch-inputs.json", {
        "transport": "Batch API", "encoding_format": "base64", "completion_window": "24h",
        "input_order": "ascending SHA-256; pilot is included in the full corpus exactly once",
        "unique_rows": plan["unique_rows"], "input_sha256": plan["input_sha256"],
        "requests_version": requests.__version__, "numpy_version": np.__version__, "psutil_version": psutil.__version__,
        "models": {model: [{k: v for k, v in shard.items() if k != "requests"} |
                           {"request_count": len(shard["requests"])} for shard in batch]
                   for model, batch in models.items()},
    })
    print(f"Prepared {len(positions):,} unique inputs per model and {len(cuts)-1} batch files per model.", flush=True)


def download(client, file_id, path):
    if not file_id or path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".partial")
    with checked_get(client, f"/files/{file_id}/content", stream=True) as response:
        with temp.open("wb") as stream:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                stream.write(chunk)
    temp.replace(path)


def journal(args, model, number):
    return args.cloud / "jobs" / model / f"{number:02d}.json"


def public_job(args, model, number, records):
    fields = ("status", "created_at", "in_progress_at", "finalizing_at", "completed_at", "failed_at",
              "expired_at", "cancelled_at", "request_counts")
    save(args.run / "raw/openai-batch" / model / f"{number:02d}.json", {
        "model": model, "shard": number,
        "attempts": [{**{k: row["batch"].get(k) for k in fields},
                      "job_id_sha256": sha(row["batch"]["id"].encode()),
                      "submitted_requests": row["requests"], "submitted_tokens": row["tokens"],
                      "ingest": row.get("ingest")} for row in records],
    })


def find_submission(client, tag):
    cursor = {}
    while True:
        page = checked_get(client, "/batches", params={"limit": 100, **cursor}).json()
        for batch in page["data"]:
            if (batch.get("metadata") or {}).get("trial_key") == tag:
                return batch
        if not page.get("has_more"):
            return None
        cursor = {"after": page["last_id"]}


def submit(client, args, model, shard, records):
    number = shard["number"]
    by_id = {item[0]: item for item in shard["requests"]}
    remaining = set(by_id) - {key for old in records for key in old.get("ingest", {}).get("completed", [])}
    if not remaining or len(records) >= 4:
        raise RuntimeError(f"Missing inputs remain after the retry budget for {model}/{number}")
    original = args.cloud / "input" / model / f"{number:02d}.jsonl"
    if file_sha(original) != shard["sha256"]:
        raise ValueError("Saved JSONL input does not match the frozen plan")
    state_path = journal(args, model, number)
    pending_path = state_path.with_suffix(".pending.json")
    if pending_path.exists():
        pending = load(pending_path)
    else:
        pending = {"tag": f"{args.run.name}:{model}:{number}:{len(records)}",
                   "requests": sorted(remaining), "tokens": sum(by_id[key][3] for key in remaining)}
        save(pending_path, pending)
    if set(pending["requests"]) != remaining:
        raise ValueError("Pending journal does not match the missing requests")
    batch = find_submission(client, pending["tag"]) if "upload_id" in pending else None
    if batch is None:
        if "upload_id" not in pending:
            source = original
            if records:
                source = original.with_name(f"{number:02d}-retry-{len(records)}.jsonl")
                with original.open("r", encoding="utf-8") as data, source.open("w", encoding="utf-8", newline="\n") as out:
                    for line in data:
                        if json.loads(line)["custom_id"] in remaining:
                            out.write(line)
            with source.open("rb") as stream:
                upload = client.post(API + "/files", data={"purpose": "batch"},
                                     files={"file": (source.name, stream, "application/jsonl")}, timeout=(30, 180))
            if not upload.ok:
                status_error(upload)
            pending["upload_id"] = upload.json()["id"]
            save(pending_path, pending)
        response = client.post(API + "/batches", json={"input_file_id": pending["upload_id"],
                              "endpoint": "/v1/embeddings", "completion_window": "24h",
                              "metadata": {"trial_key": pending["tag"]}}, timeout=(30, 60))
        if not response.ok:
            status_error(response)
        batch = response.json()
    records.append({"batch": batch, "requests": pending["requests"], "tokens": pending["tokens"]})
    save(state_path, records)
    pending_path.unlink(missing_ok=True)
    public_job(args, model, number, records)
    print(f"Submitted {model}/{number:02d} with {len(remaining)} requests, {pending['tokens']:,} input tokens.", flush=True)


def ingest(client, args, model, shard, attempt, record, matrix):
    number = shard["number"]
    batch = record["batch"]
    folder = args.cloud / "output" / model
    out = folder / f"{number:02d}-{attempt}.jsonl"
    error_out = out.with_name(out.stem + "-errors.jsonl")
    download(client, batch.get("output_file_id"), out)
    download(client, batch.get("error_file_id"), error_out)
    approved = {row[0]: row[1:] for row in shard["requests"] if row[0] in set(record["requests"])}
    completed, errors = [], []
    log = args.run / "raw/openai-batch" / model / f"{number:02d}-{attempt}-usage.jsonl.gz"
    log.parent.mkdir(parents=True, exist_ok=True)
    temp = log.with_suffix(".partial")
    used = 0
    seen = set()
    with temp.open("wb") as compressed, gzip.GzipFile(fileobj=compressed, filename="", mtime=0) as report:
        for path in (out, error_out):
            if not path.is_file():
                continue
            with path.open("r", encoding="utf-8") as stream:
                for line in stream:
                    item = json.loads(line)
                    key = item["custom_id"]
                    if key not in approved or key in seen:
                        raise ValueError(f"Unexpected or repeated batch result ID {key}")
                    seen.add(key)
                    start, end, expected_tokens = approved[key]
                    response = item.get("response") or {}
                    status = response.get("status_code")
                    trace = {"custom_id": key, "index_range": [start, end], "expected_tokens": expected_tokens,
                             "http_status": status}
                    if status == 200:
                        block, tokens = decode_response(model, response["body"], end - start)
                        if tokens != expected_tokens:
                            raise ValueError(f"Backend token count differs from the frozen input: {model}/{key}")
                        matrix[start:end] = block
                        completed.append(key)
                        used += tokens
                        trace.update(api_tokens=tokens, vectors_sha256=sha(block.tobytes()),
                                     response_model=response["body"]["model"])
                    else:
                        problem = item.get("error") or (response.get("body") or {}).get("error") or {}
                        trace["error_code"] = problem.get("code")
                        errors.append(key)
                    if response.get("request_id"):
                        trace["request_id_sha256"] = sha(response["request_id"].encode())
                    report.write((encode(trace) + "\n").encode())
    matrix.flush()
    temp.replace(log)
    failure_codes = [(item.get("code"), item.get("param")) for item in (batch.get("errors") or {}).get("data", [])]
    print(f"Ingested {model}/{number:02d} status={batch['status']} success={len(completed)}/{len(approved)}; errors={failure_codes}", flush=True)
    return {"completed": sorted(completed), "error_requests": sorted(errors), "missing_requests": sorted(approved.keys() - seen),
            "api_tokens": used, "output_sha256": file_sha(out) if out.is_file() else None,
            "error_sha256": file_sha(error_out) if error_out.is_file() else None,
            "job_errors": failure_codes}


def matrix_for(args, model, plan):
    path = args.cloud / "unique" / f"{model}.npy"
    path.parent.mkdir(parents=True, exist_ok=True)
    shape = (plan["unique_rows"], MODELS[model])
    if path.exists():
        result = np.load(path, mmap_mode="r+")
        if result.shape != shape or result.dtype != np.float32:
            raise ValueError("Stored OpenAI vector dimensions changed")
        return result
    if any((args.cloud / "jobs" / model).glob("*.json")):
        raise ValueError("Saved job journal exists without its vector matrix")
    return np.lib.format.open_memmap(path, mode="w+", dtype=np.float32, shape=shape)


def batch_pass(client, args, plan, matrices):
    active, finished, submit_candidates = Counter(), 0, []
    for model, shards in plan["models"].items():
        pilot_ready = False
        for shard in shards:
            number = shard["number"]
            path = journal(args, model, number)
            records = load(path) if path.exists() else []
            previous = records[-1] if records else None
            if previous and "ingest" not in previous:
                batch_id = previous["batch"]["id"]
                previous["batch"] = checked_get(client, "/batches/" + batch_id).json()
                if previous["batch"]["status"] in TERMINAL:
                    previous["ingest"] = ingest(client, args, model, shard, len(records) - 1, previous, matrices[model])
                else:
                    active[model] += previous["tokens"]
                save(path, records)
                public_job(args, model, number, records)
            covered = {key for row in records for key in row.get("ingest", {}).get("completed", [])}
            remaining = [entry for entry in shard["requests"] if entry[0] not in covered]
            if not remaining:
                finished += 1
                if number == 0:
                    pilot_ready = True
            elif (number == 0 or pilot_ready) and (not previous or "ingest" in previous):
                if previous and not covered and previous["ingest"]["job_errors"]:
                    codes = [code for code, _ in previous["ingest"]["job_errors"]]
                    if not all(code == "token_limit_exceeded" for code in codes):
                        raise RuntimeError(f"Batch validation failed for {model}/{number}: {codes}")
                    if not active[model] and len(records) > 1:
                        raise RuntimeError(f"Batch queue has no room even for an individual shard: {model}/{number}")
                submit_candidates.append((model, shard, records, sum(entry[3] for entry in remaining)))
    for model, shard, records, needed in submit_candidates:
        if active[model] + needed <= MAX_ACTIVE_TOKENS:
            submit(client, args, model, shard, records)
            active[model] += needed
    total = sum(map(len, plan["models"].values()))
    print(f"Batch progress: {finished}/{total} collected shards; active input tokens: {dict(active)}.", flush=True)
    return finished == total


def batch_wait(args):
    plan = load(args.cloud / "plan.json")
    matrices = {model: matrix_for(args, model, plan) for model in MODELS}
    with session(args.key) as client:
        while not batch_pass(client, args, plan, matrices):
            if args.once:
                return
            sleep(args.poll_seconds)


def timing_inputs(args):
    path = args.run / "configs/timing_selection.json"
    selection = load(path)
    accounting = load(args.run / "configs/openai-timing-input-accounting.json")
    matched = args.run / "configs/matched-inputs.json"
    if (file_sha(path) != accounting["timing_selection_sha256"] or
        file_sha(matched) != accounting["matched_inputs_receipt_sha256"] or
        accounting["tokenizer"]["tiktoken_version"] != tiktoken.__version__):
        raise ValueError("Fixed timing inputs or tokenizer changed")
    receipt = load(matched)
    encoder = tiktoken.get_encoding(accounting["tokenizer"]["name"])
    samples = {}
    for group, filename, select in [("query", "faq.q", "query_ids"), ("document", "faq.d", "doc_ids")]:
        sample_ids = set(selection[select])
        source = args.work / "prepared" / f"{filename}.jsonl.gz"
        if file_sha(source) != receipt["groups"][filename]["matched_sha256"]:
            raise ValueError("Frozen FAQ inputs changed")
        texts = {row["id"]: row["rendered"]["minilm"] for row in rows(source) if row["id"] in sample_ids}
        samples[group] = [(ident, texts[ident], len(encoder.encode_ordinary(texts[ident]))) for ident in selection[select]]
    samples["warmup"] = samples["query"][:10]
    schedule = []
    for group in ("warmup", "query", "document"):
        inputs = samples[group]
        hashes = "".join(sha(row[1].encode("utf-8")) for row in inputs)
        expected = accounting["groups_per_trial"][group]
        if sha(hashes.encode("ascii")) != expected["ordered_input_sha256"]:
            raise ValueError("Timing payload order or input text changed")
        size = 8 if group == "document" else 1
        for start, tokens in zip(range(0, len(inputs), size), expected["expected_tokens_by_request"], strict=True):
            chunk = inputs[start:start + size]
            if sum(item[2] for item in chunk) != tokens or not all(0 < item[2] <= accounting["cap"] for item in chunk):
                raise ValueError("Timing token count changed")
            schedule.append((group, [item[0] for item in chunk], [item[1] for item in chunk], tokens))
    return schedule, accounting["trials_per_model"]


def timing_request(client, model, group, ids, inputs, tokens, journal_path, run_attempt):
    logical_start = perf_counter()
    for number in range(1, 6):
        start = perf_counter()
        attempt = {"trial_attempt": run_attempt, "request_attempt": number, "group": group,
                   "ids": ids, "started_at": utc(), "expected_tokens": tokens}
        response = None
        try:
            response = client.post(API + "/embeddings", json=embedding_body(model, inputs), timeout=(20, 60))
            attempt.update(http_status=response.status_code)
            if response.headers.get("x-request-id"):
                attempt["request_id_sha256"] = sha(response.headers["x-request-id"].encode())
            if response.ok:
                body = response.json()
                vectors, used = decode_response(model, body, len(inputs))
                elapsed = perf_counter() - logical_start
                attempt.update(api_tokens=used, dimensions=vectors.shape[1], response_model=body["model"])
                if used != tokens:
                    raise ValueError("Synchronous usage differs from the frozen input token count")
                return {"group": group, "ids": ids, "tokens": used, "elapsed_s": elapsed,
                        "request_attempts": number, "encoding_format": "base64"}
            attempt["error_code"] = error_code(response)
            if response.status_code not in (408, 429, 500, 502, 503, 504) or attempt["error_code"] == "insufficient_quota":
                status_error(response)
        except requests.exceptions.RequestException as exc:
            attempt["network_error_type"] = type(exc).__name__
        finally:
            attempt["elapsed_s"] = perf_counter() - start
            append(journal_path, attempt)
        if number < 5:
            delay = response.headers.get("Retry-After", "") if response is not None else ""
            sleep(min(30, float(delay)) if re.fullmatch(r"\d+(?:\.\d+)?", delay) else 2 ** number)
    raise RuntimeError(f"Synchronous request attempt budget exhausted for {model}/{group}")


def timing(args):
    schedule, trials = timing_inputs(args)
    process = psutil.Process()
    for trial in range(1, trials + 1):
        models = list(MODELS) if trial % 2 else list(reversed(MODELS))
        for model in models:
            label = f"{model}-api-{trial}"
            output = args.run / "raw/timing" / f"{label}.json"
            if output.is_file() and load(output)["status"] == "ok":
                continue
            log = args.run / "raw/openai-timing-attempts" / f"{label}.jsonl"
            if log.is_file():
                with log.open("r", encoding="utf-8") as stream:
                    previous_trial = max((json.loads(line)["trial_attempt"] for line in stream), default=0)
            else:
                previous_trial = 0
            result = {"status": "error", "model": model, "device": "api", "trial": trial, "trial_attempt": previous_trial + 1,
                      "requests": [], "memory": [], "started_at": utc(), "clock": "perf_counter",
                      "protocol": "HTTPS persistent session; JSON/base64 decode included"}
            start = perf_counter()

            def sample():
                result["memory"].append({"t_s": perf_counter() - start, "client_rss_bytes": process.memory_info().rss})

            sample()
            try:
                with session(args.key) as client:
                    for group, ids, inputs, tokens in schedule:
                        result["requests"].append(timing_request(client, model, group, ids, inputs, tokens,
                                                                log, result["trial_attempt"]))
                        sample()
                result["status"] = "ok"
            except (RuntimeError, ValueError, requests.exceptions.RequestException) as exc:
                result["reason"] = f"{type(exc).__name__}: {exc}"
                raise
            finally:
                result["ended_at"] = utc()
                save(output, result)
            print(f"Synchronous timing {label}: {result['status']}, 160 measured requests and 10 warmups.", flush=True)


def materialize(args):
    plan = load(args.cloud / "plan.json")
    for model, shards in plan["models"].items():
        for shard in shards:
            path = journal(args, model, shard["number"])
            history = load(path)
            completed = [key for attempt in history for key in attempt["ingest"]["completed"]]
            expected = [item[0] for item in shard["requests"]]
            if sorted(completed) != sorted(expected):
                raise ValueError(f"Missing or repeated request outputs: {model}/{shard['number']}")
        matrix = matrix_for(args, model, plan)
        dest = args.work / "vectors" / model
        dest.mkdir(parents=True, exist_ok=True)
        for path in sorted((args.cloud / "index").glob("*.npy")):
            index = np.load(path)
            group = path.stem
            target = dest / path.name
            temp = target.with_suffix(".partial.npy")
            shaped = np.lib.format.open_memmap(temp, mode="w+", dtype=np.float32, shape=(len(index), MODELS[model]))
            for start in range(0, len(index), 4096):
                shaped[start:start+4096] = matrix[index[start:start+4096]]
            shaped.flush()
            del shaped
            temp.replace(target)
            save(args.run / "raw/vectors" / model / f"{group}.json", {
                "model": model, "rows": len(index), "dimensions": MODELS[model], "dtype": "float32",
                "vectors_sha256": file_sha(target), "index_sha256": file_sha(path),
                "distinct_input_sha256": plan["input_sha256"],
            })
        print(f"Restored the original evaluation row order for every {model} input group.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "batch", "timing", "measure", "materialize"))
    for option in ("run", "work"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--once", action="store_true", help="Perform one pass of submission and polling")
    parser.add_argument("--poll-seconds", type=int, default=45)
    args = parser.parse_args()
    args.cloud = args.work / "openai"
    args.key = args.work / ".env.local"
    if args.stage == "prepare":
        prepare(args)
    elif args.stage == "batch":
        batch_wait(args)
    elif args.stage == "timing":
        timing(args)
    elif args.stage == "measure":
        args.once = True
        batch_wait(args)
        timing(args)
        args.once = False
        batch_wait(args)
    else:
        materialize(args)


if __name__ == "__main__":
    main()
