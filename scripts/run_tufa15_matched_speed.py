"""Run the preflight or timed blocks for the period-007 tufa15 comparison."""

import argparse
import ctypes
import json
import msvcrt
import os
import pathlib
import platform
import random
import re
import shutil
import socket
import subprocess
import sys
import threading
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from local_llm_benchmarks import memory_windows as memory
from local_llm_benchmarks.study import ROOT, create_run, load, now, resolve_run, save, sha, snapshot_sources, validate_run
from run_mtp_study import stop_owned_server

sys.path.insert(0, str(ROOT / "benchmarks"))
from tufa15_matched_speed import Client, calibrate, collect_case, freeze_inputs, text_hash

PERIOD = "period-007"
MATRIX = ROOT / "experiments" / PERIOD / "configs/matrix.json"
HOST_ROOT = pathlib.Path("C:/LocalLLM")
HIDDEN = subprocess.CREATE_NO_WINDOW


def check_assets(pins, profile):
    build = profile["build"].split("-")[0]
    model_names = {profile[key] for key in ("model", "draft") if key in profile}
    paths = ["models/" + name for name in sorted(model_names)]
    runtime = f"bin/{build}-cuda12.4/"
    paths.extend(name for name in pins if name.startswith(runtime))
    if runtime + "llama-server.exe" not in paths:
        raise ValueError("Missing runtime fingerprint")
    selected = {}
    for name in paths:
        st = (HOST_ROOT / name).stat()
        entry = pins[name]
        if (entry["bytes"], entry["mtime_ns"]) != (st.st_size, st.st_mtime_ns):
            raise ValueError(f"Artifact changed after fingerprinting: {name}")
        selected[name] = entry
    return selected


def command_for(matrix, condition):
    family, context = matrix["conditions"][condition]
    profile = matrix["profiles"][family]
    build = profile["build"].split("-")[0]
    runtime = HOST_ROOT / "bin" / f"{build}-cuda12.4" / "llama-server.exe"
    cache = "f16" if "draft" in profile else "q8_0"
    command = [str(runtime), "-m", str(HOST_ROOT / "models" / profile["model"]),
               "--host", "127.0.0.1", "--port", str(matrix["loopback_port"]), "--alias", family,
               "--device", "CUDA0", "-ngl", "all", "-t", "8", "-tb", "8", "-np", "1", "-c", str(context),
               "-ctk", cache, "-ctv", cache, "-ub", "512", "--cache-ram", "0", "--jinja", "--perf",
               "--fit", "off", "--no-context-shift", "--reasoning-format", "deepseek", "--reasoning-budget", "-1"]
    if "draft" in profile:
        command.extend(["-b", "2048", "-fa", "auto", "-n", "-1", "--load-mode", "none",
                        "--spec-type", "draft-mtp", "--override-tensor",
                        r"^per_layer_token_embd\.weight$=CPU,.*=CUDA0", "--spec-draft-model",
                        str(HOST_ROOT / "models" / profile["draft"]), "--spec-draft-ngl", "all",
                        "--spec-draft-override-tensor", ".*=CUDA0", "--spec-draft-n-max", "3"])
    else:
        command.extend(profile["args"])
    return command + ["--log-verbosity", "4"]


def environment():
    def capture(args):
        return subprocess.check_output(args, creationflags=HIDDEN).decode("utf-8", "replace").strip()
    power = ctypes.create_string_buffer(12)
    ac = int(power.raw[0]) if ctypes.windll.kernel32.GetSystemPowerStatus(power) else None
    nvidia = capture(["nvidia-smi", "--query-gpu=name,driver_version,memory.total",
                      "--format=csv,noheader,nounits"])
    return {"captured_at": now(), "host": platform.node(), "os": platform.platform(),
            "logical_cpus": os.cpu_count(), "python": sys.version, "gpu": nvidia,
            "ac_line_status": ac, "power_scheme_guid": re.search(
                r"[0-9a-fA-F-]{36}", capture(["powercfg", "/GETACTIVESCHEME"])).group(0),
            "cpu": capture(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                            "(Get-CimInstance Win32_Processor).Name"])}


def check_port(port):
    with socket.socket() as sock:
        sock.settimeout(2)
        if sock.connect_ex(("127.0.0.1", port)) == 0:
            raise RuntimeError(f"Loopback port {port} is occupied")
    active = subprocess.check_output(["tasklist.exe", "/NH", "/FO", "CSV", "/FI", "IMAGENAME eq llama-server.exe"],
                                     creationflags=HIDDEN)
    if b'"llama-server.exe"' in active.lower():
        raise RuntimeError("Another llama-server is still running")


