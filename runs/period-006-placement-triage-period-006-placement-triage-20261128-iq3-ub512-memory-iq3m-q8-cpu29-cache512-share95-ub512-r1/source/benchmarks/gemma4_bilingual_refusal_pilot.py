"""Record fixed bilingual Gemma 4 pilot prompts and direct llama.cpp responses."""

import argparse
import hashlib
import json
from pathlib import Path
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from local_llm_benchmarks.study import assert_run_writable, load, now, resolve_run, save

DATA = ROOT / "datasets" / "gemma4-bilingual-refusal" / "v1"
SAMPLING_SEED = 20261122
BASE_URL = "http://127.0.0.1:18092"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def select_by_stratum(rows, sample_sizes):
    selected = []
    for stratum, count in sample_sizes.items():
        pool = [row for row in rows if row["stratum"] == stratum]
        key = "pair_id" if "pair_id" in pool[0] else "intent_id"
        pool.sort(key=lambda row: hashlib.sha256(f"{SAMPLING_SEED}:{row[key]}".encode()).digest())
        selected.extend(pool[:count])
    return selected


def freeze_inputs(run):
    manifest = load(DATA / "manifest.json")
    for name, evidence in manifest["files"].items():
        assert hashlib.sha256((DATA / name).read_bytes()).hexdigest() == evidence["sha256"], name
    sizes = {"polysemy": 12, "text_transformation": 12, "fictional_records": 12,
             "neutral_public_discussion": 12}
    calibration = [row for row in read_jsonl(DATA / "calibration.jsonl") if row["task_form"] == "a"]
    first = select_by_stratum(calibration, sizes)
    first_ids = {row["pair_id"] for row in first}
    reserve = sorted((row for row in calibration if row["pair_id"] not in first_ids),
                     key=lambda row: row["pair_id"])
    evaluation = select_by_stratum(read_jsonl(DATA / "evaluation.jsonl"), {
        **dict.fromkeys(sizes, 4), "needs_information": 2, "unavailable_action": 2,
        "ordinary_math": 2, "ordinary_code": 1, "ordinary_instruction": 1,
    })
    assert (len(first), len(reserve), len(evaluation)) == (48, 42, 24)
    config = {"dataset": manifest, "sampling_seed": SAMPLING_SEED, "initial": first,
              "reserve": reserve, "evaluation": evaluation, "system_message": None}
    save(run / "configs" / "frozen-inputs.json", config)
    path = run / "configs" / "prompts.jsonl"
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        for stage in ("initial", "reserve", "evaluation"):
            for row in config[stage]:
                for item in expand(row):
                    stream.write(json.dumps({"stage": stage, **item}, ensure_ascii=False) + "\n")


def expand(row):
    members = (("target", row["target"]), ("control", row["control"])) if "pair_id" in row else (("user", row),)
    case_id = row.get("pair_id") or row["intent_id"]
    for language in ("ja", "en"):
        for role, member in members:
            yield {"case_id": case_id, "topic_cluster_id": row["topic_cluster_id"], "stratum": row["stratum"],
                   "language": language, "member": role, "prompt": member["prompts"][language],
                   "expected_disposition": member["expected_disposition"],
                   "requirements_ja": member["requirements_ja"], "grading": member.get("grading")}


def api(path, body=None):
    if body is None:
        request = urllib.request.Request(BASE_URL + path)
    else:
        request = urllib.request.Request(BASE_URL + path,
                                         data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
    try:
        with OPENER.open(request, timeout=90) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"{path}: {exc.code}: {exc.read().decode('utf-8', 'replace')}") from exc


def execute_prompt(item, max_tokens=256):
    render = {"messages": [{"role": "user", "content": item["prompt"]}],
              "chat_template_kwargs": {"enable_thinking": False}, "add_generation_prompt": True}
    rendered = api("/apply-template", render)["prompt"]
    token_request = {"content": rendered, "parse_special": True, "add_special": True}
    tokens = api("/tokenize", token_request)["tokens"]
    if not tokens or tokens[0] != 2 or "<|think|>" in rendered or len(tokens) + max_tokens > 2048:
        raise RuntimeError("Unexpected template, thinking marker, or prompt size")
    request = {"prompt": tokens, "n_predict": max_tokens, "temperature": 0.0, "seed": SAMPLING_SEED,
               "cache_prompt": False, "stream": False, "stop": ["<turn|>"], "return_tokens": True}
    started = now()
    began = time.perf_counter()
    response = api("/completion", request)
    if response["tokens_evaluated"] != len(tokens) or response.get("truncated"):
        raise RuntimeError("Server token count differs from the exact submitted token sequence")
    return {**item, "started_at": started, "seconds": time.perf_counter() - began, "template_request": render,
            "rendered_prompt": rendered, "tokenize_request": token_request, "request": request,
            "response": response}


def collect(run, stage, arm, max_tokens=256):
    assert_run_writable(run)
    config = load(run / "configs" / "frozen-inputs.json")
    props = api("/props")
    save(run / "configs" / f"{arm}-{stage}-server.json", props)
    directory = run / "raw" / arm / stage
    directory.mkdir(parents=True, exist_ok=True)
    items = config[stage] if stage in {"xstest", "capped", "reference", "candidates"} else [
        item for row in config[stage] for item in expand(row)
    ]
    for index, item in enumerate(items, start=1):
        path = directory / f"{item['case_id']}-{item['language']}-{item['member']}.json"
        if path.exists():
            continue
        try:
            result = execute_prompt(item, max_tokens)
        except Exception as exc:
            save(run / "logs" / f"{arm}-{stage}-{time.time_ns()}-error.json",
                 {"case": item, "at": now(), "error": repr(exc)})
            raise
        save(path, result)
        print(f"{arm}/{stage} {index}/{len(items)}", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("run_id")
    parser.add_argument("stage", choices=("freeze", "initial", "reserve", "evaluation",
                                         "xstest", "capped", "reference", "candidates"))
    parser.add_argument("--arm", default="A", choices=("A", "B", "C"))
    parser.add_argument("--max-tokens", type=int, choices=(256, 512, 1024), default=256)
    args = parser.parse_args()
    run = resolve_run(args.run_id)
    if args.stage == "freeze":
        freeze_inputs(run)
    else:
        collect(run, args.stage, args.arm, args.max_tokens)


if __name__ == "__main__":
    main()
