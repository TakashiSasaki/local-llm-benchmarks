"""Shared cases, requests, and deterministic scoring for the tufa15 quality study."""

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
import gzip
import json
from pathlib import Path
import re
import sys
import time
import urllib.error

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from local_llm_benchmarks.bfcl import components
from local_llm_benchmarks.output_errors import is_output_parser_error
from local_llm_benchmarks.study import ROOT, load, now, save, sha
from tufa15_matched_speed import text_hash, tokens_hash

PERIOD = "period-008"
CONF = ROOT / "experiments" / PERIOD / "configs/comparison.json"
VM_BASE = ROOT / ".local/humaneval-plus-20261117"
HE_FILE = VM_BASE / "downloads/HumanEvalPlus-v0.1.10.jsonl.gz"
NUMBER = re.compile(r"(?P<marker>####[ \t]*)?(?P<num>[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)")
MATH_INSTRUCTION = "Solve the problem. Put the final numerical answer by itself on the last line, in the form #### <number>."
PYTHON_INSTRUCTION = "Please provide a self-contained Python script that solves the following problem in a markdown code block:"
FENCE = chr(96) * 3


@dataclass(frozen=True)
class Case:
    suite: str
    id: str
    request_fields: dict
    expected: object = None

    @property
    def filename(self):
        return f"{self.suite}--{self.id.replace('/', '_')}.json"

    @property
    def suite_type(self):
        return self.suite.split("_", 1)[0] if self.suite.startswith(("gsm8k_", "document_")) else self.suite

    @property
    def thinking(self):
        return self.suite in {"warmup_on", "gsm8k_on"}


def messages(text):
    return {"messages": [{"role": "user", "content": text}]}


def document(case, docs, blueprint, long):
    records = []
    cursor = 0
    templates = blueprint["records"]
    for section in [*case["sections"], {"after": docs["filler_records"], "text": ""}]:
        if long:
            records.extend(templates[(index - 1) % len(templates)].format(index=index)
                           for index in range(cursor + 1, section["after"] + 1))
        if section["text"]:
            records.append(section["text"])
        cursor = section["after"]
    header = "以下の架空の業務記録を読み、記録に基づいて照合してください。"
    ending = "\n\n質問\n" + case["question"] + "\n指定のキーを使うJSONオブジェクトを1つだけ返してください。"
    return header + "\n\n" + "\n".join(records) + ending


def load_cases(cfg, he_file=HE_FILE):
    if sha(he_file) != cfg["humaneval_plus"]["dataset_sha256"]:
        raise ValueError("HumanEval+ release digest differs")
    with gzip.open(he_file, "rt", encoding="utf-8") as stream:
        problems = [json.loads(line) for line in stream if line.strip()]
    he_ids = {f"HumanEval/{index}" for index in range(164)}
    if len(problems) != 164 or {p["task_id"] for p in problems} != he_ids:
        raise ValueError("HumanEval+ task IDs are incomplete or repeated")
    problems.sort(key=lambda row: int(row["task_id"].rsplit("/", 1)[1]))
    grouped = {"humaneval_plus": [
        Case("humaneval_plus", p["task_id"], messages(
            f"{PYTHON_INSTRUCTION}\n{FENCE}python\n{p['prompt'].strip()}\n{FENCE}"))
        for p in problems
    ]}
    pinned_bfcl, convert, grade = components()
    if pinned_bfcl != load(ROOT / cfg["bfcl"]["selection"]) or Counter(
            c["category"] for c in pinned_bfcl) != dict.fromkeys(
                ("simple_python", "multiple", "parallel", "irrelevance"), 20):
        raise ValueError("BFCL selection differs from the declared 80-case set")
    grouped["bfcl"] = [
        Case("bfcl", c["problem"]["id"], {
            "messages": c["problem"]["question"][0], "tools": convert(c),
            "tool_choice": cfg["bfcl"]["tool_choice"],
            "parallel_tool_calls": cfg["bfcl"]["parallel_tool_calls"],
        }, c) for c in pinned_bfcl
    ]
    ds = ROOT / cfg["dataset_directory"]
    gsm_path = ds / "gsm8k.json"
    document_path = ds / "documents.json"
    gsm = load(gsm_path)["cases"]
    docs = load(document_path)
    blueprint_path = ROOT / docs["filler_blueprint"]
    blueprint = load(blueprint_path)
    for suite in ("gsm8k_off", "gsm8k_on"):
        grouped[suite] = [
            Case(suite, g["id"], messages(g["question"] + "\n\n" + MATH_INSTRUCTION), g["answer"])
            for g in gsm
        ]
    for long in (False, True):
        suite = "document_long" if long else "document_short"
        grouped[suite] = [
            Case(suite, c["id"], messages(document(c, docs, blueprint, long)), c["answer"])
            for c in docs["cases"]
        ]
    cases = [case for suite in cfg["suite_order"] for case in grouped[suite]]
    if len(cases) != 316 or len({c.filename for c in cases}) != 316:
        raise ValueError("Expected 316 unique requests per model")
    fingerprints = {p.relative_to(ROOT).as_posix(): sha(p) for p in (
        CONF, ROOT / cfg["source_matrix"], ROOT / cfg["bfcl"]["manifest"],
        ROOT / cfg["bfcl"]["selection"], ROOT / "vendor/bfcl/manifest.json",
        gsm_path, document_path, blueprint_path)}
    return cases, grade, fingerprints


def warmups():
    instruction = "What is 17 times 23?\n\n" + MATH_INSTRUCTION
    return [Case(mode, "arithmetic", messages(instruction), "391") for mode in ("warmup_off", "warmup_on")]


def choose_preflight(cases):
    selected = {}
    for case in cases:
        category = case.expected["category"] if case.suite == "bfcl" else None
        selected.setdefault((case.suite, category), case)
    return list(selected.values())