class Sampling:
    def __init__(self, path, matrix, server):
        self.path, self.matrix, self.server = path, matrix, server
        self.stop_request = threading.Event()
        self.hits = []
        self.fast = threading.Thread(target=self.sample_memory, daemon=True)
        self.slow = threading.Thread(target=self.sample_paging, daemon=True)

    def start(self):
        self.fast.start()
        self.slow.start()

    def stop(self):
        self.stop_request.set()
        self.fast.join(timeout=8)
        self.slow.join(timeout=8)
        if self.fast.is_alive() or self.slow.is_alive():
            raise RuntimeError("Resource monitor did not stop")

    def sample_memory(self):
        low, high = 0, 0
        with (self.path / "logs/memory.jsonl").open("w", encoding="utf-8") as log:
            while not self.stop_request.is_set():
                start = time.monotonic()
                sample = memory.snapshot(self.server.pid, detailed_gpu=True)
                log.write(json.dumps(sample) + "\n")
                log.flush()
                low = low + 1 if sample["available_ram_bytes"] < self.matrix["minimum_available_ram_bytes"] else 0
                gpu = sample["gpu_used_mib"]
                high = high + 1 if gpu is not None and gpu > self.matrix["maximum_gpu_used_mib"] else 0
                if max(low, high) >= self.matrix["resource_samples_to_stop"]:
                    self.hits.append({"at": now(), "reason": "available_ram" if low >= high else "dedicated_vram",
                                      "last_sample": sample})
                    if self.server.poll() is None:
                        self.server.terminate()
                    return
                self.stop_request.wait(max(0, 1 - (time.monotonic() - start)))

    def sample_paging(self):
        with (self.path / "logs/windows-counters.jsonl").open("w", encoding="utf-8") as log:
            while not self.stop_request.is_set():
                start = time.monotonic()
                data = memory.windows_counters(self.server.pid)
                log.write(json.dumps({"monotonic": start, "values": data}) + "\n")
                log.flush()
                self.stop_request.wait(max(0, 8 - (time.monotonic() - start)))


def await_server(client, server, profile, family, context):
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError(f"Owned server exited during startup: {server.returncode}")
        try:
            if client.json("/health", timeout=3)["status"] == "ok":
                break
        except OSError:
            pass
        time.sleep(0.5)
    else:
        raise TimeoutError("Timed out waiting for owned server")
    props = client.json("/props")
    slots = props["total_slots"]
    served = props["default_generation_settings"]["n_ctx"]
    if (props["build_info"], props["model_alias"], slots, served) != (profile["build"], family, 1, context):
        raise ValueError(f"Unexpected served build, alias, slots or context: {props['build_info']}, "
                         f"{props['model_alias']}, {slots}, {served}")
    # Keep the engine's reported settings. Its slot/task state is measured independently below.
    return {key: props[key] for key in ("build_info", "model_alias", "total_slots", "default_generation_settings")}


