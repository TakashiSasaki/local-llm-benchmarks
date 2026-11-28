"""Recompute the period-007 fixed-output comparisons from the saved raw runs."""

import argparse
import itertools
import json
import pathlib
import statistics
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "benchmarks")]
from local_llm_benchmarks.study import load, resolve_run, save, sha, validate_run
from tufa15_matched_speed import SAMPLER, verify_trace

PERIOD = ROOT / "experiments/period-007"
PRIMARY = ("qwen-64k", "stock-64k", "5l-64k")
OPERATING = ("qwen-64k", "stock-128k", "5l-128k")
CAPACITY_PAIRS = (("stock-64k", "stock-128k"), ("5l-64k", "5l-128k"))
METRICS = ("seconds", "ttft", "prefill_tok_s", "decode_tok_s")


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def resources(samples, paging):
    gpu = [s["gpu_used_mib"] for s in samples if s.get("gpu_used_mib") is not None]
    ram = [s["available_ram_bytes"] for s in samples if s.get("available_ram_bytes") is not None]
    page_rates = [s["values"]["pages_input_per_second"] for s in paging
                  if s["values"] and s["values"].get("pages_input_per_second") is not None]
    return {"peak_dedicated_gpu_mib": max(gpu) if gpu else None,
            "min_available_ram_bytes": min(ram) if ram else None,
            "memory_samples": len(samples), "valid_gpu_samples": len(gpu),
            "valid_ram_samples": len(ram), "paging_samples": len(page_rates),
            "peak_pages_input_per_second": max(page_rates) if page_rates else None}


def option(command, key):
    return command[command.index(key) + 1]


def read_cell(cell, fixture, matrix, source_run):
    folder = resolve_run(cell["run"])
    manifest = validate_run(folder)
    config = manifest["config"]
    assert config["condition"] == cell["condition"] and config["repeat"] == cell["repeat"]
    assert config["workload_order"] == cell["cases"] and config["source_run"] == source_run
    clean = load(folder / "configs/cleanup.json")
    assert clean["server_stopped"]
    summary = load(folder / "summary.json")
    assert cell["status"] == manifest["status"] == "complete" and summary["outcome"] == "passed"
    assert not clean["resource_guard"]
    condition = cell["condition"]
    family, context = matrix["conditions"][condition]
    profile = matrix["profiles"][family]
    assert context == config["context"] == summary["context"]
    props = load(folder / "configs/server-props.json")
    assert props["total_slots"] == 1 and props["default_generation_settings"]["n_ctx"] == context
    assert props["build_info"] == profile["build"] and props["model_alias"] == family
    command = load(folder / "configs/server-command.json")["args"]
    assert int(option(command, "-c")) == context and option(command, "--host") == "127.0.0.1"
    assert option(command, "--spec-type") == ("draft-mtp" if profile.get("draft") else "none")
    process = load(folder / "configs/server-process.json")
    pins = load(folder / "configs/artifacts.json")
    samples = [load(folder / "configs/baseline-memory.json"), *read_jsonl(folder / "logs/memory.jsonl")]
    paging = read_jsonl(folder / "logs/windows-counters.jsonl")
    assert len(samples) > 2 and all(a["monotonic"] <= b["monotonic"] for a, b in zip(samples, samples[1:]))
    run_resource = resources(samples, paging)
    assert all(run_resource[field] is not None for field in ("peak_dedicated_gpu_mib", "min_available_ram_bytes"))
    warmup = verify_trace(load(folder / "raw/warmup.json"))
    assert warmup == summary["warmup"]
    assert [x["case"] for x in summary["cases"]] == cell["cases"]
    rows = {}
    for expected in summary["cases"]:
        name = expected["case"]
        raw = load(folder / "raw" / f"{name}.json")
        assert raw["event_elapsed_seconds"]
        row = verify_trace(raw)
        assert expected == row and raw["user_text"] == fixture["cases"][name]["text"]
        assert all(raw["request"][key] == value for key, value in SAMPLER.items())
        assert row["output"] == fixture["cases"][name]["output"]
        start = row["start_monotonic"]
        end = start + row["seconds"]
        used_samples = [s for s in samples if start <= s["monotonic"] <= end]
        used_pages = [s for s in paging if start <= s["monotonic"] <= end]
        assert row["seconds"] > 0 and 0 < row["ttft"] <= row["seconds"]
        vals = row["timings"]
        assert vals["prompt_per_second"] > 0 and vals["predicted_per_second"] > 0
        row.update(prefill_tok_s=vals["prompt_per_second"], decode_tok_s=vals["predicted_per_second"],
                   streamed_output_ids=sum(len(event.get("tokens") or []) for event in raw["events"]),
                   resource=resources(used_samples, used_pages))
        rows[name] = row
    draft = sum(row["timings"].get("draft_n", 0) for row in rows.values())
    accepted = sum(row["timings"].get("draft_n_accepted", 0) for row in rows.values())
    assert (0 < accepted <= draft) if profile.get("draft") else draft == accepted == 0
    return {"run": cell["run"], "repeat": cell["repeat"], "position": cell["position"], "pid": process["pid"],
            "started_at": process["started_at"], "command": command, "resource": run_resource,
            "pins": pins, "cases": rows, "draft": draft, "accepted": accepted}


