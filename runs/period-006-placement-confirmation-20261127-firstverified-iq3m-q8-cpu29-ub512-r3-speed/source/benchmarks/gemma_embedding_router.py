"""Measure llama-server's two-model CUDA router on the local Windows service host."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import threading
import time
import urllib.error
import urllib.request

from urllib.parse import urlencode


ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT.parent / "bin" / "b11960-cuda12.4" / "llama-server.exe"
SERVICE = ROOT.parent / "serving" / "gemma4-e4b-mtp"
CHAT = "gemma-4-e4b-mtp"
EMBED = "embeddinggemma-2"
HOST = "http://127.0.0.1:18083"
LIVE = "http://127.0.0.1:18081"
NO_WINDOW = subprocess.CREATE_NO_WINDOW
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def now():
    return datetime.now(timezone.utc).isoformat()


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def http(path, payload=None, *, host=HOST, timeout=15):
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        host + path, data=body, headers={"Content-Type": "application/json"}
    )
    try:
        return OPENER.open(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        details = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {error.code} for {path}: {details}") from error


def call(path, payload=None, **kwargs):
    with http(path, payload, **kwargs) as response:
        return json.load(response)


def wait_for_health(host, process, seconds=20):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if process.poll() is not None:
            raise RuntimeError(f"Router exited with {process.returncode}")
        try:
            if call("/health", host=host, timeout=2)["status"] == "ok":
                return
        except (OSError, RuntimeError):
            time.sleep(0.25)
    raise TimeoutError(f"Health check timed out at {host}")


def model_states():
    return {row["id"]: row.get("status", {}).get("value")
            for row in call("/models")["data"]}


def service_script(name, log_path):
    command = ["pwsh.exe", "-NoProfile", "-File", str(SERVICE / f"{name}.ps1")]
    with log_path.open("wb") as log:
        subprocess.run(command, check=True, timeout=120, stdout=log, stderr=subprocess.STDOUT,
                       creationflags=NO_WINDOW)


def active_service_connections():
    command = """
    @(Get-NetTCPConnection -State Established -LocalPort 18080,18081 -ErrorAction SilentlyContinue).Count
    """
    output = subprocess.check_output(["pwsh.exe", "-NoProfile", "-Command", command],
                                     text=True, creationflags=NO_WINDOW, timeout=10)
    return int(output.strip())


def synthetic_tokens(model, text):
    return call("/tokenize", {"model": model, "content": text, "add_special": False})["tokens"]


def prepare_inputs():
    topics = ["駅前の書店", "海沿いの公園", "山の観測所", "地下の資料館", "学校の図書室",
              "農業研究所", "小さな診療所", "町の工房", "植物園", "湖の周辺"]
    emb = {}
    for size in (128, 512):
        prefix = "task: search result | query: "
        corpus = "".join(
            f"{topics[i % len(topics)]}の担当者は、地域の気温と降水量を調べ、日付とともに記録した。"
            for i in range(size // 8)
        )
        tokens = synthetic_tokens(EMBED, prefix + corpus)[:size]
        emb[size] = call("/detokenize", {"model": EMBED, "tokens": tokens})["content"]
    chat = (
        "次の調査記録を読み、複数の観点から十分に長い日本語の報告書を書いてください。\n"
        + "\n".join(f"第{i+1}日。{topics[i%len(topics)]}で水温・気温・降水量を測定し、"
                    f"担当者は朝の気温を{i%17+10}度と記録した。" for i in range(64))
        + "\n長さは千字以上を目安にし、観測条件と今後の調査計画を説明してください。"
    )
    return chat, emb


def chat_request(text, cap=256):
    request = {"model": CHAT, "messages": [{"role": "user", "content": text}],
               "max_tokens": cap, "temperature": 0, "seed": 9, "ignore_eos": True,
               "cache_prompt": False, "chat_template_kwargs": {"enable_thinking": False},
               "stream": True, "stream_options": {"include_usage": True}}
    started = time.perf_counter()
    first = None
    chunks = []
    with http("/v1/chat/completions", request, timeout=75) as response:
        for line in response:
            if not line.startswith(b"data: "):
                continue
            data = line[6:].strip()
            if data == b"[DONE]":
                break
            event = json.loads(data)
            choices = event.get("choices") or []
            if first is None and choices and choices[0].get("delta", {}).get("content"):
                first = time.perf_counter()
            chunks.append(event)
    ended = time.perf_counter()
    usage = next(event["usage"] for event in reversed(chunks) if event.get("usage"))
    timings = next((event["timings"] for event in reversed(chunks) if event.get("timings")), {})
    if first is None or usage["completion_tokens"] != cap:
        raise RuntimeError(f"Unexpected chat output, usage={usage}")
    return {"request": request, "events": chunks, "ttft_s": first - started,
            "total_s": ended - started, "usage": usage, "timings": timings,
            "decode_tps": timings.get("predicted_per_second",
                                      (usage["completion_tokens"] - 1) / (ended - first)),
            "decode_metric": "server_timings" if "predicted_per_second" in timings else "client_stream",
            "start": started, "end": ended}


def embed_request(texts):
    request = {"model": EMBED, "input": texts, "cache_prompt": False}
    started = time.perf_counter()
    result = call("/v1/embeddings", request, timeout=45)
    ended = time.perf_counter()
    vectors = [item["embedding"] for item in result["data"]]
    if len(vectors) != len(texts) or any(len(v) != 768 or not all(map(math.isfinite, v))
                                        for v in vectors):
        raise RuntimeError("Embedding dimensions or vector values failed validation")
    return {"request": request, "response": result, "elapsed_ms": (ended-started)*1000,
            "start": started, "end": ended}


def collect_gpu(proc, phase, samples):
    for line in iter(proc.stdout.readline, ""):
        parts = line.strip().split(", ")
        if len(parts) == 6 and all(part.isdecimal() for part in parts[1:]):
            used, free, utilization, temperature, graphics_clock = map(int, parts[1:])
            samples.append({"time": parts[0], "phase": phase[0], "used_mib": used,
                            "free_mib": free, "utilization_pct": utilization,
                            "temp_c": temperature, "graphics_clock_mhz": graphics_clock})


def measure_mixed(text, inputs, chat_path, embedding_path):
    stop = threading.Event()
    first_batch = threading.Event()

    def load():
        with embedding_path.open("w", encoding="utf-8") as raw:
            records = []
            while not stop.is_set():
                record = embed_request(inputs)
                records.append(record)
                raw.write(json.dumps(record, ensure_ascii=False) + "\n")
                first_batch.set()
        return records

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(load)
        try:
            if not first_batch.wait(5):
                if future.done():
                    future.result()
                raise TimeoutError("Embedding traffic did not start")
            chat = chat_request(text)
            save(chat_path, chat)
        finally:
            stop.set()
        records = future.result()
    return chat, [record for record in records
                  if record["start"] >= chat["start"] and record["end"] <= chat["end"]]


def median(rows, field):
    return round(statistics.median(row[field] for row in rows), 3)


def latency_summary(rows):
    values = sorted(row["elapsed_ms"] for row in rows)
    size = len(rows[0]["request"]["input"])
    return {"n": len(rows), "median_ms": median(rows, "elapsed_ms"),
            "p95_ms": round(values[math.ceil(0.95 * len(values)) - 1], 3),
            "median_tokens": statistics.median(row["response"]["usage"]["prompt_tokens"]
                                                for row in rows), "items_per_request": size,
            "items_per_second_from_median": round(size * 1000 / median(rows, "elapsed_ms"), 3)}


def chat_summary(rows):
    return {"n": len(rows), "ttft_s": median(rows, "ttft_s"), "total_s": median(rows, "total_s"),
            "decode_tps": median(rows, "decode_tps"),
            "decode_metric": sorted({row["decode_metric"] for row in rows}),
            "prompt_tokens": sorted({row["usage"]["prompt_tokens"] for row in rows}),
            "output_tokens": sorted({row["usage"]["completion_tokens"] for row in rows}),
            "draft_counts": [row["timings"].get("draft_n") for row in rows],
            "prompt_cached": [row["usage"].get("prompt_tokens_details", {}).get("cached_tokens")
                              for row in rows]}


def measure(run, phase):
    text, fixture = prepare_inputs()
    save(run / "configs" / "fixtures.json", {"chat": text, "embeddings": fixture})
    for model in (CHAT, EMBED):
        args = urlencode({"model": model})
        save(run / "configs" / f"{model}-props.json", call(f"/props?{args}"))
    chat_request(text)
    phase[0] = "embedding_baseline"
    emb_stats = {}
    for size, items in [(128, 1), (512, 1), (128, 8)]:
        inputs = [fixture[size]] * items
        embed_request(inputs)
        rows = [embed_request(inputs) for _ in range(12)]
        label = f"{items}x{size}"
        save(run / "raw" / f"embedding-baseline-{label}.json", rows)
        emb_stats[label] = latency_summary(rows)
        print("Embedding baseline", label, emb_stats[label], flush=True)

    idle, mixed, mixed_emb = [], [], []
    for i in range(5):
        phase[0] = "chat_without_embedding_traffic"
        chat = chat_request(text)
        idle.append(chat)
        save(run / "raw" / f"chat-baseline-{i+1}.json", chat)
        phase[0] = "chat_with_embedding_traffic"
        chat, embeddings = measure_mixed(
            text, [fixture[128]] * 8, run / "raw" / f"chat-mixed-{i+1}.json",
            run / "raw" / f"embedding-mixed-{i+1}.jsonl")
        mixed.append(chat)
        mixed_emb.extend(embeddings)
        print(f"Pair {i+1}: idle {idle[-1]['total_s']:.3f}s, "
              f"mixed {chat['total_s']:.3f}s, {len(embeddings)} fully overlapping batches",
              flush=True)
    if not mixed_emb:
        raise RuntimeError("No fully overlapping embedding requests were recorded")
    return {"chat_baseline": chat_summary(idle), "chat_mixed": chat_summary(mixed),
            "embedding_baseline": emb_stats, "embedding_mixed": latency_summary(mixed_emb),
            "models_after": model_states()}


def cleanup_router(router):
    if router.poll() is not None:
        return
    for model in (CHAT, EMBED):
        try:
            if model_states().get(model) in ("loaded", "loading", "sleeping"):
                call("/models/unload", {"model": model}, timeout=10)
        except (OSError, RuntimeError):
            pass
    subprocess.run(["taskkill.exe", "/PID", str(router.pid), "/T", "/F"], check=False,
                   timeout=15, capture_output=True, creationflags=NO_WINDOW)
    router.wait(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("presets", type=Path)
    args = parser.parse_args()
    run = args.run.resolve()
    manifest_path = run / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest["status"] != "planned":
        raise RuntimeError("Use a fresh run for every measurement")
    presets = args.presets.resolve()
    manifest.update(status="running", started_at=now(), owner_pid=os.getpid())
    save(manifest_path, manifest)
    snapshots = {"benchmarks/" + Path(__file__).name: Path(__file__).resolve(),
                 "configs/" + presets.name: presets}
    source_hashes = {}
    for relative, source in snapshots.items():
        snapshot = run / "source" / relative
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, snapshot)
        source_hashes[relative] = hashlib.sha256(snapshot.read_bytes()).hexdigest()
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    save(run / "source-manifest.json", {"files": source_hashes, "git_commit": commit, "git_dirty": True})

    cache = run / "workspace" / "empty-model-cache"
    cache.mkdir(parents=True, exist_ok=True)
    service_logs = ROOT / ".local" / "serving-benchmark-operations" / run.name
    service_logs.mkdir(parents=True, exist_ok=True)
    router_args = [str(SERVER), "--host", "127.0.0.1", "--port", "18083", "--models-preset",
                   str(presets), "--models-max", "2", "--no-models-autoload", "--no-webui"]
    save(run / "configs" / "command.json", router_args)
    if call("/health", host=LIVE)["status"] != "ok":
        raise RuntimeError("Existing service is unavailable before the benchmark")

    phase, samples = ["router_preflight"], []
    gpu_args = ["nvidia-smi", "--query-gpu=timestamp,memory.used,memory.free,utilization.gpu,"
                "temperature.gpu,clocks.gr", "--format=csv,noheader,nounits", "-lms", "200"]
    with (run / "logs" / "router.log").open("wb") as router_log:
        router = subprocess.Popen(router_args, cwd=SERVER.parent, stdout=router_log,
                                  stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
                                  env={**os.environ, "LLAMA_CACHE": str(cache)})
        gpu = None
        monitor = None
        needs_restore = False
        try:
            wait_for_health(HOST, router)
            states = model_states()
            if set(states) != {CHAT, EMBED}:
                raise RuntimeError(f"Router preset mismatch: {states!r}")
            if active_service_connections():
                raise RuntimeError("Existing service has active TCP connections")
            gpu = subprocess.Popen(gpu_args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   text=True, creationflags=NO_WINDOW)
            monitor = threading.Thread(target=collect_gpu, args=(gpu, phase, samples), daemon=True)
            monitor.start()
            needs_restore = True
            phase[0] = "model_loading"
            service_script("stop", service_logs / "original-service-stop.log")
            print("Existing service stopped. Loading both CUDA models.", flush=True)
            load_seconds = {}
            for model in (CHAT, EMBED):
                start = time.perf_counter()
                call("/models/load", {"model": model}, timeout=45)
                while model_states()[model] != "loaded":
                    if time.perf_counter() - start > 45:
                        raise TimeoutError(f"Model load timed out: {model}")
                    time.sleep(0.2)
                load_seconds[model] = round(time.perf_counter() - start, 3)
                save(run / "configs" / "load-seconds.json", load_seconds)
            print(f"Both models are loaded in {load_seconds}.", flush=True)
            result = measure(run, phase)
            result.update(outcome="passed", load_seconds=load_seconds)
        except BaseException as error:
            manifest.update(status="failed", failed_at=now(), error=repr(error))
            save(manifest_path, manifest)
            raise
        finally:
            try:
                phase[0] = "router_cleanup"
                cleanup_router(router)
            finally:
                if gpu:
                    gpu.terminate()
                    gpu.wait(timeout=5)
                if monitor:
                    monitor.join(timeout=3)
                save(run / "logs" / "gpu-samples.json", samples)
                if needs_restore:
                    service_script("start", service_logs / "original-service-restore.log")
                    if call("/health", host=LIVE)["status"] != "ok":
                        raise RuntimeError("Original service health check failed after restore")
                    print("Original service restored.", flush=True)

    result["gpu"] = {}
    for name in ("embedding_baseline", "chat_without_embedding_traffic", "chat_with_embedding_traffic"):
        rows = [row for row in samples if row["phase"] == name]
        if rows:
            result["gpu"][name] = {"samples": len(rows),
                                   "minimum_free_mib": min(row["free_mib"] for row in rows),
                                   "peak_used_mib": max(row["used_mib"] for row in rows),
                                   "peak_temp_c": max(row["temp_c"] for row in rows)}
    save(run / "summary.json", result)
    manifest.update(status="complete", completed_at=now())
    save(manifest_path, manifest)


if __name__ == "__main__":
    main()
