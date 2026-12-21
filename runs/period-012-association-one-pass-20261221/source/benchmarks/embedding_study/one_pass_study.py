"""Measure one-call path associations and all-layer within-parent counterfactuals."""

import argparse
from contextlib import contextmanager
from pathlib import Path
import shutil
import sys

import numpy as np
import torch

from depth_sweep import digest, snapshot
from one_pass_cases import make_index, resolve_paths
from path_association import packed_lookup
from path_encoder import PathEncoder
from path_study import COLLECTORS, recorded, runtime
from set_encoder import SetEncoder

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


@contextmanager
def count_call(backbone):
    calls = []

    def visited(module, args):
        calls.append(1)

    hook = backbone.register_forward_pre_hook(visited)
    try:
        yield calls
    finally:
        hook.remove()
    if len(calls) != 1:
        raise ValueError(f"Expected one forward call, saw {len(calls)}")


def singleton_chunk(encoder, index, ids):
    return {
        "ids": np.array(ids),
        "vectors": np.stack([encoder.encoder.text(index["texts"][i], {}).vector.numpy() for i in ids]),
    }


def association_chunk(encoder, index, ids, singles):
    residuals = []
    offsets = [0]
    tokens = []
    calls = []
    for i in ids:
        record = index["records"][i]
        with count_call(encoder.backbone) as visits:
            table, n = packed_lookup(encoder, resolve_paths(index, record))
        text_ids = record["text_ids"]
        if list(table) != [index["texts"][j] for j in text_ids]:
            raise ValueError("Packed vocabulary mismatch")
        vectors = np.stack(list(table.values()))
        if vectors.dtype != np.float32 or not np.isfinite(vectors).all():
            raise ValueError("Invalid vectors")
        # Lossless delta coding saves disk space for the 98 recurring control paths.
        residuals.append(np.bitwise_xor(vectors.view(np.uint32), singles[text_ids].view(np.uint32)))
        offsets.append(offsets[-1] + len(text_ids))
        tokens.append(n)
        calls.append(len(visits))
    return {
        "ids": np.array(ids),
        "offsets": np.array(offsets),
        "vectors_xor": np.concatenate(residuals),
        "tokens": np.array(tokens),
        "calls": np.array(calls),
    }


def context_chunk(encoder, index, ids):
    result = []
    calls = []
    for i in ids:
        record = index["probes"][i]
        with count_call(encoder.backbone) as visits:
            output = encoder.encode(
                resolve_paths(index, record), "parent-24", target=(record["target"], record["word"])
            )
        result.append(output)
        calls.append(len(visits))
    return {
        "ids": np.array(ids),
        "sets": np.stack([r.vectors.numpy() for r in result]),
        "tokens": np.array([r.tokens for r in result]),
        "calls": np.array(calls),
        "targets": np.stack([r.target.numpy() for r in result]),
        "layers": np.stack([r.layers.numpy() for r in result]),
    }


def joint_chunk(hierarchy, index, ids):
    from joint_cases import paths_from, delta_code

    vectors, stems, names, rows, counts, calls = [], [], [], [], [], []
    for i in ids:
        r = index["records"][i]
        with count_call(hierarchy.encoder.backbone) as visited:
            table, leaf, n = hierarchy.lookup(paths_from(index, r))
        if list(table) != [index["texts"][j] for j in r["texts"]]:
            raise ValueError("Mismatched joint path inventory")
        vectors.extend(table.values())
        stems.extend(leaf)
        rows.extend(dict.fromkeys(r["ids"]))
        names.extend(r["texts"])
        counts.append(n)
        calls.append(len(visited))
    return {
        "ids": np.array(ids),
        "tokens": np.array(counts),
        "calls": np.array(calls),
        "vectors": delta_code(names, np.stack(vectors)),
        "stems": delta_code(rows, np.stack(stems)),
    }


