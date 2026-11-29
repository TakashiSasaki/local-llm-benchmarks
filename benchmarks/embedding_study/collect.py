"""Collect matched retrieval vectors and raw latency/memory observations."""
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import ctypes as C
import importlib.metadata as packages
import json
from pathlib import Path
import random
import re
import subprocess
import sys
from threading import Event, Thread
from time import perf_counter

import numpy as np
import psutil

from datasets import digest, jsonl, prepare, read_tasks
from runtimes import launch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from local_llm_benchmarks.study import assert_run_writable, load, now, save

MODES = {"minicpm": "gpu", "gemma": "gpu", "minilm": "cpu", "fastembed": "cpu"}
DIMENSIONS = {"minicpm": None, "gemma": 768, "minilm": 384, "fastembed": 384}
SEED = 20261129
CONDITIONS = [(model, device) for model in MODES for device in ("cpu", "gpu")
              if model != "fastembed" or device == "cpu"]


class GpuMemory(C.Structure):
    _fields_ = [("total", C.c_ulonglong), ("free", C.c_ulonglong), ("used", C.c_ulonglong)]


class Monitor:
    def __init__(self):
        self.memory = []
        self.nvml = C.WinDLL("nvml.dll")
        self.device = C.c_void_p()
        if self.nvml.nvmlInit_v2() or self.nvml.nvmlDeviceGetHandleByIndex_v2(0, C.byref(self.device)):
            raise RuntimeError("Unable to initialize NVML on CUDA0")
        self.start_time = perf_counter()
        self.done = Event()
        self.record(None)

    def record(self, process):
        gpu = GpuMemory()
        if self.nvml.nvmlDeviceGetMemoryInfo(self.device, C.byref(gpu)):
            raise RuntimeError("NVML memory read failed")
        resident = private = 0
        if process is not None:
            try:
                for item in (process, *process.children(recursive=True)):
                    stats = item.memory_info()
                    resident += stats.rss
                    private += stats.private
            except psutil.NoSuchProcess:
                pass
        self.memory.append({
            "t_s": perf_counter() - self.start_time, "gpu_used_bytes": gpu.used,
            "ram_available_bytes": psutil.virtual_memory().available,
            "process_tree_rss_bytes": resident, "process_tree_private_bytes": private,
        })

    def start(self, pid):
        def loop():
            while not self.done.is_set():
                self.record(proc)
                self.done.wait(0.1)

        proc = psutil.Process(pid)
        self.thread = Thread(target=loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.done.set()
        if hasattr(self, "thread"):
            self.thread.join()
        self.nvml.nvmlShutdown()


def public_command(command):
    return [Path(value).name if Path(value).is_absolute() else value for value in command]


def save_runtime(args, run):
    evidence = {
        "recorded_at": now(),
        "llama_binary_files": {p.name: digest(p) for p in sorted(args.runtime.glob("*.dll"))},
        "llama_server_sha256": digest(args.runtime / "llama-server.exe"),
        "llama_build": subprocess.run([str(args.runtime / "llama-server.exe"), "--version"],
                                      check=True, capture_output=True, text=True).stderr.strip(),
        "processor": subprocess.check_output(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_Processor).Name"],
            encoding="utf-8", errors="replace").strip(),
        "windows": sys.getwindowsversion().build,
        "ram_bytes": psutil.virtual_memory().total,
        "logical_cpu_count": psutil.cpu_count(),
        "physical_cpu_count": psutil.cpu_count(logical=False),
        "gpu": subprocess.check_output(["nvidia-smi", "--query-gpu=index,name,memory.total,driver_version",
                                        "--format=csv,noheader"], text=True).strip(),
        "power": subprocess.check_output(["powercfg", "/getactivescheme"],
                                         encoding="utf-8", errors="replace").strip(),
        "python": sys.version,
        "packages": dict(sorted((dist.metadata["Name"], dist.version) for dist in packages.distributions())),
        "sentence_transformers_pytorch_overlay": dict(
            (dist.metadata["Name"], dist.version)
            for dist in packages.distributions(path=[str(args.torch_overlay)])
        ) if args.torch_overlay else None,
    }
    save(run / "configs/environment.json", evidence)
    save(run / "configs/assets.json", load(args.assets))


def checked_embed(client, model, batch):
    vectors, usage = client.embed([row["rendered"][model] for row in batch])
    expected = DIMENSIONS[model]
    if expected is not None and vectors.shape[1] != expected:
        raise ValueError(f"Unexpected {model} output dimension {vectors.shape[1]}")
    total = sum(row["tokens"][model] for row in batch)
    if usage.get("prompt_tokens", total) != total:
        raise ValueError(f"{model} input-token mismatch: expected {total}, got {usage}")
    return vectors


