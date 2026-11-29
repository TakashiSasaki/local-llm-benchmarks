"""Run pinned EvalPlus on saved chat answers in the existing isolated Debian guest."""

import argparse
import ast
import base64
from collections import Counter
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import sys

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / p) for p in ("src", "benchmarks")]
from local_llm_benchmarks.output_errors import is_output_parser_error
from local_llm_benchmarks.study import ROOT, create_run, load, now, resolve_run, save, sha, validate_run
from tufa15_matched_quality import CONF, HE_FILE, PERIOD, VM_BASE

REF = ROOT / "runs/period-004-gemma-e4b-mtp-thinking-fullctx-humaneval-plus-20261118"
TASK_IDS = tuple(f"HumanEval/{i}" for i in range(164))


def serial_bytes(serial, label):
    block, = re.findall(rb"(?ms)^HEP_" + label + rb"_BEGIN\r?\n(.*?)^HEP_" + label + rb"_END\r?$", serial)
    return block.replace(b"\r\n", b"\n")


def proof(serial):
    if len(re.findall(rb"(?m)^HEP_EVAL_EXIT=0\r?$", serial)) != 1 or not all(
            flag in serial for flag in (b"HEP_ISOLATION_OK net=lo", b"HEP_CONTROLS_OK",
                                       b"samples.jsonl: OK", b"dataset.jsonl.gz: OK")):
        raise ValueError("Offline evaluator controls, integrity or exit proof missing")
    dependencies = serial_bytes(serial, b"DEPENDENCIES")
    if dependencies != (REF / "configs/python-requirements.txt").read_bytes():
        raise ValueError("EvalPlus guest package versions differ from the pinned recipe")
    python, = re.findall(rb"(?m)^Python ([0-9.]+)\r?$", serial)
    sanitized, = re.findall(rb"(?m)^HEP_SANITIZED_SHA256 ([a-f0-9]{64})\r?$", serial)
    return python.decode("ascii"), sanitized.decode("ascii")


def completion(path, task):
    raw = load(path / "raw" / ("humaneval_plus--" + task.replace("/", "_") + ".json"))
    if (raw["suite"], raw["id"], raw["request"]["chat_template_kwargs"]["enable_thinking"]) != (
            "humaneval_plus", task, False):
        raise ValueError(f"Unexpected HumanEval+ inference record in {path.name}")
    if is_output_parser_error(raw):
        return ""
    if raw["http_status"] != 200:
        raise ValueError(f"Missing HumanEval+ inference for {task}")
    choice, = raw["response"]["choices"]
    return choice["message"].get("content") or ""


def sample_bytes(rows):
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode("utf-8")


def source_cell(run_id, pilot):
    path = resolve_run(run_id)
    manifest = validate_run(path)
    if (manifest["period"], manifest["benchmark"], manifest["status"], manifest["config"]["preflight"]) != (
            PERIOD, "tufa15-matched-quality-cell", "complete", pilot):
        raise ValueError("Specify a complete matching generation cell")
    if not load(path / "configs/cleanup.json")["server_stopped"]:
        raise ValueError("Expected closed generation server")
    return path


def prepare_inputs(path, rows):
    samples = sample_bytes(rows)
    (path / "workspace/samples.jsonl").write_bytes(samples)
    expected = hashlib.sha256(samples).hexdigest()
    line = f"{expected}  samples.jsonl\n{sha(HE_FILE)}  dataset.jsonl.gz\n"
    (path / "workspace/evaluation-sha256sums").write_bytes(line.encode("ascii"))
    return expected