def measure(run, model, resume):
    m = validate_run(run)
    cfg = m["config"]
    if m["benchmark"] not in ("path-relations", "path-joint") or m["harness"] != "transformers":
        raise ValueError("Select a local path-relations or path-joint measurement")
    joint = m["benchmark"] == "path-joint"
    if m["status"] not in (("failed", "running") if resume else ("planned",)):
        raise ValueError("Expected a fresh run or an interrupted run with --resume")
    assert_run_writable(run)
    paths = [
        HERE / p for p in [*COLLECTORS, "path_metrics.py", "path_association.py", "one_pass_study.py"]
    ]
    paths += [ROOT / "src/local_llm_benchmarks" / p for p in ("periods.py", "study.py")]
    for name, expected in cfg["inputs_sha256"].items():
        if digest(ROOT / name) != expected:
            raise ValueError(f"Changed input file {name}")
        paths.append(ROOT / name)
    for name, expected in cfg["assets_sha256"].items():
        if digest(model / name) != expected:
            raise ValueError(f"Changed model asset {name}")
    snapshot(run, paths)
    reference = resolve_run(cfg["reference_run"])
    if load(reference / "manifest.json")["config"]["assets_sha256"] != cfg["assets_sha256"]:
        raise ValueError("Different reference checkpoint")
    destination = run / "raw/references.npz"
    if not destination.exists():
        shutil.copyfile(reference / "raw/references.npz", destination)
    if digest(destination) != cfg["reference_sha256"]:
        raise ValueError("Changed sense anchors")
    m.update(status="running")
    m.pop("error", None)
    m.setdefault("started_at", now())
    save(run / "manifest.json", m)
    torch.set_num_threads(cfg["threads"])
    backbone = SetEncoder(model)
    backbone.backbone.requires_grad_(False)
    encoder = PathEncoder(backbone)
    if joint:
        from joint_cases import build_joint
        from hierarchy_embedding import HierarchyEncoder

        index = build_joint(ROOT, cfg["seed"])
        hierarchy = HierarchyEncoder(encoder)
        for row in index["paths"]:
            hierarchy.stem_slice(tuple(row))
    else:
        index = make_index(ROOT, cfg)
    index["tokens"] = [list(encoder.tokenize(x)) for x in index["texts"]]
    index["path_tokens"] = [list(encoder.tokenize("/" + "/".join(p))) for p in index["paths"]]
    for record in index["records"]:
        keys = record["texts" if joint else "text_ids"]
        encoder.encoder.check_length(sum(len(index["tokens"][i]) for i in keys))
    for record in index.get("probes", []):
        encoder.encoder.check_length(sum(len(index["path_tokens"][i]) for i in record["paths"]))
    for key, value in [("raw/inputs.json", index), ("configs/runtime.json", runtime(encoder))]:
        target = run / key
        if target.exists() and load(target) != value:
            raise ValueError(f"Changed metadata {key}")
        if not target.exists():
            save(target, value)
    ledger = run / "configs/blocks.json"
    journal = load(ledger) if ledger.exists() else {}

    def process(name, group, step, fn):
        for start in range(0, len(index[group]), step):
            ids = list(range(start, min(start + step, len(index[group]))))
            recorded(run, journal, f"{name}-{start:04}", lambda: fn(ids))

    if joint:
        process("joint", "records", 12, lambda ids: joint_chunk(hierarchy, index, ids))
    else:
        process("single", "texts", 128, lambda ids: singleton_chunk(encoder, index, ids))
        pieces = []
        for name in sorted(journal):
            if name.startswith("single-"):
                with np.load(run / "raw" / (name + ".npz")) as data:
                    pieces.append(data["vectors"])
        singles = np.concatenate(pieces)
        process("probe", "probes", 12, lambda ids: context_chunk(encoder, index, ids))
        process(
            "association", "records", 10, lambda ids: association_chunk(encoder, index, ids, singles)
        )
    save(
        run / "configs/collected.json",
        {
            "finished_at": now(),
            "blocks": len(journal),
            "block_manifest_sha256": digest(ledger),
            "input_sha256": digest(run / "raw/inputs.json"),
        },
    )


if __name__ == "__main__":
    import msvcrt

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", required=True, type=Path)
    parser.add_argument("--run", required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    run = resolve_run(args.run)
    if load(run / "manifest.json")["status"] == "complete":
        parser.error("Completed runs are immutable")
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
