"""Replay the path experiment without network, tokenizer, model or inference."""

import argparse
from collections import defaultdict
from pathlib import Path
import shutil
import sys

import numpy as np

from path_metrics import (
    aggregation,
    branches,
    distance,
    groups_by,
    pool_tables,
    read,
    sha,
    unit,
    write_table,
)

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
from local_llm_benchmarks.study import ROOT, assert_run_writable, now, resolve_run, save, validate_run


def standard_schedules():
    return ["closed", *(f"{edge}-{m:02}" for m in range(1, 24) for edge in ("lower", "upper")), "open"]


def verify_archive(run, recorded):
    for name, meta in recorded.items():
        if sha(run / "raw" / (name + ".npz")) != meta["sha256"]:
            raise ValueError(f"Corrupt block {name}")
    marker = run / "configs/collected.json"
    if marker.is_file():
        audit = read(marker)
        if len(recorded) != audit["blocks"] or audit["block_manifest_sha256"] != sha(
            run / "configs/blocks.json"
        ):
            raise ValueError("Incomplete raw archive")
        if sha(run / "raw/inputs.json") != audit["input_sha256"]:
            raise ValueError("Raw file index mismatch")


def read_blocks(run, names, want, cases, audit):
    sets, targets, states = {}, {}, {}
    for name in names:
        with np.load(run / "raw" / (name + ".npz"), allow_pickle=False) as data:
            ids = list(map(int, data["ids"]))
            if sets.keys() & set(ids) or len(ids) != len(set(ids)):
                raise ValueError("Duplicate set observations")
            if not name.startswith("native") and any(
                audit[i]["tokens"] != n for i, n in zip(ids, data["tokens"], strict=True)
            ):
                raise ValueError(f"Inconsistent packed lengths {name}")
            sets.update(zip(ids, data["sets"].astype(np.float64), strict=True))
            slots = list(map(int, data["target_ids"]))
            if slots != [i for i in ids if cases[i]["target"]]:
                raise ValueError("Misaligned target words")
            if slots:
                targets.update(zip(slots, data["targets"].astype(np.float64), strict=True))
                if "layers" in data:
                    states.update(zip(slots, data["layers"].astype(np.float64), strict=True))
    if set(sets) != set(want):
        raise ValueError("Coverage mismatch")
    return sets, targets, states


