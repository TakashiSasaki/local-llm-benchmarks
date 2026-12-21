"""Offline replay of the FP32 one-pass checks. No model or tokenizer required."""

import argparse
import os
from pathlib import Path
import sys

os.environ["OPENBLAS_NUM_THREADS"] = "1"
import numpy as np

from one_pass_cases import make_index, resolve_paths
from path_analysis import verify_archive, add_snapshot
from path_metrics import (
    aggregation,
    branches,
    distance,
    groups_by,
    read,
    sha,
    summary_pair,
    unit,
    write_table,
)
from relation_embedding import AssociationEncoder
from relation_cases import texts

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
from local_llm_benchmarks.study import ROOT, assert_run_writable, now, resolve_run, save, validate_run


def read_chunks(run, journal, prefix, count):
    current = 0
    for key in sorted(journal):
        if not key.startswith(prefix + "-"):
            continue
        with np.load(run / "raw" / (key + ".npz"), allow_pickle=False) as data:
            ids = list(map(int, data["ids"]))
            if ids != list(range(current, current + len(ids))) or len(ids) != journal[key]["rows"]:
                raise ValueError("Missing, reordered, or duplicated observations")
            if prefix != "single" and (
                data["calls"].shape != (len(ids),) or not np.all(data["calls"] == 1)
            ):
                raise ValueError("One backbone invocation is required for each set")
            current += len(ids)
            yield ids, data
    if current != count:
        raise ValueError(f"Expected {count} {prefix} observations, got {current}")


def singles_for(run, journal, index):
    pieces = []
    for _, data in read_chunks(run, journal, "single", len(index["texts"])):
        pieces.append(data["vectors"])
    singles = np.concatenate(pieces)
    if singles.shape != (len(index["texts"]), 768) or singles.dtype != np.float32:
        raise ValueError("Unexpected independent vector layout")
    return singles


def packed_tables(run, journal, index, cfg):
    singles = singles_for(run, journal, index)
    by_seed = {
        s: AssociationEncoder(dict(zip(index["texts"], singles, strict=True)), s) for s in cfg["seeds"]
    }
    checks, contrasts, order = [], [], []
    conditions = {}
    all_vectors = {}
    for ids, data in read_chunks(run, journal, "association", len(index["records"])):
        offsets = data["offsets"]
        residuals = data["vectors_xor"]
        if len(offsets) != len(ids) + 1 or offsets[0] != 0 or offsets[-1] != len(residuals):
            raise ValueError("Inconsistent lossless vector storage")
        for k, i in enumerate(ids):
            r = index["records"][i]
            keys = r["text_ids"]
            names = [index["texts"][j] for j in keys]
            paths = resolve_paths(index, r)
            if names != texts(paths):
                raise ValueError("Path/component inventory mismatch")
            n = sum(len(index["tokens"][j]) for j in keys)
            if n != data["tokens"][k]:
                raise ValueError("Unexpected packed input length")
            baseline = singles[keys]
            raw = residuals[offsets[k] : offsets[k + 1]]
            if raw.shape != baseline.shape:
                raise ValueError("Damaged residual matrix")
            packed = np.bitwise_xor(raw, baseline.view(np.uint32)).view(np.float32)
            delta = np.linalg.norm(packed.astype(np.float64) - baseline, axis=1)
            if not np.isfinite(delta).all() or np.max(abs(np.linalg.norm(packed, axis=1) - 1)) > 1e-5:
                raise ValueError("Non-finite or unnormalized result")
            lookup = dict(zip(names, packed, strict=True))
            meta = {key: r[key] for key in ("split", "pair", "domain", "depth", "layout")}
            for seed, encoder in by_seed.items():
                full = AssociationEncoder(lookup, seed).encode(paths)
                other = encoder.encode(paths)
                tag = {**meta, "seed": seed}
                checks.append(
                    {
                        **tag,
                        "id": i,
                        "variant": r["variant"],
                        "n": len(set(paths)),
                        "tokens": n,
                        "calls": int(data["calls"][k]),
                        "unit_count": len(names),
                        "max_unit_l2": float(delta.max()),
                        **{
                            key + "_l2": distance(full[key], other[key])
                            for key in ("path_mean", "association", "combined")
                        },
                    }
                )
                group = tuple(tag.values())
                conditions[group] = tag
                all_vectors.setdefault(group, {})[r["variant"]] = full, other
    for group, by_variant in all_vectors.items():
        meta = conditions[group]
        for key in ("path_mean", "association", "combined"):
            if key == "path_mean" and meta["seed"] != cfg["seeds"][0]:
                continue
            for j, execution in enumerate(("packed", "individual")):
                result = summary_pair(*(by_variant[t][j][key] for t in "ABPQ"), cfg["margin"])
                contrasts.append({**meta, "method": key, "execution": execution, **result})
            if "reverse" in by_variant:
                for variant in ("reverse", "shuffle", "duplicate"):
                    delta = distance(by_variant["A"][0][key], by_variant[variant][0][key])
                    order.append({**meta, "method": key, "variant": variant, "l2": delta})
    grouped = list(
        aggregation(
            contrasts,
            ["split", "layout", "method", "seed", "execution"],
            ["directions", "both", "both_sign", "paired_preference", "paired_sign"],
            ["mean_margin", "source_l2", "contrast_cos"],
        )
    )
    return {"packing": checks, "order": order, "contrasts": contrasts, "by-layout": grouped}


