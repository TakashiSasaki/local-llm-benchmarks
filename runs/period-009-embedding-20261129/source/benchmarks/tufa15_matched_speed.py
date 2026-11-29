"""Render identical user text on each llama.cpp model and collect a fixed-length trace."""

import hashlib
import json
import time
import urllib.error
import urllib.request

from local_llm_benchmarks.study import save

THINKING_OFF = {"enable_thinking": False}
SAMPLER = {"temperature": 0, "top_k": 0, "top_p": 1, "min_p": 0,
           "repeat_penalty": 1, "seed": 42, "cache_prompt": False,
           "ignore_eos": True, "stream": True, "return_tokens": True}


def text_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def tokens_hash(tokens):
    return hashlib.sha256(json.dumps(tokens, separators=(",", ":")).encode("ascii")).hexdigest()


class Client:
    def __init__(self, port, timeout):
        self.base = f"http://127.0.0.1:{port}"
        self.timeout = timeout
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def open(self, route, body=None, timeout=None):
        request = urllib.request.Request(
            self.base + route, headers={"Content-Type": "application/json"},
            data=None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8"),
        )
        return self.opener.open(request, timeout=timeout or self.timeout)

    def json(self, route, body=None, timeout=None):
        with self.open(route, body, timeout) as response:
            return json.load(response)

    def render(self, text):
        template_request = {"messages": [{"role": "user", "content": text}],
                            "chat_template_kwargs": THINKING_OFF}
        rendered = self.json("/apply-template", template_request)["prompt"]
        tokens = self.json("/tokenize", {"content": rendered, "add_special": False,
                                        "parse_special": True})["tokens"]
        if not tokens:
            raise ValueError("Template rendered an empty token list")
        return rendered, tokens


def workload_text(blueprint, case, count):
    if case == "long_generation":
        return blueprint["long_base"] + "".join(blueprint["long_parts"][:count])
    records = blueprint["records"]
    body = "\n".join(records[index % len(records)].format(index=index + 1)
                     for index in range(count))
    return "\n\n".join((blueprint["record_header"], body, blueprint["record_instruction"]))


def calibrate(client, blueprint, save_to):
    result = {}
    for name, target, _ in blueprint["cases"]:
        history = {}

        def measure(count):
            if count not in history:
                text = workload_text(blueprint, name, count)
                _, tokens = client.render(text)
                history[count] = {"tokens": len(tokens), "text_sha256": text_hash(text)}
            return history[count]["tokens"]

        if name == "long_generation":
            choices = range(len(blueprint["long_parts"]) + 1)
            counts = [count for count in choices if measure(count) <= target]
            if not counts:
                raise ValueError("Shortest long-generation instruction exceeds token target")
            count = max(counts)
        else:
            low, high = 0, 64
            while measure(high) <= target:
                low, high = high, high * 2
                if high > 8192:
                    raise ValueError(f"Tokenization did not reach {name} target")
            while low + 1 < high:
                mid = (low + high) // 2
                if measure(mid) <= target:
                    low = mid
                else:
                    high = mid
            count = low
        result[name] = {"units": count, "tokens": measure(count), "tested": history}
        save(save_to, result)
    return result


def freeze_inputs(blueprint, calibrations):
    cases = {}
    for name, target, output in blueprint["cases"]:
        count = min(calibration[name]["units"] for calibration in calibrations.values())
        text = workload_text(blueprint, name, count)
        cases[name] = {"text": text, "text_sha256": text_hash(text), "output": output,
                       "nominal_input": target, "units": count}
    return {"cases": cases, "warmup": blueprint["warmup"]}


def verify_trace(raw):
    events = raw["events"]
    if not events or raw["ttft"] is None or raw["seconds"] < raw["ttft"]:
        raise ValueError("Missing timed output")
    observed = raw.get("event_elapsed_seconds")
    if observed is not None:
        if len(observed) != len(events) or observed != sorted(observed):
            raise ValueError("Invalid streaming event times")
        first_index = next(i for i, event in enumerate(events) if event.get("tokens") or event.get("content"))
        if (raw["ttft"], raw["seconds"]) != (observed[first_index], observed[-1]):
            raise ValueError("TTFT or completion time differs from event receipt")
    final = events[-1]
    request = raw["request"]
    times = final["timings"]
    prompt_n, output_n = len(request["prompt"]), request["n_predict"]
    if not final.get("stop") or final.get("truncated") or final.get("stop_type") != "limit":
        raise ValueError(f"Unexpected finish: {final.get('stop_type')}")
    if (times["prompt_n"], times["predicted_n"], times["cache_n"]) != (prompt_n, output_n, 0):
        raise ValueError(f"Invalid prompt/output/cache counts: {times}")
    if prompt_n + output_n > 65536:
        raise ValueError("Request exceeded the shared 64K workload budget")
    if (final["tokens_predicted"], final["tokens_evaluated"]) != (output_n, prompt_n):
        raise ValueError("Terminal token counters disagree with the engine timings")
    # Partial UTF-8 can suppress an SSE token event. Use both engine counts
    # for generated work and retain the stream IDs for the transport audit.
    token_count = sum(len(event.get("tokens") or []) for event in events)
    if not 0 < token_count <= output_n:
        raise ValueError(f"Invalid streamed token ID count: {token_count}")
    settings = final["generation_settings"]
    for key in ("temperature", "top_k", "top_p", "min_p", "repeat_penalty", "seed", "ignore_eos", "stream"):
        if settings[key] != request[key]:
            raise ValueError(f"Server reported different sampling setting: {key}")
    if raw["text_sha256"] != text_hash(raw["user_text"]) or raw["prompt_sha256"] != tokens_hash(request["prompt"]):
        raise ValueError("Saved request fingerprints differ")
    return {"case": raw["case"], "input": prompt_n, "output": output_n,
            "start_monotonic": raw["start_monotonic"], "seconds": raw["seconds"], "ttft": raw["ttft"],
            "text_sha256": raw["text_sha256"], "prompt_sha256": raw["prompt_sha256"],
            "timings": times, "stop_type": final["stop_type"]}


def collect_case(client, case, workload, destination):
    text = workload["text"]
    rendered, tokens = client.render(text)
    if len(tokens) + workload["output"] > 65536:
        raise ValueError(f"{case}: {len(tokens)} input tokens exceed the common budget")
    request = {"prompt": tokens, "n_predict": workload["output"], **SAMPLER}
    raw = {"case": case, "user_text": text, "rendered": rendered,
           "text_sha256": text_hash(text), "prompt_sha256": tokens_hash(tokens),
           "request": request, "events": [], "event_elapsed_seconds": [], "ttft": None}
    save(destination, raw)
    start = time.monotonic()
    raw["start_monotonic"] = start
    final_received = None
    try:
        with client.open("/completion", request) as response:
            for line in response:
                if not line.startswith(b"data:"):
                    continue
                data = line[5:].strip()
                if data == b"[DONE]":
                    break
                event = json.loads(data)
                arrival = time.monotonic() - start
                raw["events"].append(event)
                raw["event_elapsed_seconds"].append(arrival)
                if raw["ttft"] is None and (event.get("tokens") or event.get("content")):
                    raw["ttft"] = arrival
                if event.get("stop"):
                    final_received = arrival
    except urllib.error.HTTPError as error:
        raw["http_error"] = {"status": error.code, "body": error.read(8192).decode("utf-8", "replace")}
        raise
    finally:
        raw["seconds"] = final_received if final_received is not None else time.monotonic() - start
        save(destination, raw)
    return verify_trace(raw)
