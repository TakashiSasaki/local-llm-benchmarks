"""Collect a registered one-pass layer-opening sweep. Run depth_analysis.py to finalize."""
import argparse
from contextlib import ExitStack, contextmanager
import hashlib
import itertools
from importlib import metadata
from pathlib import Path
import platform
import shutil
import subprocess
import sys

import numpy as np
import torch

from depth_encoder import DepthEncoder, open_layers
from set_encoder import SetEncoder

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from local_llm_benchmarks.study import ROOT, assert_run_writable, load, now, resolve_run, save


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def snapshot(run, paths):
    manifest = run / "source-manifest.json"
    meta = load(manifest) if manifest.exists() else {
        "git_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "git_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT))}
    files = meta.setdefault("files", {})
    for path in paths:
        rel = path.resolve().relative_to(ROOT).as_posix()
        dest = run / "source" / rel
        if rel in files:
            if files[rel] != digest(path):
                raise ValueError(f"Source changed during run: {rel}")
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
        files[rel] = digest(dest)
    save(manifest, meta)


def plan(data):
    groups = []
    def group(items):
        if len(items) != 3 or len(set(items)) != 3:
            raise ValueError("The diagnostic expects triples")
        key = frozenset(items)
        for i, previous in enumerate(groups):
            if frozenset(previous) == key:
                return i
        groups.append(list(items))
        return len(groups) - 1
    grid = [group([f"{a} {n}" for a, n in zip(data["attributes"], nouns, strict=True)])
            for nouns in itertools.permutations(data["nouns"])]
    binding = {name: [group(s) for s in variants] for name, variants in data["binding"].items()}
    senses = {word: [group(side["items"]) for side in sides] for word, sides in data["senses"].items()}
    return {"groups": groups, "orders": [list(itertools.permutations(g)) for g in groups],
            "grid": grid, "binding": binding, "senses": senses,
            "singleton_names": list(dict.fromkeys(item for g in groups for item in g))}


def schedules():
    yield "closed", "upper", 0
    for m in range(1, 24):
        for edge in ("lower", "upper"):
            yield f"{edge}-{m:02}", edge, m
    yield "open", "upper", 24


def references(encoder, layered, run, index, data):
    raw = {"singletons": np.stack([encoder.text(item, {}).vector for item in index["singleton_names"]]),
           "native": np.stack([[encoder.text(", ".join(order), {}).vector for order in orders]
                               for orders in index["orders"]])}
    for word, sides in data["senses"].items():
        states, projected = [], []
        for side in sides:
            outputs = [layered.anchor(sentence, word) for sentence in side["anchors"]]
            states.append(np.stack([x[0] for x in outputs]))
            projected.append(np.stack([x[1] for x in outputs]))
        raw[f"tokens_{word}"] = np.stack(states)
        raw[f"projected_{word}"] = np.stack(projected)
    np.savez_compressed(run / "raw/references.npz", **raw)


def collect_condition(encoder, layered, index, name, edge=None, m=None):
    sets = []
    raw = {}
    targets = {group: (word, side) for word, groups in index["senses"].items()
               for side, group in enumerate(groups)}
    for group, orders in enumerate(index["orders"]):
        word, side = targets.get(group, (None, None))
        vectors, projected = [], []
        for oi, order in enumerate(orders):
            capture = word is not None and oi == 0
            if name == "focused":
                if capture:
                    # Focused makes one pass per center in supplied order.
                    end = 1 + len(encoder.tokenizer(word, add_special_tokens=False)["input_ids"])
                    with layer_hooks_focused(encoder, slice(1, end)) as states:
                        emb = encoder.encode(order, "focused")
                    index_in_order = order.index(word)
                    tokens = torch.stack(states[index_in_order * 24:(index_in_order + 1) * 24])
                else:
                    emb = encoder.encode(order, "focused")
                vec = emb.vector[None]
                target = emb.members.get(word)
            else:
                vec, target, tokens = layered.encode(order, edge, m, word, capture)
            vectors.append(vec.numpy())
            if word is not None:
                projected.append(target.numpy())
                if capture:
                    raw[f"tokens_{word}_{side}"] = tokens.numpy()
        sets.append(np.stack(vectors))
        if projected:
            raw[f"projected_{word}_{side}"] = np.stack(projected)
    raw["sets"] = np.stack(sets)
    return raw