def probe_tables(run, journal, index, cfg):
    with np.load(run / "raw/references.npz", allow_pickle=False) as data:
        ref = {w: unit(unit(data["ref_" + w]).mean(axis=1)) for w in index["words"]}
        raw_ref = {w: unit(unit(data["layers_" + w]).mean(axis=1)) for w in index["words"]}
    samples = {}
    for ids, data in read_chunks(run, journal, "probe", len(index["probes"])):
        tokens = data["tokens"]
        sets = data["sets"]
        targets = data["targets"]
        layers = data["layers"]
        if layers.shape != (len(ids), 24, 512) or sets.shape != (len(ids), 2, 768):
            raise ValueError("Unexpected probe dimensions")
        for k, i in enumerate(ids):
            r = index["probes"][i]
            if tokens[k] != sum(len(index["path_tokens"][p]) for p in r["paths"]):
                raise ValueError("Missing or extra path tokens")
            samples[(r["n"], r["variant"], r["word"], r["side"])] = (targets[k], layers[k], sets[k])
    senses, depths, controls = [], [], []
    for n, variant in [
        (10, "base"),
        (100, "base"),
        (100, "reverse"),
        (100, "shuffle"),
        (100, "blue_only"),
    ]:
        for w in index["words"]:
            tagged = {"method": "parent-24", "suite": "crossed", "case": w, "n": n, "variant": variant}
            a, b = (samples[n, variant, w, side] for side in (0, 1))
            branches(
                senses,
                depths,
                tagged,
                ref[w],
                np.stack([a[0], b[0]]),
                np.stack([a[1], b[1]]),
                raw_ref[w],
                cfg["margin"],
            )
            if n == 100 and variant == "base":
                continue
            for side, (v, h, z) in enumerate((a, b)):
                v0, h0, z0 = samples[100, "base", w, side]
                controls.append(
                    {
                        **tagged,
                        "side": side,
                        "target_l2": distance(v, v0),
                        "max_layer_l2": float(np.linalg.norm(unit(h) - unit(h0), axis=1).max()),
                        "set_path_l2": distance(z[0], z0[0]),
                        "set_tokens_l2": distance(z[1], z0[1]),
                    }
                )
    return {
        "senses": senses,
        "layers": depths,
        "isolation": controls,
        "sense-summary": list(
            aggregation(senses, ["n", "variant"], ["both", "directions"], ["mean_margin", "source_l2"])
        ),
    }