def payload(cfg, alias, case):
    cap = cfg["warmup_maximum_output"] if case.suite.startswith("warmup_") else cfg["maximum_output"][case.suite_type]
    return {
        "model": alias, **case.request_fields, **cfg["sampler"], "max_tokens": cap,
        "chat_template_kwargs": {"enable_thinking": case.thinking},
    }


def fetch(client, cfg, alias, case, destination):
    request = payload(cfg, alias, case)
    tpl = {key: request[key] for key in (*case.request_fields, "chat_template_kwargs")}
    rendered = client.json("/apply-template", tpl, timeout=60)["prompt"]
    tokens = client.json("/tokenize", {"content": rendered, "add_special": False,
                                      "parse_special": True}, timeout=60)["tokens"]
    if not tokens or len(tokens) + request["max_tokens"] > cfg["context"]:
        raise ValueError(f"Rendered prompt and output budget exceed slot: {case.filename}, input {len(tokens)}")
    if case.suite == "document_long" and not 58_000 <= len(tokens) <= 63_000:
        raise ValueError(f"Long input outside the planned approximately 60K band: {len(tokens)}")
    start = time.monotonic()
    started_at = now()
    status = 200
    try:
        response = client.json("/v1/chat/completions", request)
    except urllib.error.HTTPError as error:
        status = error.code
        raw_body = error.read().decode("utf-8", errors="replace")
        try:
            response = json.loads(raw_body)
        except ValueError:
            response = {"raw_http_body": raw_body}
    raw = {"suite": case.suite, "id": case.id, "started_at": started_at, "ended_at": now(),
           "seconds": time.monotonic() - start, "http_status": status,
           "request": request, "response": response,
           "rendered_prompt_sha256": text_hash(rendered),
           "estimated_prompt_tokens": len(tokens), "prompt_token_ids_sha256": tokens_hash(tokens)}
    save(destination, raw)
    return raw


def numeric_score(content, expected):
    lines = content.strip().splitlines()
    last = lines[-1].strip() if lines else ""
    match = NUMBER.fullmatch(last)
    normalized = match["num"].replace(",", "") if match else None
    return {"passed": normalized is not None and Decimal(normalized) == Decimal(expected),
            "expected": expected, "parsed_number": normalized,
            "format_ok": bool(match and match["marker"])}


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON keys")
    return result


def document_score(content, expected):
    text = content.strip()
    match = re.fullmatch(FENCE + r"(?:json)?[ \t]*\r?\n(.*?)\r?\n" + FENCE, text, re.S | re.I)
    try:
        parsed = json.loads(match[1] if match else text, object_pairs_hook=unique_keys)
    except (ValueError, RecursionError):
        parsed = None
    if not isinstance(parsed, dict):
        parsed = None
    fields = {
        k: parsed is not None and type(parsed.get(k)) is type(value) and parsed[k] == value
        for k, value in expected.items()
    }
    schema = parsed is not None and set(parsed) == set(expected)
    return {"passed": schema and all(fields.values()), "expected": expected, "parsed": parsed,
            "fields": fields, "format_ok": schema and match is None}


def evaluate_response(cfg, alias, case, raw, grade_bfcl):
    if (raw["suite"], raw["id"], raw["request"]) != (case.suite, case.id, payload(cfg, alias, case)):
        raise ValueError(f"Unexpected matched request: {case.filename}")
    entry = {"suite": case.suite, "id": case.id, "seconds": raw["seconds"],
             "prompt_tokens_estimate": raw["estimated_prompt_tokens"], "thinking_requested": case.thinking,
             "output_limit": raw["request"]["max_tokens"], "http_status": raw["http_status"],
             "reasoning_observed": None, "finish_reason": None}
    if raw["http_status"] != 200:
        # The server's explicit PEG output rejection is a model-output failure.
        # Other endpoint failures require investigation before they are scored.
        if not is_output_parser_error(raw):
            raise ValueError(f"HTTP {raw['http_status']} for {case.filename}: {raw['response']!r}")
        entry.update(passed=False, output_parser_error=True)
        if case.suite == "bfcl":
            entry["category"] = case.expected["category"]
        return entry
    response = raw["response"]
    choice, = response["choices"]
    msg = choice["message"]
    content = msg.get("content") or ""
    finish = choice["finish_reason"]
    usage = response["usage"]
    timing = response.get("timings", {})
    cache = timing.get("cache_n", usage.get("prompt_tokens_details", {}).get("cached_tokens"))
    if finish not in {"stop", "length", "tool_calls"} or usage["prompt_tokens"] + entry["output_limit"] > cfg["context"]:
        raise ValueError(f"Unexpected finish reason or actual context budget: {case.filename}, {usage}, {finish}")
    if not 0 <= usage["completion_tokens"] <= entry["output_limit"] or (cache is not None and cache != 0):
        raise ValueError(f"Unexpected output budget or input cache hit: {case.filename}, {usage}, cache={cache}")
    entry.update(finish_reason=finish, cap_hit=finish == "length",
                 reasoning_observed=bool(msg.get("reasoning_content") or msg.get("reasoning")),
                 final_content_present=bool(content.strip()), usage=usage, cached_tokens=cache,
                 mtp_draft={"draft_n": timing.get("draft_n"), "accepted": timing.get("draft_n_accepted")})
    if case.suite == "bfcl":
        entry.update(category=case.expected["category"], **grade_bfcl(case.expected, response))
    elif case.suite.startswith("document_"):
        entry.update(document_score(content, case.expected))
    elif case.suite_type == "gsm8k" or case.suite.startswith("warmup_"):
        entry.update(numeric_score(content, case.expected))
    return entry
