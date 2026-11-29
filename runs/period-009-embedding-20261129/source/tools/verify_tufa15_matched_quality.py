"""Replay the matched quality comparison from saved, pinned inference and EvalPlus evidence."""

import argparse
import base64
from collections import Counter
import gzip
import hashlib
from itertools import combinations
import json
from pathlib import Path
import statistics
import sys

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / folder) for folder in ("src", "benchmarks", "scripts")]
from local_llm_benchmarks.study import ROOT, load, resolve_run, save, sha, validate_run
from run_tufa15_matched_speed import command_for
from score_tufa15_humaneval_plus import (
    TASK_IDS, completion, grade_official, proof, sample_bytes, serial_bytes,
)
from tufa15_matched_quality import CONF, HE_FILE, PERIOD, choose_preflight, evaluate_response, load_cases, warmups

LABELS = {"qwen-64k": "Qwen3.6 IQ3_M", "stock-64k": "従来版Gemma", "5l-64k": "5L-FT12"}
SUITES = {"humaneval_plus": "HumanEval+",
          "bfcl": "BFCL", "gsm8k_off": "GSM8K 思考OFF", "gsm8k_on": "GSM8K 思考ON",
          "document_short": "日本語文書・短縮", "document_long": "日本語文書・約60K"}


def require(ok, error):
    if not ok:
        raise ValueError(error)


def vm_run(run_id):
    path = resolve_run(run_id)
    m = validate_run(path)
    s = load(path / "summary.json")
    require((m["period"], m["status"], m["kind"], m["benchmark"]) ==
            (PERIOD, "complete", "replay", "tufa15-human-eval-plus-scoring"), f"Invalid VM result {run_id}")
    launch, exited = (load(path / "logs" / name) for name in ("launch.json", "exit.json"))
    args = launch["args"]
    require(exited == {"pid": launch["pid"], "returncode": 0} and args[args.index("-nic") + 1] == "none"
            and any(arg.endswith("format=raw,if=virtio,readonly=on") for arg in args)
            and not any(arg in args for arg in ("-virtfs", "-fsdev", "-netdev")), f"Invalid VM isolation {run_id}")
    serial = (path / "logs/serial.log").read_bytes()
    python, sanit_hash = proof(serial)
    evaluator = load(path / "configs/evaluator.json")
    require(python == evaluator["python"] == s["guest_python"] and sanit_hash == s["sanitized_sha256"],
            f"VM output identity mismatch in {run_id}")
    require(sha(path / "workspace/samples.jsonl") == s["input_sha256"], f"VM input digest changed: {run_id}")
    require(sha(path / "source/evaluate-chat.yaml") == evaluator["cloud_config_sha256"], f"VM recipe changed: {run_id}")
    require(sha(path / "source/run_lfm3_vm.py") == evaluator["launch_recipe_sha256"], f"VM launcher changed: {run_id}")
    return path, m, s, serial, evaluator


def pilot_check(run_id, preflight_paths):
    path, m, s, serial, _ = vm_run(run_id)
    require(m["config"]["pilot"] is True and s["outcome"] == "sanitized", "Expected pilot extraction evidence")
    expected_sources = [resolve_run(name) for name in m["config"]["generation_runs"]]
    require(set(expected_sources) == set(preflight_paths), "Pilot outputs are not from the preflight")
    samples = [{"task_id": "HumanEval/0", "solution": completion(cell, "HumanEval/0")} for cell in expected_sources]
    require(sample_bytes(samples) == (path / "workspace/samples.jsonl").read_bytes(), "Pilot input differs")
    result = base64.b64decode(b"".join(serial_bytes(serial, b"PILOT").split()), validate=True)
    require(hashlib.sha256(result).hexdigest() == s["sanitized_sha256"] and result ==
            (path / "raw/sanitized.jsonl").read_bytes(), "Pilot output differs")
    return {"run": run_id, "parseable_functions": s["function_parsed"]}


