"""Collect or rescore the fixed English set-embedding diagnostic."""
import argparse
import hashlib
import itertools
import json
import platform
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path

import numpy as np
import torch

from family_geometry import unit
from set_encoder import METHODS, SetEncoder

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from local_llm_benchmarks.study import ROOT, assert_run_writable, load, now, resolve_run, save


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def groups(data):
    cases = dict(data["permutation_sets"])
    for term, sides in data["senses"].items():
        for side in sides:
            cases[f"{term}_{side['sense']}"] = side["items"]
    return cases


def rows(result, canonical):
    # Row 0 is the whole set. The remaining rows follow the fixture's member
    # order even when the physical token blocks entered the model in another order.
    return torch.stack([result.vector, *(result.members[name] for name in canonical)]).numpy()


def collect(encoder, method, data):
    arrays = {}
    for name, items in groups(data).items():
        arrays[name] = np.stack([rows(encoder.encode(order, method), items)
                                 for order in itertools.permutations(items)])
    for pair in data["binding"]:
        for variant in ("swapped", "paraphrase", "paraphrase_swapped"):
            items = pair[variant]
            arrays[f"{pair['id']}_{variant}"] = rows(encoder.encode(items, method), items)
    return arrays


def compare_references(scores, correct, epsilon):
    other = 1 - correct
    margin = scores[:, correct] - scores[:, other]
    return {
        "intended": float(scores[:, correct].mean()), "other": float(scores[:, other].mean()),
        "mean_margin": float(margin.mean()), "min_margin": float(margin.min()),
        "wins_in_all_orders": bool(margin.min() > epsilon),
    }


def score_method(raw, anchors, data, epsilon):
    permutations = {}
    for name in groups(data):
        vectors = raw[name].astype(np.float64)
        d = np.linalg.norm(vectors[:, None] - vectors[None, :], axis=-1)
        whole = unit(vectors[:, 0])
        permutations[name] = {
            "min_cos": float(np.min(whole @ whole.T)), "max_set_l2": float(d[:, :, 0].max()),
            "max_member_l2": float(d[:, :, 1:].max()),
        }
    senses = {}
    whole_set = {}
    context_cos = {}
    for term, sides in data["senses"].items():
        centers = unit(unit(anchors[term]).mean(axis=1))
        canonical = []
        for i, side in enumerate(sides):
            name = f"{term}_{side['sense']}"
            target = unit(raw[name][:, 1 + side["items"].index(term)])
            scores = target @ centers.T
            senses[name] = compare_references(scores, i, epsilon)
            if "set_references" in side:
                descriptions = unit(unit(anchors[f"{term}_whole"]).mean(axis=1))
                whole_set[name] = compare_references(unit(raw[name][:, 0]) @ descriptions.T, i, epsilon)
            canonical.append(target[0])
        context_cos[term] = float(canonical[0] @ canonical[1])
    binding = {}
    for pair in data["binding"]:
        label = pair["id"]
        a = unit(raw[pair["base_set"]][0, 0])
        b = unit(raw[f"{label}_swapped"][0])
        pa = unit(raw[f"{label}_paraphrase"][0])
        pb = unit(raw[f"{label}_paraphrase_swapped"][0])
        binding[label] = {"original_vs_swapped_cos": float(a @ b),
                          "original_margin": float(a @ pa - a @ pb),
                          "swapped_margin": float(b @ pb - b @ pa)}
    result = {"permutations": permutations, "senses": senses, "target_between_contexts_cos": context_cos,
              "binding": binding}
    if whole_set:
        result["whole_set_senses"] = whole_set
    return result


def score_run(run, config, data):
    epsilon = config["minimum_semantic_margin"]
    with np.load(run / "raw/anchors.npz", allow_pickle=False) as anchors:
        results = {}
        for method in config["methods"]:
            with np.load(run / f"raw/{method}.npz", allow_pickle=False) as raw:
                results[method] = score_method(raw, anchors, data, epsilon)
    main = results[config.get("primary_method", "set_attention")]
    cap = config["max_permutation_l2"]
    controls = load(run / "configs/controls.json")
    invariant = all(max(v["max_set_l2"], v["max_member_l2"]) <= cap for v in main["permutations"].values())
    senses = sum(v["wins_in_all_orders"] for v in main["senses"].values())
    binding = sum(v[key] > epsilon for v in main["binding"].values() for key in ("original_margin", "swapped_margin"))
    sense_count, binding_count = len(main["senses"]), 2 * len(main["binding"])
    passed = invariant and max(controls.values()) <= cap and senses == sense_count and binding == binding_count
    headline = (f"set/member permutation test {'passed' if invariant else 'failed'}"
                f"; sense {senses}/{sense_count}; binding {binding}/{binding_count}")
    if "whole_set_senses" in main:
        whole = main["whole_set_senses"]
        correct = sum(v["wins_in_all_orders"] for v in whole.values())
        headline += f"; whole set {correct}/{len(whole)}"
        passed = passed and correct == len(whole)
    return {"outcome": "passed" if passed else "partial", "headline": headline,
            "controls_l2": controls, "methods": results}


