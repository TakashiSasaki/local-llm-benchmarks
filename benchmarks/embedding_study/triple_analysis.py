"""Replay the word triples from a one-pass run, with no model or network access."""

import argparse
import os
from pathlib import Path
import sys
from functools import lru_cache

os.environ["OPENBLAS_NUM_THREADS"] = "1"
import numpy as np

from joint_cases import delta_code
from one_pass_analysis import read_chunks
from path_analysis import verify_archive, add_snapshot
from path_metrics import read, sha, write_table, groups_by, aggregation, retrieval_metrics
from triple_cases import build
from triple_features import inputs, encode, centered, explicit, inner

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
from local_llm_benchmarks.study import ROOT, assert_run_writable, now, resolve_run, save, validate_run


def extract(run, index, ledger):
    parts = []
    diagnostics = []
    for ids, data in read_chunks(run, ledger, "words", len(index["records"])):
        keys = [j for i in ids for j in index["records"][i]["texts"]]
        vectors = delta_code(keys, data["vectors"], True)
        if (
            vectors.shape != (len(keys), 768)
            or not np.isfinite(vectors).all()
            or np.max(np.abs(np.linalg.norm(vectors, axis=1) - 1)) > 1e-5
        ):
            raise ValueError("Invalid packed triple vectors")
        pos = 0
        for i, n in zip(ids, data["tokens"], strict=True):
            r = index["records"][i]
            names = [index["texts"][j] for j in r["texts"]]
            if sum(len(index["tokens"][j]) for j in r["texts"]) != n:
                raise ValueError("Triple length mismatch")
            values = vectors[pos : pos + len(names)]
            parts.append(inputs(r["rows"], dict(zip(names, values, strict=True))))
            pos += len(names)
            diagnostics.append(
                {"id": i, "tokens": int(n), "unit_count": len(names), "forward_calls": 1}
            )
    return parts, diagnostics


def exact_cosines(parts):
    def matrix(i):
        _, table, index = parts[i]
        return centered(table, index)

    norms = []
    for i in range(len(parts)):
        x = matrix(i)
        if i == 0:
            for j in (1, 2):
                a, b = x[:, :, :9], matrix(j)[:, :, :9]
                direct = float((explicit(a) * explicit(b)).sum())
                if not np.isclose(inner(a, b), direct, rtol=1e-10, atol=1e-18):
                    raise ValueError("Incorrect tensor kernel")
        norms.append(float(np.sqrt(inner(x, x))))
    if min(norms) <= 1e-12 or not np.isfinite(norms).all():
        raise ValueError("Degenerate diagnostic")

    @lru_cache(maxsize=None)
    def compare(i, j):
        if i == j:
            return 1.0
        return float(np.clip(inner(matrix(i), matrix(j)) / (norms[i] * norms[j]), -1, 1))

    return norms, lambda i, j: compare(min(i, j), max(i, j))


