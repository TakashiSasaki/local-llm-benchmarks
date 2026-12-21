"""Run a locked comparison of 100-path masks on 24 new word senses."""

import argparse
from pathlib import Path
import sys

import numpy as np
import torch
from depth_encoder import DepthEncoder
from depth_sweep import digest, snapshot
from path_encoder import PathEncoder
from path_study import COLLECTORS, recorded, runtime
from set_encoder import SetEncoder
from sibling_study import collect
from transfer_cases import generate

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
def reference_vectors(encoder, index):
    reader = DepthEncoder(encoder.encoder)
    out = {}
    for word, sides in index["words"].items():
        values = [[reader.anchor(t, word) for t in refs] for _, _, refs in sides]
        out["ref_" + word] = np.stack([[v.numpy() for _, v in a] for a in values])
        out["layers_" + word] = np.stack([[h.mean(dim=1).numpy() for h, _ in a] for a in values])
        single = encoder.encode([("data", "red", word + ".txt")], "closed", target=(0, word))
        out["single_" + word] = single.target.numpy()
        out["single_layers_" + word] = single.layers.numpy()
    return out


def measure(run, model, resume):
    m = validate_run(run)
    if m["benchmark"] != "sense-transfer" or m["harness"] != "transformers":
        raise ValueError("Choose a sense-transfer run")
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
    refs = run / "raw/references.npz"
    marker = run / "configs/refs.json"
    if not marker.exists():
        tmp = refs.with_suffix(".tmp")
        with tmp.open("wb") as h:
            np.savez_compressed(h, **reference_vectors(encoder, index))
        tmp.replace(refs)
        save(marker, {"sha256": digest(refs), "sentences": 144, "single_files": 24})
    if digest(refs) != load(marker)["sha256"]:
        raise ValueError("Reference drift")
    for name, block in index["blocks"].items():
        recorded(run, journal, name, lambda: collect(encoder, index, block))
    save(
        run / "configs/collected.json",
        {
            "finished_at": now(),
            "blocks": len(journal),
            "reference_sha256": digest(refs),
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