def distribution(values):
    return {"median": statistics.median(values), "min": min(values), "max": max(values)}


def compare_pair(a, b, rows, fixture):
    output = {"numerator": a, "denominator": b, "cases": {}}
    for case in fixture["cases"]:
        by_repeat = []
        for x, y in zip(rows[a], rows[b], strict=True):
            assert x["repeat"] == y["repeat"]
            seconds_x, seconds_y = x["cases"][case]["seconds"], y["cases"][case]["seconds"]
            by_repeat.append({"repeat": x["repeat"], "seconds_ratio": seconds_x / seconds_y})
        ratios = [x["seconds_ratio"] for x in by_repeat]
        output["cases"][case] = {"ratios": by_repeat, "median_and_range": distribution(ratios),
                                 "numerator_faster": sum(ratio < 1 for ratio in ratios),
                                 "denominator_faster": sum(ratio > 1 for ratio in ratios),
                                 "tied": sum(ratio == 1 for ratio in ratios)}
    return output


def read_block(run_id, matrix_hash, fixture_hash):
    parent = resolve_run(run_id)
    manifest = validate_run(parent)
    config = manifest["config"]
    assert manifest["status"] == "complete" and config["phase"] == "confirmation"
    assert config["matrix_sha256"] == matrix_hash
    assert config["fixture_sha256"] == fixture_hash == sha(parent / "configs/fixture.json")
    summary = load(parent / "summary.json")
    assert summary["phase"] == "confirmation"
    assert all(cell["status"] in {"complete", "failed"} for cell in summary["cells"])
    assert set(summary["child_runs"]) == {cell["run"] for cell in summary["cells"]}
    rounds = {}
    for cell, planned in zip(summary["cells"], config["order"], strict=True):
        for key in ("condition", "repeat", "cases", "run"):
            assert cell[key] == planned[key]
        rounds.setdefault(cell["repeat"], []).append(cell)
    assert (summary["outcome"] == "passed") == all(c["status"] == "complete" for c in summary["cells"])
    return config, rounds