@contextmanager
def layer_hooks_focused(encoder, span):
    states = []
    def capture(module, args, output):
        states.append(output[0, span].clone())
    with ExitStack() as stack:
        for layer in encoder.backbone.layers:
            stack.callback(layer.register_forward_hook(capture).remove)
        yield states
    if len(states) != 3 * 24:
        raise RuntimeError("Unexpected focused pass count")


def collect(run, model_dir, manifest):
    config = manifest["config"]
    dataset = ROOT / config["dataset"]
    for path, expected in [(dataset, config["dataset_sha256"]),
                           *((model_dir / name, sha) for name, sha in config["assets_sha256"].items())]:
        if digest(path) != expected:
            raise ValueError(f"Checksum mismatch: {path.name}")
    here = Path(__file__).resolve().parent
    snapshot(run, [dataset, *(here / n for n in ("depth_sweep.py","depth_encoder.py","set_encoder.py")),
                   *(ROOT / "src/local_llm_benchmarks" / n for n in ("study.py","periods.py"))])
    torch.set_num_threads(config["threads"])
    encoder = SetEncoder(model_dir)
    encoder.backbone.requires_grad_(False)
    layered = DepthEncoder(encoder)
    types = encoder.backbone.config.layer_types
    if len(types) != 24:
        raise ValueError("Expected a 24-block text backbone")
    data = load(dataset)
    index = plan(data)
    save(run / "raw/inputs.json", index)
    layers = {}
    for name, edge, m in schedules():
        sel = open_layers(edge, m)
        layers[name] = {"edge": edge, "m": m, "open_1based": [i+1 for i,on in enumerate(sel) if on],
                        "open_local": sum(on and t=="sliding_attention" for on,t in zip(sel,types)),
                        "open_global": sum(on and t=="full_attention" for on,t in zip(sel,types))}
    save(run / "configs/layers.json", layers)
    save(run / "configs/runtime.json", {"python": platform.python_version(), "os": platform.platform(),
         "packages": {n: metadata.version(n) for n in ("numpy","torch","transformers","tokenizers","safetensors")},
         "dtype": str(next(encoder.backbone.parameters()).dtype), "device": str(next(encoder.backbone.parameters()).device),
         "threads": torch.get_num_threads(), "attention": encoder.backbone.config._attn_implementation,
         "layer_types": types, "virtual_window_radius": encoder.backbone.config.sliding_window,
         "target_token_ids": {w: encoder.tokenizer(w, add_special_tokens=False)["input_ids"] for w in data["senses"]},
         "hidden_dim": encoder.backbone.config.hidden_size, "output_dim": encoder.backbone.config.embedding_dim})
    references(encoder, layered, run, index, data)
    for name, edge, m in [("focused", None, None), *schedules()]:
        outputs = collect_condition(encoder, layered, index, name, edge, m)
        np.savez_compressed(run / "raw" / (name + ".npz"), **outputs)
        print("Collected", name, flush=True)
    save(run / "configs/collection.json", {"finished_at": now(), "conditions": 48,
         "set_inputs_per_condition": 6 * len(index["groups"]), "focused_comparisons": 1})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--model-dir", type=Path, required=True)
    args = parser.parse_args()
    run = resolve_run(args.run)
    manifest = load(run / "manifest.json")
    if manifest["status"] != "planned" or manifest["benchmark"] != "set-depth-sweep":
        parser.error("Use a fresh planned set-depth-sweep run")
    assert_run_writable(run)
    with (run / "logs/collection-started.txt").open("x") as receipt:
        receipt.write(now())
    manifest.update(status="running", started_at=now())
    save(run / "manifest.json", manifest)
    try:
        collect(run, args.model_dir, manifest)
    except BaseException as exc:
        manifest.update(status="failed", finished_at=now(), error=type(exc).__name__)
        save(run / "manifest.json", manifest)
        raise
