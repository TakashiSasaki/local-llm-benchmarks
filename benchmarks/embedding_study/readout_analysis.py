"""Offline tests of fixed queries against one stored vector per set."""

import argparse
import csv
import os
from pathlib import Path
import subprocess
import sys

os.environ["OPENBLAS_NUM_THREADS"] = "1"
import numpy as np

from joint_analysis import score_four
from path_analysis import add_snapshot
from path_metrics import distance, groups_by, read, sha, write_table
from readout_features import extract

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
from local_llm_benchmarks.study import ROOT, assert_run_writable, now, resolve_run, save, validate_run


def projections_only(vectors, queries, word_ids):
    """The single-set score has no access to labels, other candidates or token states."""
    if len(vectors) != len(word_ids) or vectors.shape[1] != queries.shape[1]:
        raise ValueError("Misaligned queries")
    for x in (vectors, queries):
        if not np.isfinite(x).all() or np.max(np.abs(np.linalg.norm(x, axis=1) - 1)) > 1e-10:
            raise ValueError("Expected unit vectors")
    return np.einsum("ij,ij->i", vectors, queries[word_ids])


def counts(rows):
    pairs = groups_by(rows, "split", "pair")
    words = groups_by(rows, "word")

    def perfect(groups, k):
        return sum(all(r[k] for r in part) for part in groups.values())

    return {
        "questions": len(rows),
        "sense": sum(r["sense"] for r in rows),
        "four": sum(r["four"] for r in rows),
        "joint": sum(r["joint"] for r in rows),
        "pairs": len(pairs),
        "sense8": perfect(pairs, "sense"),
        "four8": perfect(pairs, "four"),
        "joint8": perfect(pairs, "joint"),
        "words": len(words),
        "sense16": perfect(words, "sense"),
        "joint16": perfect(words, "joint"),
    }


def tables(meta, data, cfg):
    records = meta["records"]
    word_ids = np.array([meta["words"].index(r["word"]) for r in records])
    groups, other = {}, []
    for i, r in enumerate(records):
        group = groups.setdefault((r["split"], r["pair"], r["word"]), {})
        key = (r["form"], r["side"], r["binding"])
        if r["order"] == "base":
            if key in group:
                raise ValueError("Repeated example")
            group[key] = i
        else:
            other.append((i, group[key]))
    if len(groups) != 24 or len(other) != 12 or any(len(x) != 8 for x in groups.values()):
        raise ValueError("Expected 24 eight-question groups plus 12 controls")
    eps = cfg["margin"]
    tests, controls, by_method, changes = [], [], [], []
    original_scores = {}
    for variant in ("vectors", "reset"):
        for key, matrix in data[variant].items():
            method, seed = key.rsplit("_", 1)
            head = {"variant": variant, "method": method, "seed": int(seed)}
            values = projections_only(matrix, data["queries"][key], word_ids)
            if variant == "vectors":
                original_scores[key] = values
            for i, base in other:
                controls.append(
                    {
                        **head,
                        "id": i,
                        "order": records[i]["order"],
                        "l2": distance(matrix[i], matrix[base]),
                        "score_delta": float(abs(values[i] - values[base])),
                    }
                )
            subset = []
            for ids in groups.values():
                a, b = ([ids[f, s, t] for s in (0, 1) for t in (0, 1)] for f in ("original", "alias"))
                for q in score_four(matrix[a] @ matrix[b].T, {}, eps):
                    form = "original" if q["direction"] == "original_to_alias" else "alias"
                    i = ids[form, q["side"], q["binding"]]
                    sign = 1 - 2 * records[i]["side"]
                    signed = sign * float(values[i])
                    hit = int(signed > eps)
                    row = {
                        **head,
                        "id": i,
                        **records[i],
                        "score": float(values[i]),
                        "signed": signed,
                        "sense": hit,
                        "four_margin": q["margin"],
                        "four": q["four"],
                        "joint": hit * q["four"],
                    }
                    subset.append(row)
                    if variant == "reset":
                        original = sign * float(original_scores[key][i])
                        changes.append(
                            {
                                **head,
                                "id": i,
                                "word": records[i]["word"],
                                "signed_full": original,
                                "signed_reset": signed,
                                "full_minus_reset": original - signed,
                                "lost": int(original > eps and not hit),
                                "gained": int(original <= eps and hit),
                            }
                        )
            tests.extend(subset)
            by_method.append({**head, **counts(subset)})
    if max(r["l2"] for r in controls) >= cfg["numerical_tolerance"]:
        raise ValueError("Failed the order or duplicate control")
    robust, by_word = [], []
    for (v, m), subset in groups_by(tests, "variant", "method").items():
        consensus = []
        for (i,), rows in groups_by(subset, "id").items():
            if sorted(r["seed"] for r in rows) != (
                cfg["seeds"][:1] if m == "path_mean" else cfg["seeds"]
            ):
                raise ValueError("Missing or duplicated seed")
            consensus.append(
                {**records[i], **{k: int(all(r[k] for r in rows)) for k in ("sense", "four", "joint")}}
            )
        if len(consensus) != 192:
            raise ValueError("Incomplete base scores")
        head = {"variant": v, "method": m}
        robust.append({**head, **counts(consensus)})
        for (w,), rows in groups_by(consensus, "word").items():
            by_word.append({**head, "word": w, **counts(rows)})
    return {
        "details": tests,
        "controls": controls,
        "by-method": by_method,
        "robust": robust,
        "by-word": by_word,
        "changes": changes,
    }