def batches(items, size):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def collect_group(client, model, device, name, prep, folder, report, batch_size):
    source = prep / f"{name}.jsonl.gz"
    records = list(jsonl(source))
    rows = list({row["rendered"][model]: row for row in records}.values())
    # Restrict padding in the two BERT runtimes. Export the original corpus order.
    by_length = model in ("minilm", "fastembed")
    if by_length:
        rows.sort(key=lambda row: row["tokens"][model])
    row_index = {row["rendered"][model]: i for i, row in enumerate(rows)}
    target = folder / f"{name}.npy"
    metadata = folder / f"{name}.json"
    work = folder / f"{name}.partial.npy"
    progress = folder / f"{name}.progress.json"
    identity = {"checksum": digest(source), "model": model, "device": device, "batch": batch_size}
    signature = {**identity, "order": "token-length" if by_length else "source"}
    folder.mkdir(parents=True, exist_ok=True)
    if target.is_file() and metadata.is_file():
        existing = load(metadata)
        same_input = all(existing["signature"].get(key) == value for key, value in identity.items())
        if not same_input or existing["sha256"] != digest(target):
            raise ValueError(f"Vector artifact identity changed: {model}/{name}")
        if not report.is_file():
            save(report, existing)
        return existing
    mark = load(progress) if progress.is_file() else {"signature": signature, "done": 0, "seconds": 0.0}
    if mark["signature"] != signature:
        raise ValueError(f"Unable to resume changed vectors: {model}/{name}")
    all_vectors = np.load(work, mmap_mode="r+") if mark["done"] else None
    done = mark["done"]
    start = perf_counter()
    for batch in batches(rows[done:], batch_size):
        try:
            vectors = checked_embed(client, model, batch)
        except OSError as error:
            if not isinstance(error, ConnectionError) and getattr(error, "winerror", None) not in (10053, 10054):
                raise
            # The request is read-only and has not advanced the checkpoint.
            print(f"{model} {name}: reconnecting after {error}", file=sys.stderr, flush=True)
            client.connection.close()
            vectors = checked_embed(client, model, batch)
        if all_vectors is None:
            all_vectors = np.lib.format.open_memmap(work, mode="w+", dtype=np.float32,
                                                   shape=(len(rows), vectors.shape[1]))
        all_vectors[done:done + len(batch)] = vectors
        done += len(batch)
        if done % (32 * batch_size) == 0 or done == len(rows):
            all_vectors.flush()
            save(progress, {"signature": signature, "done": done,
                            "seconds": mark["seconds"] + perf_counter() - start})
            print(f"{model} {name}: {done}/{len(rows)} unique inputs", flush=True)
    indices = [row_index[row["rendered"][model]] for row in records]
    partial_output = target.with_suffix(".replace.npy")
    np.save(partial_output, all_vectors[indices])
    del all_vectors
    partial_output.replace(target)
    result = {
        "group": name, "signature": signature, "sha256": digest(target), "bytes": target.stat().st_size,
        "rows": len(records), "unique_inputs": len(rows), "seconds": load(progress)["seconds"],
    }
    save(metadata, result)
    save(report, result)
    work.unlink()
    progress.unlink()
    return result


def collect_models(args, groups, models, concurrent_devices):
    for model in models:
        mode = MODES[model]
        folder = args.work / "vectors" / model
        def report_path(name):
            return args.run / "raw" / "vectors" / model / f"{name}.json"

        pending = [name for name in groups if (not args.groups or name in args.groups) and not report_path(name).is_file()]
        if not pending:
            continue
        stem = f"quality-{model}-remaining" if (folder / "faq.q.json").exists() else f"quality-{model}"
        log_path = args.work / f"{stem}.log"
        if log_path.exists():
            suffix = now().replace(":", "").replace("+", "z").replace(".", "-")
            log_path = args.work / f"{stem}-{suffix}.log"
        with launch(args, model, mode, log_path, quality=True) as (client, ready, cmd):
            config_name = f"{log_path.stem}.json"
            save(args.run / "configs" / config_name,
                 {"device": mode, "ready_s": ready, "command": public_command(cmd),
                  "started_at": now(), "inputs_per_request": 32, "groups": pending,
                  "log_file": log_path.name,
                  "quality_device_lanes": concurrent_devices,
                  "collection_order": "token-length" if model in ("minilm", "fastembed") else "source",
                  "collector_sha256": digest(Path(__file__))})
            for name in pending:
                # Hashing and writing the previous group can outlast keep-alive.
                client.connection.close()
                collect_group(client, model, mode, name, args.work / "prepared", folder, report_path(name), 32)