def evaluate(run, m, probe_only=False):
    cfg = m["config"]
    for key, expected in cfg["inputs_sha256"].items():
        if sha(ROOT / key) != expected:
            raise ValueError(f"Changed fixture or encoder: {key}")
    journal = read(run / "configs/blocks.json")
    verify_archive(run, journal)
    index = read(run / "raw/inputs.json")
    original = make_index(ROOT, cfg)
    if (
        any(index[k] != v for k, v in original.items())
        or sha(run / "raw/references.npz") != cfg["reference_sha256"]
    ):
        raise ValueError("Changed sense anchors or inputs")
    tables = probe_tables(run, journal, index, cfg)

    def maximum(rows, key):
        return max(row[key] for row in rows)

    tests = tables["isolation"]
    checks = {
        "max_outside_change": maximum(tests, "target_l2"),
        "max_layer_change": maximum(tests, "max_layer_l2"),
        "max_set_order": maximum(
            [r for r in tests if r["variant"] in ("reverse", "shuffle")], "set_path_l2"
        ),
    }
    if probe_only:
        return checks, tables
    tables.update(packed_tables(run, journal, index, cfg))
    packing = tables["packing"]
    for key in ("max_unit_l2", "path_mean_l2", "association_l2", "combined_l2"):
        checks[key] = maximum(packing, key)
    checks["max_permutation_or_duplicate"] = maximum(tables["order"], "l2")
    controls = all(x <= cfg["numerical_tolerance"] for x in checks.values())
    # A semantic check counts pairs once, even when projection seeds differ.
    robust = []
    packed = [r for r in tables["contrasts"] if r["execution"] == "packed"]
    for (split, layout, method), rows in groups_by(packed, "split", "layout", "method").items():
        samples = groups_by(rows, "pair")
        robust.append(
            {
                "split": split,
                "layout": layout,
                "method": method,
                "pairs": len(samples),
                "all_seeds": sum(all(x["both"] for x in vs) for vs in samples.values()),
                "any_seed": sum(any(x["both"] for x in vs) for vs in samples.values()),
            }
        )
    tables["robust"] = robust
    disagreement = sum(
        any((a[key] > cfg["margin"]) != (b[key] > cfg["margin"]) for key in ("a_margin", "b_margin"))
        for a, b in zip(tables["contrasts"][::2], tables["contrasts"][1::2], strict=True)
    )
    summary = {
        "outcome": "passed" if controls and not disagreement else "partial",
        "headline": f"{len(index['records'])} packed sets and {len(index['probes'])} parent-only probes; numerical checks",
        "controls_pass": controls,
        "controls": checks,
        "independent_texts": len(index["texts"]),
        "one_pass_calls": len(index["records"]) + len(index["probes"]),
        "max_packed_tokens": maximum(packing, "tokens"),
        "max_text_units": maximum(packing, "unit_count"),
        "different_pair_decisions": disagreement,
        "interpretation": "Outcome refers to one-call equivalence and isolation, not complete semantic success.",
        "senses": tables["sense-summary"],
    }
    return summary, tables


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--mode", choices=["preview", "score", "verify", "finalize"], required=True)
    args = parser.parse_args()
    run = resolve_run(args.run)
    m = validate_run(run)
    if m["harness"] != "transformers" or m["benchmark"] != "path-relations":
        parser.error("Specify a local path-relations run")
    if args.mode != "preview" and not (run / "configs/collected.json").exists():
        parser.error("Collection in progress")
    if args.mode in ("score", "finalize"):
        assert_run_writable(run)
        if m["status"] != "running":
            parser.error("A running measurement is required")
    summary, tables = evaluate(run, m, args.mode == "preview")
    output = ROOT / ".local" / run.name if args.mode == "preview" else run / "summaries"
    if args.mode in ("preview", "score"):
        output.mkdir(parents=True, exist_ok=True)
        for name, rows in tables.items():
            (output / (name + ".csv")).write_bytes(write_table(rows))
        if args.mode == "score":
            save(run / "summary.json", summary)
    else:
        if summary != read(run / "summary.json"):
            raise ValueError("Summary does not reproduce")
        for name, rows in tables.items():
            if write_table(rows) != (output / (name + ".csv")).read_bytes():
                raise ValueError(f"Table does not reproduce: {name}")
        if args.mode == "finalize":
            add_snapshot(run, [Path(__file__).resolve(), HERE / "path_analysis.py"])
            m.update(status="complete", finished_at=now())
            save(run / "manifest.json", m)
    print(summary)


if __name__ == "__main__":
    main()