def check_four(source, scores):
    with (source / "summaries/rankings.csv").open(encoding="utf8", newline="") as fh:
        prev = {
            (
                r["split"],
                r["pair"],
                r["method"],
                r["seed"],
                r["direction"],
                r["side"],
                r["binding"],
            ): int(r["four"])
            for r in csv.DictReader(fh)
        }
    for row in scores:
        if row["variant"] != "vectors" or row["method"] not in (
            "path_mean",
            "association",
            "context_association",
        ):
            continue
        direction = "original_to_alias" if row["form"] == "original" else "alias_to_original"
        key = (
            row["split"],
            str(row["pair"]),
            row["method"],
            str(row["seed"]),
            direction,
            str(row["side"]),
            str(row["binding"]),
        )
        if prev[key] != row["four"]:
            raise ValueError("4-way result differs from original run")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--mode", choices=("score", "verify", "finalize"), required=True)
    args = parser.parse_args()
    run = resolve_run(args.run)
    m = validate_run(run)
    cfg = m["config"]
    if m["benchmark"] != "set-readout" or m["harness"] != "offline-numpy":
        parser.error("Expected an offline set-readout run")
    scoring = args.mode == "score"
    if args.mode != "verify":
        if m["status"] not in (("planned", "running") if scoring else ("running",)):
            parser.error("Expected an unfinished experiment")
        assert_run_writable(run)
    source = resolve_run(cfg["source_run"])
    if validate_run(source)["status"] != "complete":
        raise ValueError("Source must be complete")
    for base, field in ((source, "source_sha256"), (ROOT, "inputs_sha256")):
        for key, digest in cfg[field].items():
            if sha(base / key) != digest:
                raise ValueError(f"Changed input {key}")
    if scoring:
        m.setdefault("started_at", now())
        m.update(kind="replay", status="running")
        save(run / "manifest.json", m)
    meta, raw = extract(source, cfg)
    folder = run / "raw"
    if scoring:
        save(folder / "inputs.json", meta)
        for key, x in raw.items():
            np.savez_compressed(folder / (key + ".npz"), **x)
        save(
            run / "configs/raw-sha256.json",
            {p.name: sha(p) for p in sorted(folder.iterdir()) if p.is_file()},
        )
    elif read(run / "configs/raw-sha256.json") != {
        p.name: sha(p) for p in sorted(folder.iterdir()) if p.is_file()
    }:
        raise ValueError("Changed archive")
    if meta != read(folder / "inputs.json"):
        raise ValueError("Metadata mismatch")
    for key, x in raw.items():
        with np.load(folder / (key + ".npz"), allow_pickle=False) as f:
            if set(x) != set(f.files) or any(not np.array_equal(v, f[k]) for k, v in x.items()):
                raise ValueError("Cannot reproduce " + key)
            raw[key] = {k: f[k] for k in f.files}
    result = tables(meta, raw, cfg)
    check_four(source, result["details"])
    hits = {r["method"]: r["joint8"] for r in result["robust"] if r["variant"] == "vectors"}
    summary = {
        "outcome": "passed" if max(hits.values()) == 24 else "partial",
        "headline": "Reading a known file or folder from one fixed vector for 100 paths",
        "all_eight_sense_and_four_way_out_of_24": hits,
        "max_control_l2": max(r["l2"] for r in result["controls"]),
        "new_model_calls": 0,
    }
    if scoring:
        for key, rows in result.items():
            (run / "summaries" / (key + ".csv")).write_bytes(write_table(rows))
        save(run / "summary.json", summary)
    else:
        if read(run / "summary.json") != summary:
            raise ValueError("Summary mismatch")
        for key, rows in result.items():
            if write_table(rows) != (run / "summaries" / (key + ".csv")).read_bytes():
                raise ValueError("Table does not reproduce: " + key)
        if args.mode == "finalize":
            head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
            dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT))
            if not (run / "source-manifest.json").exists():
                save(
                    run / "source-manifest.json", {"git_commit": head, "git_dirty": dirty, "files": {}}
                )
            add_snapshot(run, [ROOT / p for p in cfg["inputs_sha256"]])
            m.update(status="complete", finished_at=now())
            save(run / "manifest.json", m)
    print(summary)


if __name__ == "__main__":
    main()