def build_tables(run, partial=False):
    cfg = read(run / "manifest.json")["config"]
    tol, eps = cfg["numerical_tolerance"], cfg["margin"]
    index = read(run / "raw/inputs.json")
    cases = index["cases"]
    audit = read(run / "configs/token-audit.json")["audit"]
    recorded = read(run / "configs/blocks.json")
    verify_archive(run, recorded)
    single = {}
    for name in recorded:
        if name.startswith("single-"):
            with np.load(run / "raw" / (name + ".npz")) as data:
                single.update(zip(data["ids"], data["sets"], strict=True))
    if len(single) != len(index["elements"]):
        raise ValueError("Missing singleton references")
    singles = np.stack([single[i] for i in range(len(single))]).astype(np.float64)
    with np.load(run / "raw/references.npz") as data:
        ref = {w: unit(unit(data["ref_" + w]).mean(axis=1)) for w in index["words"]}
        hidden_ref = {w: unit(unit(data["layers_" + w]).mean(axis=1)) for w in index["words"]}
        labels = data["themes"].astype(np.float64)
    panel = [i for i, c in enumerate(cases) if c["panel"]]
    tables = defaultdict(list)
    methods = list(dict.fromkeys(["native", *cfg["methods"], *standard_schedules()]))
    native = {}
    anchors = []
    nclosed = 0
    counts = {}
    for method in methods:
        names = [n for n in recorded if n.startswith(method + "-")]
        is_scan = method != "native" and method not in cfg["methods"]
        want = (
            panel
            if is_scan
            else [
                i
                for i, c in enumerate(cases)
                if not (method.startswith("parent-") and c["suite"] == "roles")
            ]
        )
        if partial and sum(recorded[n]["rows"] for n in names) != len(want):
            continue
        sets, targets, states = read_blocks(run, names, want, cases, audit)
        counts[method] = len(sets)
        if method == "native":
            native = {i: v[0] for i, v in sets.items()}
        pools = ["native"] if method == "native" else ["path", "tokens"]
        for p, pool in enumerate(pools):
            vectors = {i: v[p] for i, v in sets.items()}
            if any(abs(np.linalg.norm(v) - 1) > 1e-5 for v in vectors.values()):
                raise ValueError("Non-unit output")
            if method == "closed" and pool == "path":
                for i, v in vectors.items():
                    lookup = list(dict.fromkeys(cases[i]["ids"]))
                    center = singles[lookup].mean(axis=0)
                    anchors.append(distance(v, unit(center)))
            outputs = pool_tables(method, pool, want, vectors, index, native, singles, labels, eps, tol)
            for key, rows in zip(
                ("structure", "binding", "themes", "membership"), outputs, strict=True
            ):
                tables[key].extend(rows)
        paired = defaultdict(dict)
        for i in targets:
            c = cases[i]
            paired[(c["suite"], c["case"], c["n"])][c["variant"]] = i
        for (scope, word, n), by_side in paired.items():
            ids = [by_side["0"], by_side["1"]]
            h = np.stack([states[i] for i in ids]) if states else None
            if h is not None:
                assert h.shape == (2, 24, 512)
                prefix = (
                    24
                    if method == "closed"
                    else 24 - int(method[-2:])
                    if method.startswith("upper-")
                    else 0
                )
                if prefix:
                    relative = np.linalg.norm(h[0, :prefix] - h[1, :prefix], axis=1) / np.linalg.norm(
                        h[0, :prefix], axis=1
                    )
                    tables["leakage"].append(
                        {
                            "method": method,
                            "suite": scope,
                            "word": word,
                            "n": n,
                            "closed_prefix": prefix,
                            "max_relative": float(relative.max()),
                        }
                    )
                    nclosed += prefix
            tags = {
                "method": method,
                "suite": scope,
                "case": word,
                "n": n,
                "sense_a": index["words"][word][0][0],
                "sense_b": index["words"][word][1][0],
            }
            branches(
                tables["senses"],
                tables["layers"],
                tags,
                ref[word],
                np.stack([targets[i] for i in ids]),
                h,
                hidden_ref[word],
                eps,
            )

    if not counts:
        raise ValueError("No full method collected yet")
    for key, keys in (
        ("senses", ["method", "suite", "n"]),
        ("binding", ["method", "pool", "suite", "n"]),
    ):
        tables[key + "-summary"] = list(
            aggregation(
                tables[key],
                keys,
                ["directions", "both", "both_sign", "paired_preference", "paired_sign"],
                ["mean_margin", "contrast_cos", "source_l2"],
            )
        )
    for name in standard_schedules():
        if name not in counts:
            continue
        for pool in ("path", "tokens"):
            t = next(
                r
                for r in tables["structure"]
                if r["method"] == name and r["case"] == "tree0" and r["pool"] == pool and r["n"] == 10
            )
            row = {k: t[k] for k in ("method", "pool", "pair_l2", "rotate_l2", "inside_l2")}
            row["m"] = 0 if name == "closed" else 24 if name == "open" else int(name[-2:])
            for suite in ("global", "crossed", "binding", "roles"):
                group = "senses" if suite in ("global", "crossed") else "binding"
                sample = [
                    s
                    for s in tables[group]
                    if s["method"] == name
                    and s["suite"] == suite
                    and s.get("pool", pool) == pool
                    and s["n"] < 100
                    and (
                        s["case"] in ("jaguar", "bass", "palm")
                        if group == "senses"
                        else s["n"] == 10 and int(s["case"][-2:]) < 3
                    )
                ]
                if len(sample) != 3:
                    raise ValueError(f"Inconsistent compact sample: {name}, {suite}")
                row[suite + "_both"] = sum(x["both"] for x in sample)
                row[suite + "_mean_margin"] = float(np.mean([x["mean_margin"] for x in sample]))
                row[suite + "_separation"] = float(np.median([x["source_l2"] for x in sample]))
            tables["panel"].append(row)
    for (method, scope, w, n), obs in groups_by(
        tables["layers"], "method", "suite", "case", "n"
    ).items():
        if method.startswith(("lower-", "parent-", "balanced-")):
            last = int(method[-2:]) - 1
            begin, end = obs[last], obs[-1]
            d0, d1 = begin["target_l2"], end["target_l2"]
            tables["closure"].append(
                {
                    "method": method,
                    "suite": scope,
                    "word": w,
                    "n": n,
                    "last_open": last + 1,
                    "l2_at_last_open": d0,
                    "l2_at_24": d1,
                    "ratio": d1 / d0 if d0 > tol else None,
                    "margin_at_last_open": begin["mean_margin"],
                    "margin_at_24": end["mean_margin"],
                }
            )
    controls = [r for r in tables["structure"] if r["method"] != "native"]
    stats = {
        "methods": counts,
        "archived_blocks": len(recorded),
        "unique_lists": len(singles),
        "evaluations": sum(counts.values()),
        "max_packed_tokens": max(r["tokens"] for r in audit),
        "max_closed_vs_centroid": max(anchors, default=None),
        "closed_prefix_layers": nclosed,
        "max_prior_leakage": max((r["max_relative"] for r in tables["leakage"]), default=None),
        "max_outer_l2": max((r["outer_max"] for r in controls), default=None),
        "max_duplicate_l2": max(
            (r["duplicate_l2"] for r in controls if r["duplicate_l2"] is not None), default=None
        ),
    }
    if not partial:
        if len(counts) != len(methods) or len(tables["panel"]) != 96:
            raise ValueError("Missing required methods")
        for key in ("max_closed_vs_centroid", "max_prior_leakage", "max_outer_l2", "max_duplicate_l2"):
            if stats[key] > tol:
                raise ValueError(f"Control failed on {key}: {stats[key]}")
    return stats, {k: v for k, v in tables.items() if v}


