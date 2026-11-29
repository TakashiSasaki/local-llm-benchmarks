"""Run preflight or matched period-008 quality captures on the Windows benchmark PC."""

import argparse
from collections import Counter
import json
import msvcrt
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from local_llm_benchmarks import memory_windows as memory
from local_llm_benchmarks.study import ROOT, create_run, load, now, resolve_run, save, sha, snapshot_sources, validate_run
from run_mtp_study import stop_owned_server
from run_tufa15_matched_speed import HIDDEN, Sampling, await_server, check_assets, check_port, command_for, environment

sys.path.insert(0, str(ROOT / "benchmarks"))
from tufa15_matched_speed import Client
from tufa15_matched_quality import (
    CONF, HE_FILE, PERIOD, choose_preflight, evaluate_response, fetch, load_cases, warmups,
)


def resource_check(sample, matrix):
    if sample["available_ram_bytes"] < matrix["minimum_available_ram_bytes"]:
        raise RuntimeError("Insufficient available physical RAM before launch")
    if sample["gpu_used_mib"] is None or sample["gpu_used_mib"] > matrix["maximum_gpu_used_mib"]:
        raise RuntimeError("Dedicated GPU budget unavailable before launch")


def collect_profile(parent, cfg, matrix, pins, condition, cases, grade, preflight):
    family, context = matrix["conditions"][condition]
    if context != cfg["context"]:
        raise ValueError(f"Mismatched slot capacity for {condition}")
    profile = matrix["profiles"][family]
    path = create_run(f"Period 008 {condition} {parent.name.rsplit('-', 1)[-1]}",
                      "tufa15-matched-quality-cell", run_id=parent.name + "-" + condition,
                      period=PERIOD, harness="llama.cpp",
                      config={"parent_run": parent.name, "condition": condition, "family": family,
                              "context": context, "preflight": preflight, "model": profile["model"],
                              "draft_model": profile.get("draft"), "case_count": len(cases)})
    manifest = load(path / "manifest.json")
    manifest.update(status="running", started_at=now())
    save(path / "manifest.json", manifest)
    server = monitor = None
    rows, checks = [], []
    failure = None
    port = matrix["loopback_port"]
    try:
        save(path / "configs/artifacts.json", check_assets(pins, profile))
        check_port(port)
        command = command_for(matrix, condition)
        save(path / "configs/server-command.json", {"args": command})
        baseline = memory.snapshot(os.getpid(), detailed_gpu=True)
        save(path / "configs/baseline-memory.json", baseline)
        resource_check(baseline, matrix)
        with (path / "logs/llama-server.log").open("xb") as stream:
            server = subprocess.Popen(command, cwd=Path(command[0]).parent, stdin=subprocess.DEVNULL,
                                      stdout=stream, stderr=subprocess.STDOUT, creationflags=HIDDEN)
        save(path / "configs/server-process.json", {"pid": server.pid, "started_at": now()})
        monitor = Sampling(path, matrix, server)
        monitor.start()
        client = Client(port, cfg["timeout_seconds"])
        props = await_server(client, server, profile, family, context)
        save(path / "configs/server-props.json", props)
        print(json.dumps({"event": "ready", "run": path.name, "pid": server.pid,
                          "context": context, "build": props["build_info"]}), flush=True)

        for case in warmups() if preflight else warmups()[:1]:
            raw = fetch(client, cfg, family, case, path / "raw" / case.filename)
            check = evaluate_response(cfg, family, case, raw, grade)
            checks.append(check)
            save(path / "summaries/warmups.json", checks)
            if check["reasoning_observed"] is not case.thinking:
                raise ValueError(f"Unexpected native thinking channel in {case.filename}: {check!r}")

        counts = Counter()
        for index, case in enumerate(cases, start=1):
            raw = fetch(client, cfg, family, case, path / "raw" / case.filename)
            row = evaluate_response(cfg, family, case, raw, grade)
            rows.append(row)
            counts[case.suite] += 1
            save(path / "summaries/cases.json", rows)
            if preflight or index == 1 or index % 10 == 0 or index == len(cases):
                print(json.dumps({"event": "answer_saved", "run": path.name, "case": case.id,
                                  "suite": case.suite, "done": index, "planned": len(cases),
                                  "suite_done": dict(counts), "status": row["http_status"],
                                  "seconds": round(row["seconds"], 3)}), flush=True)
    except Exception as error:
        failure = repr(error)
    finally:
        try:
            if monitor:
                monitor.stop()
        except Exception as error:
            failure = failure or repr(error)
        finally:
            shutdown = stop_owned_server(server, False)
        hits = monitor.hits if monitor else []
        if hits:
            failure = "Resource guard: " + hits[-1]["reason"]
        save(path / "configs/cleanup.json", {"server_stopped": server is None or server.poll() is not None,
                                              "shutdown": shutdown, "resource_guard": hits})
        summary = {"outcome": "partial" if failure else "collected", "completed_cases": len(rows),
                   "planned_cases": len(cases), "preflight": preflight,
                   "reason": failure, "condition": condition, "warmups": checks}
        save(path / "summary.json", summary)
        manifest.update(status="failed" if failure else "complete", completed_at=now())
        if failure:
            manifest["error"] = failure
        save(path / "manifest.json", manifest)
        print(json.dumps({"event": "profile_end", "run": path.name, **summary}), flush=True)
    return {"run": path.name, "condition": condition, **summary}


