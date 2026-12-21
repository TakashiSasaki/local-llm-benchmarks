"""One pass per 5- or 100-path sibling probe, with split attention masks for upper and lower layers."""

import argparse
from itertools import chain
from pathlib import Path
import shutil
import sys

import numpy as np
import torch

from depth_encoder import layer_hooks, open_layers
from depth_sweep import digest, snapshot
from one_pass_study import count_call
from path_cases import render
from path_encoder import PathEncoder, Output, masks_for
from path_study import COLLECTORS, recorded, runtime
from set_encoder import SetEncoder, unit_mean
from sibling_cases import generate, paths

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
from local_llm_benchmarks.study import (
    ROOT,
    assert_run_writable,
    load,
    now,
    resolve_run,
    save,
    validate_run,
)


@torch.inference_mode()
def parent_depth(encoder, rows, word, edge, m):
    """Packed full-size counterpart of the five-element reference group."""
    items = [render(row) for row in rows]
    if len(items) != len(set(items)):
        raise ValueError("Expected distinct paths")
    pieces = [encoder.tokenize(t) for t in items]
    lengths = [len(p) for p in pieces]
    total = sum(lengths)
    encoder.encoder.check_length(total)
    span = encoder.target_slice(items, pieces, (0, word))
    model = encoder.backbone
    pos, masks, _ = masks_for(rows, lengths, "parent-24", model.config.sliding_window)
    ids = torch.tensor([list(chain.from_iterable(pieces))])
    with layer_hooks(model, open_layers(edge, m), masks, span) as states:
        z = model(input_ids=ids, position_ids=pos, attention_mask=masks[False]).last_hidden_state[0]
    votes = torch.stack([unit_mean(x) for x in z.split(lengths)])
    return Output(
        torch.stack([unit_mean(votes), unit_mean(z)]),
        unit_mean(z[span]),
        torch.stack(states).mean(dim=1),
        total,
    )


def collect(encoder, index, block):
    vectors, targets, layers, calls, counts = [], [], [], [], []
    for i in block["ids"]:
        sample = index["samples"][i]
        word = sample["word"]
        rows = paths(index, sample)
        with count_call(encoder.backbone) as visits:
            if len(rows) == 5:
                result = encoder.encode(rows, block["method"], target=(0, word))
            else:
                result = parent_depth(encoder, rows, word, block["edge"], block["m"])
        vectors.append(result.vectors.numpy())
        targets.append(result.target.numpy())
        if block["trace"]:
            layers.append(result.layers.numpy())
        counts.append(result.tokens)
        calls.append(len(visits))
    data = {
        "ids": np.array(block["ids"]),
        "sets": np.stack(vectors),
        "targets": np.stack(targets),
        "tokens": np.array(counts),
        "calls": np.array(calls),
    }
    if layers:
        data["layers"] = np.stack(layers)
    if not all(np.isfinite(v).all() for v in data.values()):
        raise ValueError("Invalid observation")
    return data


def measure(run, model, resume):
    m = validate_run(run)
    if m["benchmark"] != "sibling-depth" or m["harness"] != "transformers":
        raise ValueError("Choose a sibling-depth run")
    if m["status"] not in (("failed", "running") if resume else ("planned",)):
        raise ValueError("Use --resume only on an interrupted measurement")
    assert_run_writable(run)
    cfg = m["config"]
    paths = [HERE / k for k in COLLECTORS] + [
        ROOT / "src/local_llm_benchmarks" / k for k in ("study.py", "periods.py")
    ]
    for name, expected in cfg["inputs_sha256"].items():
        if digest(ROOT / name) != expected:
            raise ValueError(f"Changed input {name}")
        paths.append(ROOT / name)
    for name, expected in cfg["assets_sha256"].items():
        if digest(model / name) != expected:
            raise ValueError(f"Changed asset {name}")
    snapshot(run, paths)
    m.update(status="running")
    m.pop("error", None)
    m.setdefault("started_at", now())
    save(run / "manifest.json", m)
    torch.set_num_threads(cfg["threads"])
    base = SetEncoder(model)
    base.backbone.requires_grad_(False)
    encoder = PathEncoder(base)
    ref = resolve_run(cfg["reference_run"])
    if load(ref / "manifest.json")["config"]["assets_sha256"] != cfg["assets_sha256"]:
        raise ValueError("Checkpoint mismatch")
    dest = run / "raw/references.npz"
    if not dest.exists():
        shutil.copyfile(ref / "raw/references.npz", dest)
    if digest(dest) != cfg["reference_sha256"]:
        raise ValueError("Different anchors")
    index = generate(ROOT, cfg)
    index["tokens"] = [list(encoder.tokenize(s)) for s in index["strings"]]
    for r in index["samples"]:
        base.check_length(sum(len(index["tokens"][j]) for j in r["ids"]))
    for name, data in (("raw/inputs.json", index), ("configs/runtime.json", runtime(encoder))):
        path = run / name
        if path.exists() and load(path) != data:
            raise ValueError("Input or runtime drift")
        if not path.exists():
            save(path, data)
    ledger = run / "configs/blocks.json"
    journal = load(ledger) if ledger.exists() else {}
    for name, block in index["blocks"].items():
        recorded(run, journal, name, lambda: collect(encoder, index, block))
    save(
        run / "configs/collected.json",
        {
            "finished_at": now(),
            "blocks": len(journal),
            "block_manifest_sha256": digest(ledger),
            "input_sha256": digest(run / "raw/inputs.json"),
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    import msvcrt

    run = resolve_run(args.run)
    assert_run_writable(run)
    with (run / "logs/collector.lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            measure(run, args.model_dir, args.resume)
        except BaseException as exc:
            m = load(run / "manifest.json")
            if m["status"] == "running":
                m.update(status="failed", error=type(exc).__name__)
                save(run / "manifest.json", m)
            raise


if __name__ == "__main__":
    main()