def plus_rows(run_id, cell, plus_cfg):
    path, m, s, serial, evaluator = vm_run(run_id)
    require(m["config"]["pilot"] is False and s["outcome"] == "scored" and
            m["config"]["generation_runs"] == [cell.name], f"Wrong EvalPlus source for {cell.name}")
    require(evaluator["commit"] == plus_cfg["evalplus_commit"] and
            evaluator["dataset_sha256"] == plus_cfg["dataset_sha256"], f"Wrong EvalPlus recipe for {cell.name}")
    samples = [{"task_id": task, "solution": completion(cell, task)} for task in TASK_IDS]
    require(sample_bytes(samples) == (path / "workspace/samples.jsonl").read_bytes(),
            f"EvalPlus answers differ from the original generation: {cell.name}")
    encoded = serial_bytes(serial, b"RESULT")
    data = gzip.decompress(base64.b64decode(b"".join(encoded.split()), validate=True))
    require(data == (path / "raw/evalplus-results.json").read_bytes(), f"EvalPlus records differ: {cell.name}")
    rows, nums, extracted = grade_official(json.loads(data), serial, evaluator["dataset_internal_md5"])
    require(rows == load(path / "summaries/cases.json") and nums == [s["base_passed"], s["passed"]]
            and hashlib.sha256(extracted).hexdigest() == s["sanitized_sha256"],
            f"EvalPlus replay failed: {cell.name}")
    return rows


def collection(run_id, fingerprints, cfg, preflight):
    path = resolve_run(run_id)
    m = validate_run(path)
    s = load(path / "summary.json")
    require(m["period"] == PERIOD and m["benchmark"] == "tufa15-matched-quality" and
            m["config"]["preflight"] is preflight and s["preflight"] is preflight, f"Wrong run: {run_id}")
    require(load(path / "configs/input-fingerprints.json") == fingerprints, f"Input fingerprints changed: {run_id}")
    require(m["config"]["comparison_sha256"] == sha(CONF) and m["config"]["humaneval_plus_data_sha256"] ==
            cfg["humaneval_plus"]["dataset_sha256"], f"Configuration pins changed: {run_id}")
    matrix = load(ROOT / cfg["source_matrix"])
    require(m["config"]["artifact_inventory_sha256"] == sha(ROOT / matrix["artifact_verification"]),
            f"Artifact inventory differs: {run_id}")
    return path, m, s


def inspect_cell(path, condition, cfg, matrix, preflight):
    m = validate_run(path)
    props = load(path / "configs/server-props.json")
    cleanup = load(path / "configs/cleanup.json")
    family, context = matrix["conditions"][condition]
    require(m["status"] == "complete" and m["config"]["preflight"] is preflight, f"Invalid cell {path.name}")
    require((props["model_alias"], props["build_info"], props["total_slots"], props["default_generation_settings"]["n_ctx"]) ==
            (family, matrix["profiles"][family]["build"], 1, cfg["context"]), f"Wrong slot/build {path.name}")
    require(load(path / "configs/server-command.json")["args"] == command_for(matrix, condition),
            f"Wrong actual launch arguments {path.name}")
    require(cleanup["server_stopped"] and not cleanup["resource_guard"], f"Cleanup/guard issue {path.name}")
    pins = load(ROOT / matrix["artifact_verification"])
    saved = load(path / "configs/artifacts.json")
    profile = matrix["profiles"][family]
    runtime_prefix = "bin/" + profile["build"].split("-")[0] + "-cuda12.4/"
    inventory = {key: value for key, value in pins.items() if key.startswith(runtime_prefix) or
                 key in {"models/" + profile["model"], "models/" + profile.get("draft", "")}}
    require(saved == inventory, f"Wrong weight or binary fingerprint {path.name}")
    return m, family


def distribution(values):
    return {"median": statistics.median(values), "min": min(values), "max": max(values)} if values else None