def add_snapshot(run, paths):
    meta = read(run / "source-manifest.json")
    for path in paths:
        key = path.relative_to(ROOT).as_posix()
        if key in meta["files"] and meta["files"][key] != sha(path):
            raise ValueError(f"Source changed: {key}")
        target = run / "source" / key
        target.parent.mkdir(exist_ok=True, parents=True)
        if not target.exists():
            shutil.copyfile(path, target)
        if sha(path) != sha(target):
            raise ValueError("Snapshot changed")
        meta["files"][key] = sha(target)
    save(run / "source-manifest.json", meta)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--mode", choices=["preview", "score", "verify", "finalize"], required=True)
    args = parser.parse_args()
    run = resolve_run(args.run)
    manifest = validate_run(run)
    if manifest["benchmark"] != "path-sets" or manifest["harness"] != "transformers":
        parser.error("Specify the Transformers path run")
    if args.mode != "preview" and not (run / "configs/collected.json").exists():
        parser.error("Collection in progress")
    stats, tables = build_tables(run, args.mode == "preview")
    path = run / "summaries"
    if args.mode == "preview":
        path = ROOT / ".local" / run.name
        path.mkdir(parents=True, exist_ok=True)
    if args.mode in ("score", "finalize"):
        assert_run_writable(run)
        if manifest["status"] != "running":
            parser.error("Only a running measurement can be finalized")
    counts = stats["methods"]
    # A single perfect setting is an audit of coverage on these examples only.
    # Distinguish completing the work from satisfying all three semantic tasks.
    perfect = []
    for method in manifest["config"]["methods"]:
        if method not in counts or method.startswith("parent-"):
            continue
        for pool in ("path", "tokens"):
            a = [r["both"] for r in tables["senses"] if r["method"] == method and r["n"] == 100]
            b = [
                r["both"]
                for r in tables["binding"]
                if r["method"] == method and r["n"] == 100 and r["pool"] == pool
            ]
            if len(a) == len(b) == 24 and all(a + b):
                perfect.append({"method": method, "pool": pool})
    summary = {
        "outcome": "passed" if perfect else "partial",
        "headline": f"{stats['evaluations']} set encodings, {len(counts)} methods incl. controls, 100 paths",
        "perfect_100_on_both_sense_tasks_path_and_roles": perfect,
        "controls": stats,
        "interpretation": "Structural, contextual and semantic retrieval tests are reported separately.",
    }
    if args.mode in ("score", "preview"):
        for key, rows in tables.items():
            (path / (key + ".csv")).write_bytes(write_table(rows))
        if args.mode == "score":
            save(run / "summary.json", summary)
    else:
        if read(run / "summary.json") != summary:
            raise ValueError("Summary did not reproduce")
        for key, rows in tables.items():
            if write_table(rows) != (path / (key + ".csv")).read_bytes():
                raise ValueError(f"Table did not reproduce: {key}")
        if args.mode == "finalize":
            add_snapshot(
                run, [HERE / name for name in ("path_analysis.py", "path_metrics.py", "path_plot.py")]
            )
            manifest.update(status="complete", finished_at=now())
            save(run / "manifest.json", manifest)
    print(summary)


if __name__ == "__main__":
    main()