def measure(run, model_dir, manifest):
    config = manifest["config"]
    dataset = ROOT / config["dataset"]
    if not set(config["methods"]) <= set(METHODS) or digest(dataset) != config["dataset_sha256"]:
        raise ValueError("Pilot methods or fixture changed")
    for name, expected in config["assets_sha256"].items():
        if digest(model_dir / name) != expected:
            raise ValueError(f"Checkpoint mismatch: {name}")
    paths = [Path(__file__), Path(__file__).with_name("set_encoder.py"), Path(__file__).with_name("family_geometry.py"), dataset,
             ROOT / "src/local_llm_benchmarks/study.py", ROOT / "src/local_llm_benchmarks/periods.py"]
    files = {}
    for source in paths:
        rel = source.resolve().relative_to(ROOT)
        target = run / "source" / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        files[rel.as_posix()] = digest(target)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    dirty = subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True)
    save(run / "source-manifest.json", {"files": files, "git_commit": commit, "git_dirty": bool(dirty)})
    torch.set_num_threads(config["threads"])
    encoder = SetEncoder(model_dir)
    data = load(dataset)
    save(run / "configs/runtime.json", {
        "os": platform.platform(), "processor": platform.processor(), "python": platform.python_version(),
        "torch": torch.__version__, "torch_threads": torch.get_num_threads(),
        "packages": {k: metadata.version(k) for k in ("numpy", "transformers", "tokenizers", "safetensors")},
        "device": str(next(encoder.backbone.parameters()).device),
        "dtype": str(next(encoder.backbone.parameters()).dtype), "attention": encoder.backbone.config._attn_implementation,
        "layer_types": encoder.backbone.config.layer_types, "local_window_radius": encoder.backbone.config.sliding_window,
        "projected_dimension": encoder.backbone.config.embedding_dim,
    })
    if manifest["benchmark"] == "set-family-geometry":
        from family_geometry import collect_geometry, score_geometry
        collect_geometry(encoder, run, config, data)
        return score_geometry(run, config, data)
    items = data["permutation_sets"]["colors"]
    primary = config.get("primary_method", "set_attention")
    singleton = encoder.encode(items[:1], primary)
    native = encoder.encode(items[:1], "text")
    single_passes = [encoder.encode([item], "text") for item in items]
    blocked = encoder.encode(items, "independent")
    isolated_mean = unit(np.stack([x.vector.numpy() for x in single_passes]).mean(axis=0))
    extended = encoder.encode(items + [items[0]], primary)
    base = encoder.encode(items, primary)
    controls = {
        "singleton_set_vs_native": float(torch.dist(singleton.vector, native.vector)),
        "independent_vs_native_mean": float(np.linalg.norm(blocked.vector.numpy() - isolated_mean)),
        "isolated_member_vs_native": max(float(torch.dist(blocked.members[s], single.members[s]))
                                         for s, single in zip(items, single_passes, strict=True)),
        "exact_duplicate_set": float(torch.dist(extended.vector, base.vector)),
    }
    if primary == "focused":
        pair = encoder.encode(["jaguar", "toyota"], primary)
        baseline = encoder.text("jaguar, toyota", {"jaguar": (0, len("jaguar"))})
        controls["focus_pair_vs_native_target"] = float(torch.dist(pair.members["jaguar"], baseline.members["jaguar"]))
    save(run / "configs/controls.json", controls)
    anchors = {}
    for term, sides in data["senses"].items():
        by_sense = []
        whole = []
        for side in sides:
            vectors = []
            for sentence in side["anchors"]:
                if not sentence.startswith(term + " "):
                    raise ValueError(f"Unexpected target span in {sentence!r}")
                vector = encoder.text(sentence, {term: (0, len(term))}).members[term]
                vectors.append(vector.numpy())
            by_sense.append(vectors)
            if "set_references" in side:
                whole.append([encoder.text(sentence, {}).vector.numpy() for sentence in side["set_references"]])
        anchors[term] = np.array(by_sense)
        if whole:
            anchors[f"{term}_whole"] = np.array(whole)
    np.savez_compressed(run / "raw/anchors.npz", **anchors)
    for method in config["methods"]:
        arrays = collect(encoder, method, data)
        np.savez_compressed(run / f"raw/{method}.npz", **arrays)
        print(f"Collected {method}", flush=True)
    return score_run(run, config, data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--model-dir", type=Path)
    parser.add_argument("--rescore", action="store_true", help="Check the summary against saved vectors")
    args = parser.parse_args()
    run = resolve_run(args.run)
    manifest = load(run / "manifest.json")
    if manifest["benchmark"] not in ("set-semantics", "set-family-geometry"):
        parser.error("Expected an embedding set experiment")
    if args.rescore:
        config = manifest["config"]
        dataset = run / "source" / config["dataset"]
        if digest(dataset) != config["dataset_sha256"]:
            raise ValueError("Saved fixture hash mismatch")
        if manifest["benchmark"] == "set-family-geometry":
            from family_geometry import score_geometry
            summary = score_geometry(run, config, load(dataset))
        else:
            summary = score_run(run, config, load(dataset))
        if summary != load(run / "summary.json"):
            raise ValueError("Saved vectors do not reproduce summary")
    else:
        if not args.model_dir or manifest["status"] != "planned":
            parser.error("Collection requires a fresh planned run and --model-dir")
        assert_run_writable(run)
        # Exclusive creation also prevents two collectors from starting on the same run.
        with (run / "logs/collection-started.txt").open("x", encoding="utf-8") as receipt:
            receipt.write(now() + "\n")
        manifest.update(status="running", started_at=now())
        save(run / "manifest.json", manifest)
        try:
            summary = measure(run, args.model_dir, manifest)
            save(run / "summary.json", summary)
        except BaseException as exc:
            manifest.update(status="failed", finished_at=now(), error=type(exc).__name__)
            save(run / "manifest.json", manifest)
            raise
        manifest.update(status="complete", finished_at=now())
        save(run / "manifest.json", manifest)
    print(json.dumps({"outcome": summary["outcome"], "headline": summary["headline"]}))


if __name__ == "__main__":
    main()