def summarize(run_id, repair_runs=()):
    parent = resolve_run(run_id)
    matrix = load(parent / "configs/matrix.json")
    assert matrix == load(PERIOD / "configs/matrix.json")
    matrix_hash = sha(PERIOD / "configs/matrix.json")
    fixture_hash = sha(ROOT / matrix["frozen_fixture"])
    fixture = load(parent / "configs/fixture.json")
    original_config, original = read_block(run_id, matrix_hash, fixture_hash)
    assert not original_config.get("repair_from") and list(original) == [1, 2, 3, 4, 5]
    conditions = set(matrix["conditions"])
    blocks = {run_id: original}
    selections = {}
    incomplete = []

    for block_id in (run_id, *repair_runs):
        if block_id != run_id:
            assert block_id not in blocks
            repaired_config, rounds = read_block(block_id, matrix_hash, fixture_hash)
            repaired = blocks[repaired_config["repair_from"]]
            assert set(rounds) == {rep for rep, group in repaired.items()
                                   if any(row["status"] != "complete" for row in group)}
            blocks[block_id] = rounds
        for repeat, group in blocks[block_id].items():
            assert len(group) == len(conditions) and {row["condition"] for row in group} == conditions
            assert [(r["condition"], r["cases"]) for r in group] == [
                (r["condition"], r["cases"]) for r in original[repeat]]
            failed = [row for row in group if row["status"] != "complete"]
            if not failed:
                assert repeat not in selections, "A successful round already exists"
                selections[repeat] = block_id
            else:
                failures = []
                for row in failed:
                    evidence = resolve_run(row["run"])
                    assert validate_run(evidence)["status"] == "failed"
                    assert load(evidence / "configs/cleanup.json")["server_stopped"]
                    failures.append({"run": row["run"], "reason": load(evidence / "summary.json")["reason"]})
                incomplete.append({"source": block_id, "repeat": repeat, "failures": failures})

    assert set(selections) == set(original), "A valid five-condition round is missing"
    rows = {name: [] for name in matrix["conditions"]}
    for repeat in sorted(selections):
        selected = selections[repeat]
        for index, cell in enumerate(blocks[selected][repeat]):
            enriched = {**cell, "position": index + 1}
            rows[cell["condition"]].append(read_cell(enriched, fixture, matrix, selected))
    assert len({(r["pid"], r["started_at"]) for cs in rows.values() for r in cs}) == 25
    per_condition = {}
    for condition, trials in rows.items():
        assert len(trials) == 5
        assert set(r["position"] for r in trials) == set(range(1, 6))
        assert all(t["command"] == trials[0]["command"] and t["pins"] == trials[0]["pins"] for t in trials)
        assert all(len(r["cases"]) == 4 for r in trials)
        configuration = {"context": matrix["conditions"][condition][1],
                         "profile": matrix["profiles"][matrix["conditions"][condition][0]],
                         "cases": {}, "repeat_runs": trials}
        for case in fixture["cases"]:
            data = [row["cases"][case] for row in trials]
            assert len({d["prompt_sha256"] for d in data}) == 1
            stats = {metric: distribution([row[metric] for row in data]) for metric in METRICS}
            configuration["cases"][case] = {"actual_input": data[0]["input"], "actual_output": data[0]["output"],
                                            "medians_and_ranges": stats}
        peaks = [t["resource"]["peak_dedicated_gpu_mib"] for t in trials]
        available = [t["resource"]["min_available_ram_bytes"] for t in trials]
        configuration.update(peak_dedicated_gpu_mib=max(peaks), min_available_ram_bytes=min(available),
                             dedicated_gpu_peak_by_repeat=peaks, available_ram_min_by_repeat=available,
                             draft_tokens=sum(t["draft"] for t in trials), accepted_tokens=sum(t["accepted"] for t in trials))
        per_condition[condition] = configuration
    for a, b in CAPACITY_PAIRS:
        command_a, command_b = rows[a][0]["command"], rows[b][0]["command"][:]
        context_index = command_b.index("-c") + 1
        command_b[context_index] = "65536"
        assert command_a == command_b and rows[a][0]["pins"] == rows[b][0]["pins"]
        assert all(rows[a][0]["cases"][case]["prompt_sha256"] == rows[b][0]["cases"][case]["prompt_sha256"]
                   for case in fixture["cases"])
    pairs = (*itertools.combinations(PRIMARY, 2), *itertools.combinations(OPERATING, 2), *CAPACITY_PAIRS)
    mismatches = [{"run": t["run"], "case": name, "generated": row["output"],
                   "streamed_output_ids": row["streamed_output_ids"]}
                  for trials in rows.values() for t in trials for name, row in t["cases"].items()
                  if row["output"] != row["streamed_output_ids"]]
    attempts = sum(len(group) for block in blocks.values() for group in block.values())
    return {"source": run_id, "repair_runs": list(repair_runs), "selected_source_by_repeat": {
                str(repeat): selections[repeat] for repeat in sorted(selections)},
            "incomplete_rounds": incomplete, "attempted_launches": attempts,
            "stream_id_count_differences": mismatches,
            "repeats_per_condition": 5, "independent_launches": 25, "measured_requests": 100,
            "fixture_sha256": fixture_hash, "cases": list(fixture["cases"]),
            "profiles": per_condition,
            "paired_comparisons": [compare_pair(a, b, rows, fixture) for a, b in pairs]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run")
    parser.add_argument("--repair", action="append", default=[], help="Repeat for each timing repair block")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--report", type=pathlib.Path, help="Write full regenerated JSON")
    target.add_argument("--verify-report", type=pathlib.Path, help="Check full regenerated JSON against an archive")
    args = parser.parse_args()
    result = summarize(args.run, args.repair)
    if args.report:
        save(args.report, result)
    if args.verify_report:
        assert result == load(args.verify_report), "Saved report does not match the raw evidence"
    print(json.dumps({"run": args.run, "independent_launches": result["independent_launches"],
                      "measured_requests": result["measured_requests"],
                      "profiles": list(result["profiles"])}, ensure_ascii=False))