def quality(args, groups):
    lanes = defaultdict(list)
    for model in args.models_to_run:
        lanes[MODES[model]].append(model)
    if len(lanes) == 1:
        collect_models(args, groups, args.models_to_run, list(lanes))
        return
    # Timing finishes before this stage. Each device still runs one collection
    # server at a time, with independent logs and vector output paths per model.
    concurrent_devices = sorted(lanes)
    errors = []
    with ThreadPoolExecutor(max_workers=len(lanes)) as executor:
        pending = {executor.submit(collect_models, args, groups, models, concurrent_devices): device
                   for device, models in lanes.items()}
        for completed in as_completed(pending):
            try:
                completed.result()
            except Exception as exc:
                print(f"Quality collection on {pending[completed]} failed: {exc}", file=sys.stderr, flush=True)
                errors.append(exc)
    if errors:
        raise ExceptionGroup("One or more quality collection lanes failed", errors)


def selected(prep):
    rng = random.Random(SEED)
    queries = rng.sample(list(jsonl(prep / "faq.q.jsonl.gz")), 128)
    documents = rng.sample(list(jsonl(prep / "faq.d.jsonl.gz")), 256)
    return queries, documents


def time_repetition(args, model, device, trial, queries, docs):
    condition = f"{model}-{device}-{trial}"
    output = args.run / "raw" / "timing" / f"{condition}.json"
    if output.is_file() and load(output).get("status") == "ok":
        return
    log = args.work / "timing-logs" / f"{condition}.log"
    monitor = Monitor()
    result = {"status": "ok", "model": model, "device": device, "trial": trial,
              "started_at": now(), "clock": "perf_counter", "requests": []}
    try:
        with launch(args, model, device, log, monitor=monitor) as (client, ready, cmd):
            result.update(ready_s=ready, command=public_command(cmd))
            for row in queries[:10]:
                checked_embed(client, model, [row])
            for group, batch_group in (("query", batches(queries, 1)), ("document", batches(docs, 8))):
                for batch in batch_group:
                    start = perf_counter()
                    checked_embed(client, model, batch)
                    result["requests"].append({
                        "group": group, "elapsed_s": perf_counter() - start,
                        "tokens": sum(row["tokens"][model] for row in batch), "ids": [row["id"] for row in batch],
                    })
    except Exception as exc:
        message = re.sub(r"(?i)[A-Z]:[\\/]Users[\\/][^\\/\r\n]+", "<user-home>", str(exc))
        result.update(status="error", reason=message)
        if log.is_file():
            tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-12:]
            result["log_tail"] = [re.sub(r"(?i)[A-Z]:[\\/]Users[\\/][^\\/\r\n]+", "<user-home>", line) for line in tail]
    result.update(memory=monitor.memory, ended_at=now())
    save(output, result)
    print(f"Timing {condition}: {result['status']}", flush=True)


def timing(args):
    queries, docs = selected(args.work / "prepared")
    save(args.run / "configs/timing_selection.json",
         {"seed": SEED, "query_ids": [x["id"] for x in queries], "doc_ids": [x["id"] for x in docs]})
    for trial in range(1, 4):
        conditions = [pair for pair in CONDITIONS if pair[0] in args.models_to_run]
        random.Random(SEED + trial).shuffle(conditions)
        for model, device in conditions:
            time_repetition(args, model, device, trial, queries, docs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "quality", "timing", "all"))
    for flag in ("runtime", "models", "minilm", "assets", "data", "work", "run"):
        parser.add_argument("--" + flag, type=Path, required=True)
    parser.add_argument("--torch-overlay", type=Path)
    parser.add_argument("--groups", nargs="+", help="Collect these input groups in this invocation")
    parser.add_argument("--models-to-run", choices=MODES, nargs="+", default=list(MODES))
    args = parser.parse_args()
    for key, value in vars(args).items():
        if isinstance(value, Path):
            setattr(args, key, value.resolve())
    assert_run_writable(args.run)
    manifests = args.run / "manifest.json"
    manifest = load(manifests)
    if manifest["status"] in ("complete", "failed"):
        raise RuntimeError("Collection in a terminal run requires a new run ID")
    save(manifests, dict(manifest, status="running", started_at=manifest.get("started_at") or now()))
    if not (args.run / "configs/environment.json").is_file():
        save_runtime(args, args.run)
    if args.stage in ("prepare", "quality", "all"):
        groups, _, _ = read_tasks(args.data)
        if args.groups and not set(args.groups) <= groups.keys():
            parser.error("Unknown input group")
    if args.stage in ("prepare", "all"):
        prepare(args, groups, args.work / "prepared")
    if args.stage in ("timing", "all"):
        timing(args)
    if args.stage in ("quality", "all"):
        quality(args, groups)


if __name__ == "__main__":
    main()