def summary(rows):
    output = [r["usage"]["completion_tokens"] for r in rows if r.get("usage")]
    inputs = [r["usage"]["prompt_tokens"] for r in rows if r.get("usage")]
    summary = {"count": len(rows), "passed": sum(r["passed"] for r in rows),
               "seconds": distribution([r["seconds"] for r in rows]),
               "prompt_tokens": distribution(inputs), "completion_tokens": distribution(output),
               "cap_hits": sum(r.get("cap_hit") is True for r in rows),
               "observed_reasoning": sum(r["reasoning_observed"] is True for r in rows),
               "output_parser_errors": sum(r.get("output_parser_error") is True for r in rows),
               "empty_final_content": sum(r.get("final_content_present") is False for r in rows),
               "finish_reasons": dict(Counter(r["finish_reason"] or "parser_error" for r in rows)),
               "format_ok": sum(r.get("format_ok") is True for r in rows)}
    if "base_passed" in rows[0]:
        summary["base_passed"] = sum(r["base_passed"] for r in rows)
        summary["base_only"] = [r["id"] for r in rows if r["base_passed"] and not r["passed"]]
    if "category" in rows[0]:
        summary["categories"] = {
            key: {"count": len(group), "passed": sum(r["passed"] for r in group)}
            for key in dict.fromkeys(r["category"] for r in rows)
            if (group := [row for row in rows if row["category"] == key])
        }
    if rows[0]["suite"].startswith("document_"):
        summary["fields_passed"] = sum(sum(r.get("fields", {}).values()) for r in rows)
        summary["field_count"] = 3 * len(rows)
    return summary


def paired(left, right, left_predicate="passed", right_predicate="passed"):
    require(len(left) == len(right) and [r["id"] for r in left] == [r["id"] for r in right], "Pairing IDs differ")
    counts = {"both_pass": [], "left_only": [], "right_only": [], "neither": []}
    for a, b in zip(left, right):
        match a[left_predicate], b[right_predicate]:
            case True, True:
                key = "both_pass"
            case True, False:
                key = "left_only"
            case False, True:
                key = "right_only"
            case False, False:
                key = "neither"
        counts[key].append(a["id"])
    return counts