def vm_recipe(cfg, path, pilot):
    source = ROOT / cfg["humaneval_plus"]["offline_vm_recipe_from"]
    launcher = source / "run_lfm3_vm.py"
    config = source / "evaluate-chat.yaml"
    if any(sha(p) != sha(VM_BASE / p.name) for p in (launcher, config)):
        raise ValueError("The locally prepared VM recipe differs from the archived one")
    cloud = config.read_text(encoding="utf-8")
    if pilot:
        count_line = 'assert {row["task_id"] for row in rows} == set(problems) and len(rows) == len(problems) == 164'
        pilot_line = 'assert len(rows) == 3 and {row["task_id"] for row in rows} == {"HumanEval/0"}'
        block_start = "      benchmark_python -m evalplus.evaluate"
        block_end = "\nruncmd:"
        if cloud.count(count_line) != 1 or cloud.count(block_start) != 1:
            raise ValueError("Archived VM recipe shape changed")
        begin, end = cloud.index(block_start), cloud.index(block_end)
        cloud = cloud[:begin] + (
            "      printf 'HEP_PILOT_BEGIN\\n'\n"
            "      base64 -w 76 samples.jsonl\n"
            "      printf 'HEP_PILOT_END\\n'\n"
        ) + cloud[end:]
        cloud = cloud.replace(count_line, pilot_line)
    saved_recipe = path / "source/evaluate-chat.yaml"
    saved_recipe.write_text(cloud, encoding="utf-8", newline="\n")
    shutil.copyfile(launcher, path / "source" / launcher.name)
    spec = importlib.util.spec_from_file_location("pinned_tufa15_evalplus_vm", launcher)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.HERE, module.DOWNLOADS = VM_BASE, VM_BASE / "downloads"
    sandbox = module.program("qemu-system-x86_64")
    parent_disk = VM_BASE / "prepare-r4/guest.qcow2"
    save(path / "configs/evaluator.json", {
        **load(REF / "summary.json")["evaluator"], "dataset_sha256": sha(HE_FILE),
        "launch_recipe_sha256": sha(launcher), "cloud_config_sha256": sha(saved_recipe),
        "qemu_sha256": sha(sandbox), "prepared_guest_sha256": sha(parent_disk),
        "source_archive_sha256": sha(VM_BASE / "downloads/evalplus-v0.3.1-source.tar.gz"),
        "reference": REF.relative_to(ROOT).as_posix(),
    })
    return module, saved_recipe


def grade_official(result, serial, dataset_md5):
    if result["hash"] != dataset_md5 or set(result["eval"]) != set(TASK_IDS):
        raise ValueError("EvalPlus dataset or task coverage differs from the declared version")
    statuses = {"pass", "fail", "timeout"}
    rows = {}
    sanitized = []
    for task in TASK_IDS:
        row, = result["eval"][task]
        base, extra = row["base_status"], row["plus_status"]
        if row["task_id"] != task or base not in statuses or extra not in statuses:
            raise ValueError(f"Invalid EvalPlus task result: {task}")
        rows[task] = {"base": base, "additional": extra, "base_passed": base == "pass",
                      "passed": base == extra == "pass", "sanitized_code_present": bool(row["solution"].strip())}
        sanitized.append({"task_id": task, "solution": row["solution"]})
    pass_counts = [sum(r[k] for r in rows.values()) for k in ("base_passed", "passed")]
    printed = re.findall(rb"pass@1:\s+([0-9.]+)", serial)
    if printed != [f"{n / len(TASK_IDS):.3f}".encode("ascii") for n in pass_counts]:
        raise ValueError("EvalPlus printed totals disagree with task-level outcomes")
    return rows, pass_counts, sample_bytes(sanitized)