def validate_preflight(run_id, fingerprints, profiles):
    prior = resolve_run(run_id)
    manifest = validate_run(prior)
    summary = load(prior / "summary.json")
    if manifest["status"] != "complete" or summary["preflight"] is not True:
        raise ValueError("A complete preflight is required")
    if load(prior / "configs/input-fingerprints.json") != fingerprints:
        raise ValueError("Preflight input fingerprints differ")
    by_condition = {row["condition"]: row for row in summary["profiles"]}
    if any(by_condition[profile]["outcome"] != "collected" for profile in profiles):
        raise ValueError("The requested profile was not preflighted")


def run(args):
    cfg = load(CONF)
    matrix = load(ROOT / cfg["source_matrix"])
    cases, grade, fingerprints = load_cases(cfg, args.heplus_data)
    profiles = args.only or cfg["profile_order"]
    if len(set(profiles)) != len(profiles) or not set(profiles) <= set(cfg["profile_order"]):
        raise ValueError("Unknown or repeated comparison profile")
    if args.preflight:
        cases = choose_preflight(cases)
    else:
        if not args.preflight_run:
            raise ValueError("Specify the completed --preflight-run for measurement")
        validate_preflight(args.preflight_run, fingerprints, profiles)
    pins_path = ROOT / matrix["artifact_verification"]
    pins = load(pins_path)
    parent = create_run("Period 008 quality preflight" if args.preflight else "Period 008 matched quality collection",
                        "tufa15-matched-quality", run_id=args.run_id, period=PERIOD, harness="llama.cpp",
                        config={"preflight": args.preflight, "preflight_run": args.preflight_run,
                                "profiles": profiles, "cases_per_profile": len(cases),
                                "comparison_sha256": sha(CONF), "artifact_inventory_sha256": sha(pins_path),
                                "humaneval_plus_data_sha256": sha(args.heplus_data)})
    save(parent / "configs/input-fingerprints.json", fingerprints)
    save(parent / "configs/case-order.json", [{"suite": case.suite, "id": case.id} for case in cases])
    save(parent / "configs/environment.json", environment())
    snapshot_sources(parent)
    manifest = load(parent / "manifest.json")
    manifest.update(status="running", started_at=now())
    save(parent / "manifest.json", manifest)
    results = []
    try:
        for profile in profiles:
            results.append(collect_profile(parent, cfg, matrix, pins, profile, cases, grade, args.preflight))
            save(parent / "summaries/progress.json", results)
    finally:
        complete = len(results) == len(profiles) and all(row["outcome"] == "collected" for row in results)
        save(parent / "summary.json", {"preflight": args.preflight, "outcome": "collected" if complete else "partial",
                                       "profiles": results, "expected_cases": len(cases) * len(profiles),
                                       "completed_cases": sum(row["completed_cases"] for row in results)})
        manifest.update(status="complete" if complete else "failed", completed_at=now())
        save(parent / "manifest.json", manifest)
    return 0 if complete else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--preflight-run")
    parser.add_argument("--only", nargs="+")
    parser.add_argument("--heplus-data", type=Path, default=HE_FILE)
    args = parser.parse_args()
    lock_path = ROOT / ".local/period-007-server.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            return run(args)
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


if __name__ == "__main__":
    sys.exit(main())