def run_cell(parent, matrix, pins, cell, fixture, blueprint, preflight):
    family, context = matrix["conditions"][cell["condition"]]
    profile = matrix["profiles"][family]
    path = create_run(f"Period 007 {cell['condition']} {cell['repeat']}", "tufa15-matched-speed-cell",
                      run_id=cell["run"], period=PERIOD, harness="llama.cpp",
                      config={"source_run": parent.name, "condition": cell["condition"],
                              "repeat": cell["repeat"], "model_file": profile["model"],
                              "draft_file": profile.get("draft"), "context": context, "family": family,
                              "workload_order": cell["cases"], "phase": "preflight" if preflight else "confirmation"})
    manifest = load(path / "manifest.json")
    manifest.update(status="running", started_at=now())
    save(path / "manifest.json", manifest)
    port = matrix["loopback_port"]
    server, samples, calibration, warmup = None, None, None, None
    rows = []
    failure = None
    try:
        save(path / "configs/artifacts.json", check_assets(pins, profile))
        check_port(port)
        command = command_for(matrix, cell["condition"])
        save(path / "configs/server-command.json", {"args": command})
        baseline = memory.snapshot(os.getpid(), detailed_gpu=True)
        save(path / "configs/baseline-memory.json", baseline)
        if baseline["available_ram_bytes"] < matrix["minimum_available_ram_bytes"] or (
            baseline["gpu_used_mib"] is None or baseline["gpu_used_mib"] > matrix["maximum_gpu_used_mib"]
        ):
            raise RuntimeError("Resource budget was unavailable before launch")
        start = time.monotonic()
        with (path / "logs/llama-server.log").open("wb") as log:
            server = subprocess.Popen(command, cwd=pathlib.Path(command[0]).parent, stdin=subprocess.DEVNULL,
                                      stdout=log, stderr=subprocess.STDOUT, creationflags=HIDDEN)
        save(path / "configs/server-process.json", {"pid": server.pid, "started_monotonic": start, "started_at": now()})
        samples = Sampling(path, matrix, server)
        samples.start()
        client = Client(port, matrix["timeout_seconds"])
        props = await_server(client, server, profile, family, context)
        save(path / "configs/server-props.json", props)
        save(path / "configs/server-ready.json", {"seconds": time.monotonic() - start, "at": now()})
        warmup = collect_case(client, "warmup", blueprint["warmup"], path / "raw/warmup.json")
        if preflight and context == 65536:
            calibration = calibrate(client, blueprint, path / "summaries/calibration.json")
        if preflight and context == 131072:
            counts = {}
            for name, workload in fixture["cases"].items():
                _, tokens = client.render(workload["text"])
                if len(tokens) + workload["output"] > 65536:
                    raise ValueError(f"128K profile exceeded shared workload budget: {name}")
                counts[name] = len(tokens)
            save(path / "summaries/frozen-input-check.json", counts)
        if not preflight:
            for name in cell["cases"]:
                row = collect_case(client, name, fixture["cases"][name], path / f"raw/{name}.json")
                rows.append(row)
                save(path / "summaries/cases.json", rows)
                print(json.dumps({"event": "workload_complete", "run": path.name, **row}), flush=True)
        evidence = [warmup] if preflight else rows
        draft = sum(row["timings"].get("draft_n", 0) for row in evidence)
        accepted = sum(row["timings"].get("draft_n_accepted", 0) for row in evidence)
        if "draft" in profile and (draft <= 0 or accepted <= 0):
            raise ValueError("Drafting and acceptance were not both observed with MTP enabled")
        if "draft" not in profile and (draft or accepted):
            raise ValueError("Unexpected draft generation with MTP disabled")
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        failure = repr(error)
    finally:
        try:
            if samples:
                samples.stop()
        finally:
            shutdown = stop_owned_server(server, False)
            hits = samples.hits if samples else []
            save(path / "configs/cleanup.json", {"shutdown": shutdown, "resource_guard": hits,
                                                  "server_stopped": server is None or server.poll() is not None})
        if hits:
            failure = "Resource guard: " + hits[-1]["reason"]
        if sys.exc_info()[0] is not None and failure is None:
            failure = repr(sys.exc_info()[1])
        summary = {"outcome": "partial" if failure else "passed", "reason": failure, "warmup": warmup, "cases": rows,
                   "condition": cell["condition"], "repeat": cell["repeat"], "context": context}
        save(path / "summary.json", summary)
        manifest.update(status="failed" if failure else "complete", completed_at=now())
        if failure:
            manifest["error"] = failure
        save(path / "manifest.json", manifest)
    return manifest["status"], calibration


def queue(matrix, blueprint, run_id, preflight):
    names = list(matrix["conditions"])
    case_names = [row[0] for row in blueprint["cases"]]
    if preflight:
        return [{"condition": name, "repeat": 0, "cases": [],
                 "run": f"{run_id}-{name}", "status": "queued"} for name in names]
    rng = random.Random(matrix["order_seed"])
    rng.shuffle(names)
    rng.shuffle(case_names)
    order = []
    for repeat in range(matrix["repeats"]):
        conditions = names[repeat:] + names[:repeat]
        index = repeat % len(case_names)
        cases = case_names[index:] + case_names[:index]
        order.extend({"condition": name, "repeat": repeat + 1, "cases": cases,
                      "run": f"{run_id}-{name}-r{repeat+1}", "status": "queued"} for name in conditions)
    return order


