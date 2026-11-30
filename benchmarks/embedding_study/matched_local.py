"""Collect local controls for the matched inputs, reusing verified baseline rows."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import io
import json
from pathlib import Path

import numpy as np

from collect import MODES, collect_group, load, public_command, save, save_runtime, selected, timing
from datasets import digest, jsonl
from provenance import python_fingerprints, verify_assets
from runtimes import launch


def changed_inputs(model, before, after, changed):
    changed.parent.mkdir(parents=True, exist_ok=True)
    indices = []
    temporary = changed.with_suffix(".tmp")
    with temporary.open("wb") as binary, gzip.GzipFile(mode="wb", fileobj=binary, filename="", mtime=0) as stream:
        with io.TextIOWrapper(stream, encoding="utf-8", newline="\n") as writer:
            for position, (old, new) in enumerate(zip(jsonl(before), jsonl(after), strict=True)):
                if old["id"] != new["id"]:
                    raise ValueError(f"Row IDs differ: {before.name}, position {position}")
                if old["rendered"][model] != new["rendered"][model]:
                    indices.append(position)
                    writer.write(json.dumps(new, ensure_ascii=False, separators=(",", ":")) + "\n")
    temporary.replace(changed)
    return indices


def quality_control(args, model, study_receipt):
    baseline = args.baseline_run
    work = args.work
    device = MODES[model]
    changed_work = work / "changed" / model
    final = work / "vectors" / model
    final.mkdir(parents=True, exist_ok=True)
    destination = args.run / "raw/vectors" / model
    pending = []
    for name, group in study_receipt["groups"].items():
        source_name = f"{name}.jsonl.gz"
        before = args.baseline_work / "prepared" / source_name
        after = work / "prepared" / source_name
        old_path = args.baseline_work / "vectors" / model / f"{name}.npy"
        old = load(baseline / "raw/vectors" / model / f"{name}.json")
        if (digest(before) != group["baseline_sha256"] or digest(after) != group["matched_sha256"]
                or old["sha256"] != digest(old_path) or old["rows"] != group["rows"]
                or old["signature"]["checksum"] != group["baseline_sha256"]
                or old["signature"]["model"] != model or old["signature"]["device"] != device
                or old["signature"]["batch"] != 32):
            raise ValueError(f"Local control input or baseline identity changed: {model}/{name}")
        target = final / f"{name}.npy"
        report = destination / f"{name}.json"
        identity = {"matched_input_sha256": group["matched_sha256"], "baseline_vector_sha256": old["sha256"]}
        if report.is_file():
            existing = load(report)
            if existing["identity"] != identity or existing["sha256"] != digest(target):
                raise ValueError(f"Finished local control changed: {model}/{name}")
            continue
        indices = changed_inputs(model, before, after, changed_work / "prepared" / source_name)
        pending.append((name, old_path, identity, target, report, indices))
    if not pending:
        return

    log = work / f"matched-quality-{model}.log"
    with launch(args, model, device, log, quality=True) as (client, ready, command):
        save(args.run / "configs" / f"matched-quality-{model}.json", {
            "command": public_command(command), "startup_s": ready, "device": device,
            "input_batch_size": 32, "collector_sha256": digest(Path(__file__)),
        })
        for name, previous, identity, target, report, indices in pending:
            client.connection.close()
            old_vectors = np.load(previous, mmap_mode="r")
            temporary = target.with_suffix(".tmp.npy")
            blended = np.lib.format.open_memmap(temporary, mode="w+", dtype=np.float32, shape=old_vectors.shape)
            blended[:] = old_vectors
            changed_sha256 = None
            if indices:
                new = collect_group(client, model, device, name, changed_work / "prepared", changed_work / "vectors",
                                    changed_work / "reports" / f"{name}.json", 32)
                fresh = np.load(changed_work / "vectors" / f"{name}.npy", mmap_mode="r")
                if fresh.shape != (len(indices), old_vectors.shape[1]):
                    raise ValueError(f"Changed vector population or dimension: {model}/{name}")
                blended[indices] = fresh
                changed_sha256 = new["signature"]["checksum"]
            blended.flush()
            del blended
            temporary.replace(target)
            save(report, {
                "identity": identity, "changed_input_sha256": changed_sha256,
                "sha256": digest(target), "rows": len(old_vectors), "dimensions": old_vectors.shape[1],
                "refreshed_rows": len(indices), "reused_rows": len(old_vectors) - len(indices),
            })
            print(f"{model}/{name}: {len(indices)} refreshed, {len(old_vectors) - len(indices)} reused", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("timing", "quality"))
    for name in ("runtime", "models", "minilm", "data", "work", "run", "torch-overlay", "baseline-run", "baseline-work"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--models-to-run", choices=tuple(MODES), nargs="+", default=list(MODES))
    args = parser.parse_args()
    for name, value in vars(args).items():
        if isinstance(value, Path):
            setattr(args, name, value.resolve())
    if args.run == args.baseline_run or args.work == args.baseline_work:
        raise ValueError("Matched controls require separate work and result directories")
    args.assets = args.baseline_run / "configs/assets.json"
    if not (args.run / "configs/environment.json").exists():
        baseline_args = argparse.Namespace(**{**vars(args), "run": args.baseline_run})
        print(f"Verified {verify_assets(baseline_args)} baseline assets", flush=True)
        save_runtime(args, args.run)
    environment = load(args.run / "configs/environment.json")
    baseline_environment = load(args.baseline_run / "configs/environment.json")
    for name in ("llama_server_sha256", "llama_binary_files"):
        if environment[name] != baseline_environment[name]:
            raise ValueError(f"Local runtime differs from the baseline: {name}")
    fingerprints = python_fingerprints(args.torch_overlay)
    if fingerprints != load(args.baseline_run / "configs/python_runtime_fingerprints.json"):
        raise ValueError("Python runtime differs from the matched baseline")
    save(args.run / "configs/python_runtime_fingerprints.json", fingerprints)
    study_receipt = load(args.work / "matched-inputs.json")
    if args.stage == "timing":
        for name in ("faq.q", "faq.d"):
            if digest(args.work / "prepared" / f"{name}.jsonl.gz") != study_receipt["groups"][name]["matched_sha256"]:
                raise ValueError(f"Timing inputs changed: {name}")
        baseline_selection = load(args.baseline_run / "configs/timing_selection.json")
        queries, docs = selected(args.work / "prepared")
        if ([row["id"] for row in queries] != baseline_selection["query_ids"]
                or [row["id"] for row in docs] != baseline_selection["doc_ids"]):
            raise ValueError("The matched timing row selection differs from the baseline")
        timing(args)
        return
    lanes = {device: [model for model in args.models_to_run if MODES[model] == device] for device in set(MODES.values())}

    def collect_lane(models):
        for model in models:
            quality_control(args, model, study_receipt)

    with ThreadPoolExecutor(max_workers=len(lanes)) as pool:
        for job in [pool.submit(collect_lane, models) for models in lanes.values() if models]:
            job.result()


if __name__ == "__main__":
    main()