def analyze(args):
    cfg = load(CONF)
    matrix = load(ROOT / cfg["source_matrix"])
    cases, bfcl_grade, fingerprints = load_cases(cfg, args.heplus_data)
    preflight, _, preflight_summary = collection(args.preflight, fingerprints, cfg, True)
    preflight_paths = []
    staged_cases = choose_preflight(cases)
    require(preflight_summary["outcome"] == "collected" and preflight_summary["completed_cases"] == 27
            and [r["condition"] for r in preflight_summary["profiles"]] == cfg["profile_order"]
            and load(preflight / "configs/case-order.json") ==
            [{"suite": case.suite, "id": case.id} for case in staged_cases], "Incomplete preflight")
    for entry in preflight_summary["profiles"]:
        path = resolve_run(entry["run"])
        _, family = inspect_cell(path, entry["condition"], cfg, matrix, True)
        for case in warmups():
            row = evaluate_response(cfg, family, case, load(path / "raw" / case.filename), bfcl_grade)
            require(row["reasoning_observed"] is case.thinking, f"Wrong warmup thinking mode: {path.name}")
        replayed = [evaluate_response(cfg, family, case, load(path / "raw" / case.filename), bfcl_grade)
                    for case in staged_cases]
        require(replayed == load(path / "summaries/cases.json") and all(row["http_status"] == 200 for row in replayed),
                f"Preflight cases differ from the replay: {path.name}")
        preflight_paths.append(path)
    pilot = pilot_check(args.pilot_score, preflight_paths)

    accepted = {}
    expected_order = [{"suite": case.suite, "id": case.id} for case in cases]
    for run_id in args.collection:
        parent, m, s = collection(run_id, fingerprints, cfg, False)
        require(m["config"]["preflight_run"] == preflight.name and
                load(parent / "configs/case-order.json") == expected_order, f"Wrong preflight or case order: {run_id}")
        for row in s["profiles"]:
            if row["outcome"] != "collected":
                continue
            require(row["completed_cases"] == len(cases) and row["condition"] not in accepted,
                    f"Missing or duplicate accepted profile: {row['condition']}")
            accepted[row["condition"]] = resolve_run(row["run"])
    require(set(accepted) == set(cfg["profile_order"]), "Three complete profiles required")

    scores = {}
    for run_id in args.score:
        m = validate_run(resolve_run(run_id))
        cell, = m["config"]["generation_runs"]
        require(cell not in scores, f"Duplicate score: {cell}")
        scores[cell] = run_id
    require(set(scores) == {cell.name for cell in accepted.values()}, "Need one EvalPlus score per accepted profile")
    order = tuple(cfg["suite_order"])
    data = {}
    intervals = []
    for condition in cfg["profile_order"]:
        path = accepted[condition]
        manifest, family = inspect_cell(path, condition, cfg, matrix, False)
        process = load(path / "configs/server-process.json")
        intervals.append((process["started_at"], manifest["completed_at"], process["pid"]))
        plus = plus_rows(scores[path.name], path, cfg["humaneval_plus"])
        expected_raw = {case.filename for case in [*warmups()[:1], *cases]}
        require({p.name for p in (path / "raw").glob("*.json")} == expected_raw, f"Raw case inventory differs: {path.name}")
        saved = load(path / "summaries/cases.json")
        require(len(saved) == len(cases), f"Missing collection rows: {path.name}")
        groups = {suite: [] for suite in order}
        for case, saved_row in zip(cases, saved):
            raw_path = path / "raw" / case.filename
            raw = load(raw_path)
            row = evaluate_response(cfg, family, case, raw, bfcl_grade)
            require(row == saved_row, f"Saved collection row is unreproducible: {raw_path}")
            if case.suite == "humaneval_plus":
                row.update(plus[case.id])
            row.update(raw_path=raw_path.relative_to(ROOT).as_posix(), raw_sha256=sha(raw_path))
            groups[case.suite].append(row)
        numbers = [row.get("mtp_draft", {}) for rows in groups.values() for row in rows]
        drafted = sum(row.get("draft_n") or 0 for row in numbers)
        accepted_drafts = sum(row.get("accepted") or 0 for row in numbers)
        require((drafted == accepted_drafts == 0) if family == "qwen" else drafted >= accepted_drafts > 0,
                f"Actual draft counts differ from configured MTP: {path.name}")
        data[condition] = {"generation_run": path.name, "score_run": scores[path.name],
                           "drafted_tokens": drafted, "accepted_draft_tokens": accepted_drafts,
                           "suites": {name: summary(rows) for name, rows in groups.items()}, "cases": groups}
    intervals.sort()
    require(len({(start, pid) for start, _, pid in intervals}) == len(intervals) and
            all(a[1] <= b[0] for a, b in zip(intervals, intervals[1:])), "Generation launches overlapped")
    paired_profiles = {}
    for a, b in combinations(cfg["profile_order"], 2):
        left, right = (data[side]["cases"] for side in (a, b))
        paired_profiles[f"{a}/{b}"] = {name: paired(left[name], right[name]) for name in order}
        paired_profiles[f"{a}/{b}"]["humaneval_base"] = paired(left["humaneval_plus"], right["humaneval_plus"],
                                                              "base_passed", "base_passed")
    within = {k: {"gsm8k_off/on": paired(v["cases"]["gsm8k_off"], v["cases"]["gsm8k_on"]),
                  "document_short/long": paired(v["cases"]["document_short"], v["cases"]["document_long"])}
              for k, v in data.items()}
    total = sum(suite["count"] for v in data.values() for suite in v["suites"].values())
    require(total == 948, f"Expected 948 scored answers, got {total}")
    return {"period": PERIOD, "condition_order": cfg["profile_order"], "suite_order": order,
            "context": cfg["context"], "preflight": preflight.name, "pilot": pilot,
            "collection": args.collection, "scored_answers": total, "data": data,
            "paired_profiles": paired_profiles, "paired_within_profile": within,
            "input_fingerprints": fingerprints}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--preflight", required=True)
    p.add_argument("--pilot-score", required=True)
    p.add_argument("--collection", required=True, action="append")
    p.add_argument("--score", required=True, action="append")
    p.add_argument("--heplus-data", type=Path, default=HE_FILE)
    output = p.add_mutually_exclusive_group(required=True)
    output.add_argument("--report", type=Path)
    output.add_argument("--verify-report", type=Path)
    args = p.parse_args()
    report = analyze(args)
    if args.report:
        save(args.report, report)
    else:
        require(load(args.verify_report) == json.loads(json.dumps(report)), "Saved comparison report differs")
    print(json.dumps({"scored_answers": report["scored_answers"], "context": report["context"],
                      "profiles": report["condition_order"]}))


if __name__ == "__main__":
    main()