def run(args):
    cfg = load(CONF)
    if sha(HE_FILE) != cfg["humaneval_plus"]["dataset_sha256"]:
        raise ValueError("HumanEval+ dataset digest differs")
    cells = [source_cell(run_id, args.pilot) for run_id in args.generation_run]
    if len(set(cells)) != len(cells) or len(cells) != (3 if args.pilot else 1):
        raise ValueError("Use three independent pilot cells or one full generation cell")
    tasks = ("HumanEval/0",) if args.pilot else TASK_IDS
    rows = [{"task_id": task, "solution": completion(path, task)} for path in cells for task in tasks]
    score = create_run("Period 008 EvalPlus code extraction pilot" if args.pilot else "Period 008 official EvalPlus scoring",
                       "tufa15-human-eval-plus-scoring", run_id=args.run_id, period=PERIOD,
                       kind="replay", harness="isolated EvalPlus",
                       config={"generation_runs": args.generation_run, "pilot": args.pilot,
                               "dataset_sha256": sha(HE_FILE), "source_responses": len(rows)})
    manifest = load(score / "manifest.json")
    manifest.update(status="running", started_at=now())
    save(score / "manifest.json", manifest)
    summary = {"outcome": "failed", "new_inference": 0}
    try:
        digest = prepare_inputs(score, rows)
        module, cloud = vm_recipe(cfg, score, args.pilot)
        vm_dir = VM_BASE / score.name
        result = module.run_stage(score.name, 1500, "whpx:tcg", "prepare-r4", score / "workspace", cloud)
        for name in ("launch.json", "exit.json", "serial.log", "qemu.log"):
            shutil.copyfile(vm_dir / name, score / "logs" / name)
        launch = load(score / "logs/launch.json")
        exit_record = load(score / "logs/exit.json")
        command = launch["args"]
        if (result != 0 or exit_record["returncode"] != 0 or exit_record["pid"] != launch["pid"]
                or command[command.index("-nic") + 1] != "none"
                or not any(arg.endswith("format=raw,if=virtio,readonly=on") for arg in command)
                or any(arg in command for arg in ("-virtfs", "-fsdev", "-netdev"))):
            raise ValueError("Guest did not exit cleanly with the prescribed isolated launch")
        serial = (score / "logs/serial.log").read_bytes()
        guest_python, sanit_hash = proof(serial)
        evaluator = load(score / "configs/evaluator.json")
        if guest_python != evaluator["python"]:
            raise ValueError("Guest Python differs from the reference")
        if args.pilot:
            extracted = base64.b64decode(b"".join(serial_bytes(serial, b"PILOT").split()), validate=True)
            sanitized = [json.loads(line) for line in extracted.splitlines()]
            name = "has_close_elements"
            valid_function = [
                any(isinstance(node, ast.FunctionDef) and node.name == name for node in ast.parse(row["solution"]).body)
                for row in sanitized
            ]
            if len(sanitized) != 3 or {row["task_id"] for row in sanitized} != {"HumanEval/0"}:
                raise ValueError("Extracted pilot candidates do not match the three inputs")
            (score / "raw/sanitized.jsonl").write_bytes(extracted)
            summary.update(outcome="sanitized", candidates=len(rows), function_parsed=valid_function)
        else:
            encoded = serial_bytes(serial, b"RESULT")
            data = gzip.decompress(base64.b64decode(b"".join(encoded.split()), validate=True))
            (score / "raw/evalplus-results.json").write_bytes(data)
            task_rows, nums, extracted = grade_official(json.loads(data), serial, evaluator["dataset_internal_md5"])
            save(score / "summaries/cases.json", task_rows)
            summary.update(outcome="scored", attempted=len(task_rows), passed=nums[1],
                           base_passed=nums[0], base_pass_at_1=nums[0] / len(task_rows),
                           plus_pass_at_1=nums[1] / len(task_rows),
                           base_statuses=dict(Counter(row["base"] for row in task_rows.values())),
                           additional_statuses=dict(Counter(row["additional"] for row in task_rows.values())))
        if hashlib.sha256(extracted).hexdigest() != sanit_hash:
            raise ValueError("Sanitized outputs do not match the VM record")
        summary.update(input_sha256=digest, sanitized_sha256=sanit_hash, guest_python=guest_python)
        save(score / "summary.json", summary)
        manifest["status"] = "complete"
        print(json.dumps({"run": score.name, **summary}), flush=True)
    except Exception as error:
        manifest.update(status="failed", error=repr(error))
        summary.update(outcome="failed", reason=repr(error))
        save(score / "summary.json", summary)
        raise
    finally:
        manifest["completed_at"] = now()
        save(score / "manifest.json", manifest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--generation-run", required=True, nargs="+")
    parser.add_argument("--pilot", action="store_true")
    run(parser.parse_args())