def run(args):
    matrix = load(MATRIX)
    preflight = args.phase == "preflight"
    blueprint = load(ROOT / matrix["input_design"])
    pin_path = pathlib.Path(args.pins) if args.pins else ROOT / matrix["artifact_verification"]
    pins = load(pin_path)
    fixture_path = ROOT / matrix["frozen_fixture"]
    fixture = None if preflight else load(fixture_path)
    if fixture:
        for name, _, output in blueprint["cases"]:
            case = fixture["cases"][name]
            if case["output"] != output or case["text_sha256"] != text_hash(case["text"]):
                raise ValueError("Frozen fixture differs from the declared case")
    order = queue(matrix, blueprint, args.id, preflight)
    if args.repair_from:
        if preflight:
            raise ValueError("Only timed blocks can be repeated")
        source = resolve_run(args.repair_from)
        recorded = validate_run(source)
        source_summary = load(source / "summary.json")
        if (recorded["status"], recorded["config"]["phase"]) != ("complete", "confirmation"):
            raise ValueError("The previous timing block must be terminal")
        if recorded["config"]["fixture_sha256"] != sha(fixture_path) or recorded["config"]["matrix_sha256"] != sha(MATRIX):
            raise ValueError("The prior timing block used different inputs or configuration")
        repeats = {cell["repeat"] for cell in source_summary["cells"] if cell["status"] != "complete"}
        if not repeats:
            raise ValueError("No incomplete rounds in the source")
        order = [cell for cell in order if cell["repeat"] in repeats]
    if args.only:
        if not preflight:
            raise ValueError("A specified profile is supported for preflight only")
        order = [cell for cell in order if cell["condition"] in args.only]
        if len(order) != len(args.only):
            raise ValueError("Unknown or repeated preflight condition")
    calibrations = {}
    for name, run_name in (pair.split("=", 1) for pair in args.calibration):
        if not preflight or name not in matrix["profiles"]:
            raise ValueError("Previous calibration is for a model family in preflight only")
        source = ROOT / "runs" / run_name
        previous = load(source / "manifest.json")
        if previous["status"] != "complete" or previous["config"]["family"] != name:
            raise ValueError("Previous calibration is not from a successful profile preflight")
        calibrations[name] = load(source / "summaries/calibration.json")
    if preflight and fixture_path.is_file():
        fixture = load(fixture_path)
    parent = create_run("Period 007 matched inference speed " + args.phase, "tufa15-matched-speed",
                        run_id=args.id, period=PERIOD, harness="llama.cpp",
                        config={"phase": args.phase, "matrix_sha256": sha(MATRIX),
                                "blueprint_sha256": sha(ROOT / matrix["input_design"]),
                                "fixture_sha256": sha(fixture_path) if fixture else None,
                                "previous_calibrations": args.calibration, "repair_from": args.repair_from,
                                "order": order})
    snapshot_sources(parent)
    save(parent / "configs/matrix.json", matrix)
    save(parent / "configs/environment.json", environment())
    save(parent / "configs/artifacts.json", pins)
    if fixture:
        shutil.copyfile(fixture_path, parent / "configs/fixture.json")
    manifest = load(parent / "manifest.json")
    manifest.update(status="running", started_at=now())
    save(parent / "manifest.json", manifest)
    progress = parent / "summaries/progress.json"
    save(progress, order)
    try:
        for cell in order:
            if preflight and fixture is None and cell["condition"].endswith("128k"):
                fixture = freeze_inputs(blueprint, calibrations)
                save(parent / "configs/fixture.json", fixture)
            cell.update(status="running", started_at=now())
            save(progress, order)
            print(json.dumps({"event": "cell_start", **cell}), flush=True)
            status, calibration = run_cell(parent, matrix, pins, cell, fixture, blueprint, preflight)
            if calibration:
                family = matrix["conditions"][cell["condition"]][0]
                calibrations[family] = calibration
            cell.update(status=status, ended_at=now())
            save(progress, order)
            print(json.dumps({"event": "cell_end", **cell}), flush=True)
            if preflight and status != "complete":
                break
        if preflight and len(calibrations) == len(matrix["profiles"]) and fixture is None:
            fixture = freeze_inputs(blueprint, calibrations)
            save(parent / "configs/fixture.json", fixture)
        outcome = "passed" if all(cell["status"] == "complete" for cell in order) else "partial"
        manifest.update(status="complete", completed_at=now())
    except BaseException as error:
        outcome = "partial"
        manifest.update(status="failed", error=repr(error), completed_at=now())
        raise
    finally:
        save(parent / "summary.json", {"outcome": outcome, "cells": order,
                                      "child_runs": [c["run"] for c in order if c["status"] != "queued"],
                                      "phase": args.phase})
        save(parent / "manifest.json", manifest)
    return outcome


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("preflight", "confirmation"))
    parser.add_argument("--id", required=True)
    parser.add_argument("--pins")
    parser.add_argument("--repair-from", help="Repeat entire incomplete rounds of the terminal timing block")
    parser.add_argument("--only", action="append")
    parser.add_argument("--calibration", action="append", default=[], metavar="FAMILY=RUN_ID")
    args = parser.parse_args()
    lock_path = ROOT / ".local/period-007-server.lock"
    lock_path.parent.mkdir(exist_ok=True)
    with lock_path.open("ab") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        sys.exit(run(args) != "passed")