def results(index, cfg, parts, diagnostics):
    arrays = {}
    exact, similarity = exact_cosines(parts)
    for row, norm in zip(diagnostics, exact, strict=True):
        row["exact_norm"] = norm
    for seed in cfg["seeds"]:
        outputs = [encode(*v, seed) for v in parts]
        for row, (_, norm) in zip(diagnostics, outputs, strict=True):
            row[f"triple_norm_{seed}"] = norm
        for method in outputs[0][0]:
            if method == "phrases" and seed != cfg["seeds"][0]:
                continue
            a = np.stack([v[method] for v, n in outputs])
            if not np.allclose(np.linalg.norm(a, axis=1), 1, rtol=0, atol=1e-10):
                raise ValueError("Degenerate compressed representation")
            arrays[(method, seed)] = a
    threshold = cfg["margin"]
    sizes = cfg["numerical_tolerance"]
    pairs, controls, search = [], [], []
    for method, seed in [*arrays, ("exact", 0)]:
        if method != "exact":
            arr = arrays[method, seed]

            def sim(i, j, arr=arr):
                return float(np.clip(arr[i] @ arr[j], -1, 1))

            def l2(i, j, arr=arr):
                return float(np.linalg.norm(arr[i] - arr[j]))
        else:
            sim = similarity

            def l2(i, j):
                return float(np.sqrt(max(0, 2 - 2 * similarity(i, j))))

        label = {"method": method, "seed": seed}
        for comparison in index["comparisons"]:
            a, b, p, q = comparison["ids"]
            ap, aq, bp, bq = sim(a, p), sim(a, q), sim(b, p), sim(b, q)
            margins = ap - aq, bq - bp, ap - bp, bq - aq
            pairs.append(
                {
                    **label,
                    **{k: v for k, v in comparison.items() if k != "ids"},
                    "ap": ap,
                    "aq": aq,
                    "bp": bp,
                    "bq": bq,
                    "a_margin": margins[0],
                    "b_margin": margins[1],
                    "p_margin": margins[2],
                    "q_margin": margins[3],
                    "source_l2": l2(a, b),
                    "query_l2": l2(p, q),
                    "both": int(min(margins[:2]) > threshold),
                    "reverse": int(min(margins[2:]) > threshold),
                    "all_four": int(min(margins) > threshold),
                    "directions": sum(x > threshold for x in margins),
                    "mean_margin": (margins[0] + margins[1]) / 2,
                }
            )
        for control in index["controls"]:
            controls.append({**label, **control, "l2": l2(control["base"], control["altered"])})
        u, v = index["search"]
        scores = np.array([[sim(i, j) for j in v] for i in u])
        for direction, matrix in (("forward", scores), ("reverse", scores.T)):
            search.append(
                {
                    **label,
                    "direction": direction,
                    "n": len(matrix),
                    **retrieval_metrics(matrix, threshold),
                }
            )
    aggregate = list(
        aggregation(
            pairs,
            ["layout", "language", "method", "seed"],
            ["both", "reverse", "all_four", "directions"],
            ["source_l2", "query_l2", "mean_margin"],
        )
    )
    stable = []
    for (layout, method), group in groups_by(pairs, "layout", "method").items():
        samples = groups_by(group, "language", "example")
        stable.append(
            {
                "layout": layout,
                "method": method,
                "examples": len(samples),
                **{
                    k: sum(all(r[k] for r in g) for g in samples.values())
                    for k in ("both", "reverse", "all_four")
                },
                "all_seeds_distinct": sum(
                    all(min(r["source_l2"], r["query_l2"]) > sizes for r in g) for g in samples.values()
                ),
            }
        )
    checks = {
        "outer": max(r["l2"] for r in controls if r["name"] != "inside"),
        "two_slot": max(max(r["source_l2"], r["query_l2"]) for r in pairs if r["method"] == "pairs"),
    }
    ok = max(checks.values()) <= sizes
    perfect = [
        method
        for method in ("phrases", "triple", "combined", "exact")
        if all(r["all_four"] for r in pairs if r["method"] == method)
    ]
    summary = {
        "outcome": "passed" if ok and perfect else "partial",
        "headline": f"{len(parts)} one-pass word sets with matching pair counts, up to 100 triples",
        "max_tokens": max(d["tokens"] for d in diagnostics),
        "min_tokens": min(d["tokens"] for d in diagnostics),
        "controls_pass": ok,
        "controls": checks,
        "perfect": perfect,
        "examples": 24,
        "set_evaluations": len(parts),
    }
    tables = {
        "scores": pairs,
        "summary": aggregate,
        "robust": stable,
        "controls": controls,
        "search": search,
        "packing": diagnostics,
    }
    return summary, tables, {k + "_" + str(s): a for (k, s), a in arrays.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--mode", choices=("score", "verify", "finalize"), required=True)
    args = parser.parse_args()
    run = resolve_run(args.run)
    m = validate_run(run)
    cfg = m["config"]
    if m["benchmark"] != "sequence-triples" or m["harness"] != "transformers":
        parser.error("Expected a triple run")
    if args.mode != "verify":
        if m["status"] != "running":
            parser.error("Expected a running run")
        assert_run_writable(run)
    if not (run / "configs/collected.json").is_file():
        parser.error("Collection not finished")
    for k, d in cfg["inputs_sha256"].items():
        if sha(ROOT / k) != d:
            raise ValueError(f"Changed input {k}")
    index = read(run / "raw/inputs.json")
    original = build(ROOT, cfg["seed"])
    if any(index[k] != v for k, v in original.items()):
        raise ValueError("Changed triple inventory")
    journal = read(run / "configs/blocks.json")
    verify_archive(run, journal)
    parts, details = extract(run, index, journal)
    summary, tables, arrays = results(index, cfg, parts, details)
    file = run / "summaries/vectors.npz"
    if args.mode == "score":
        np.savez_compressed(file, **arrays)
        for k, rows in tables.items():
            (run / "summaries" / (k + ".csv")).write_bytes(write_table(rows))
        save(run / "summary.json", summary)
    else:
        with np.load(file, allow_pickle=False) as data:
            if set(data.files) != set(arrays) or any(
                not np.array_equal(v, data[k]) for k, v in arrays.items()
            ):
                raise ValueError("Cannot reproduce triple vectors")
        if summary != read(run / "summary.json"):
            raise ValueError("Summary changed")
        for k, rows in tables.items():
            if (run / "summaries" / (k + ".csv")).read_bytes() != write_table(rows):
                raise ValueError(f"Did not reproduce {k}")
        if args.mode == "finalize":
            add_snapshot(
                run,
                [Path(__file__).resolve(), HERE / "one_pass_analysis.py", HERE / "path_analysis.py"],
            )
            m.update(status="complete", finished_at=now())
            save(run / "manifest.json", m)
    print(summary)


if __name__ == "__main__":
    main()
