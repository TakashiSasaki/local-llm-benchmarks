"""Collect three-field word lists using one closed EmbeddingGemma 2 forward per set."""

import argparse
from itertools import chain
import json
from pathlib import Path
import sys

import numpy as np
import torch

from depth_encoder import depth_layout, layer_hooks
from depth_sweep import digest, snapshot
from joint_cases import delta_code
from one_pass_study import count_call
from path_cases import clean
from path_encoder import PathEncoder
from path_study import COLLECTORS, recorded, runtime
from set_encoder import SetEncoder, unit_mean
from triple_cases import build, row_texts
from triple_features import encode, inputs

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
def lookup(encoder, names):
    pieces = [encoder.tokenize(s) for s in names]
    lengths = list(map(len, pieces))
    encoder.encoder.check_length(sum(lengths))
    base = encoder.backbone
    pos, masks = depth_layout(lengths, base.config.sliding_window)
    ids = torch.tensor([list(chain.from_iterable(pieces))])
    with count_call(base) as calls, layer_hooks(base, (False,) * len(base.layers), masks):
        states = base(input_ids=ids, position_ids=pos, attention_mask=masks[False]).last_hidden_state[0]
    values = np.stack([unit_mean(x).numpy() for x in states.split(lengths)])
    return values, sum(lengths), len(calls)


def collect(encoder, index, ids):
    keys, outputs, tokens, counts = [], [], [], []
    for i in ids:
        record = index["records"][i]
        values, n, c = lookup(encoder, [index["texts"][j] for j in record["texts"]])
        keys.extend(record["texts"])
        outputs.extend(values)
        tokens.append(n)
        counts.append(c)
    return {
        "ids": np.array(ids),
        "tokens": np.array(tokens),
        "calls": np.array(counts),
        "vectors": delta_code(keys, np.stack(outputs)),
    }


def measure(run, model, resume):
    m = validate_run(run)
    if m["benchmark"] != "sequence-triples" or m["harness"] != "transformers":
        raise ValueError("Choose a sequence-triples run")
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
    index = build(ROOT, cfg["seed"])
    index["tokens"] = [list(encoder.tokenize(s)) for s in index["texts"]]
    for r in index["records"]:
        base.check_length(sum(len(index["tokens"][j]) for j in r["texts"]))
    for name, data in (("raw/inputs.json", index), ("configs/runtime.json", runtime(encoder))):
        path = run / name
        if path.exists() and load(path) != data:
            raise ValueError("Input or runtime drift")
        if not path.exists():
            save(path, data)
    ledger = run / "configs/blocks.json"
    journal = load(ledger) if ledger.exists() else {}
    n = len(index["records"])
    for start in range(0, n, 16):
        ids = list(range(start, min(n, start + 16)))
        recorded(run, journal, f"words-{start:04}", lambda: collect(encoder, index, ids))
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
    parser.add_argument("--model-dir", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--input", type=Path, help="JSON array of three-field word sequences")
    mode.add_argument("--run")
    parser.add_argument("--seed", type=int, default=12021, help="Projection seed for --input")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    if args.input:
        torch.set_num_threads(4)
        model = SetEncoder(args.model_dir)
        model.backbone.requires_grad_(False)
        rows = clean(json.loads(args.input.read_text(encoding="utf-8-sig")))
        names = row_texts(rows)
        vectors, n, calls = lookup(PathEncoder(model), names)
        results, size = encode(*inputs(rows, dict(zip(names, vectors, strict=True))), args.seed)
        print(
            json.dumps(
                {
                    "tokens": n,
                    "calls": calls,
                    "triple_norm": size,
                    **{k: v.tolist() for k, v in results.items()},
                }
            )
        )
        return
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
