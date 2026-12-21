"""Paired test of raw and baseline-adjusted sense scores on unseen target words."""

import argparse
import os
from pathlib import Path
import sys

os.environ["OPENBLAS_NUM_THREADS"] = "1"
import numpy as np

from path_metrics import read, sha, unit, distance, write_table
from sibling_analysis import contributions, observations
from sibling_cases import opening
from transfer_cases import generate

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
from local_llm_benchmarks.study import ROOT, assert_run_writable, now, resolve_run, save, validate_run


def metrics(run, index, cfg, states, counts):
    details, checks, layers, rows = [], [], [], []
    if len(states) != 480:
        raise ValueError("Expected 24 words in two contexts and ten schedules")
    with np.load(run / "raw/references.npz", allow_pickle=False) as bank:
        for w in index["words"]:
            ref_a, ref_b = unit(unit(bank["ref_" + w]).mean(axis=1))
            diff = ref_a - ref_b
            hidden = unit(unit(bank["layers_" + w]).mean(axis=1))
            delta = hidden[0] - hidden[1]
            single = unit(bank["single_" + w])
            baseline = float(single @ diff)
            h = unit(bank["single_layers_" + w])
            for method in cfg["methods"]:
                edge, m = opening(method)
                n = 24 - m if edge == "upper" or not m else 0
                (a, x), (b, y) = [states[method, 100, w, "new", side] for side in (0, 1)]
                x, y = unit(x), unit(y)
                meta = {"method": method, "word": w}
                checks.append(
                    {
                        **meta,
                        "prefix": n,
                        "closed_l2": max(distance(a, single), distance(b, single)) if not m else None,
                        "prefix_l2": float(np.linalg.norm(x[:n] - y[:n], axis=1).max()) if n else None,
                        "single_prefix_l2": max(
                            float(np.linalg.norm(v[:n] - h[:n], axis=1).max()) for v in (x, y)
                        )
                        if n
                        else None,
                    }
                )
                for j in range(24):
                    layers.append(
                        {
                            **meta,
                            "layer": j + 1,
                            "l2": distance(x[j], y[j]),
                            "score_a": float(x[j] @ delta[j]),
                            "score_b": float(y[j] @ delta[j]),
                            "singleton": float(h[j] @ delta[j]),
                        }
                    )
                sa, sb = float(a @ diff), float(b @ diff)
                for k, off in (("raw", 0.0), ("single", baseline)):
                    details.append(
                        {
                            **meta,
                            "offset": k,
                            "score_a": sa,
                            "score_b": sb,
                            "singleton": baseline,
                            "l2": distance(a, b),
                            **contributions(sa, sb, off, cfg["margin"]),
                        }
                    )
    for method in cfg["methods"]:
        for offset in ("raw", "single"):
            group = [r for r in details if r["method"] == method and r["offset"] == offset]
            if len(group) != 24:
                raise ValueError("Missing scores")
            rows.append(
                {
                    "method": method,
                    "offset": offset,
                    **{k: sum(r[k] for r in group) for k in ("both", "directions", "shift")},
                    "median_gap": float(np.median([r["mean_margin"] for r in group])),
                    "median_l2": float(np.median([r["l2"] for r in group])),
                    "words": " ".join(r["word"] for r in group if r["both"]),
                    "failed": " ".join(r["word"] for r in group if not r["both"]),
                }
            )
    wins = {(r["method"], r["offset"]): set(r["words"].split()) for r in rows}
    matched = []
    for method in cfg["methods"]:
        a, b = wins[method, "raw"], wins[method, "single"]
        matched.append(
            {
                "method": method,
                "same_hit": len(a & b),
                "gained": len(b - a),
                "lost": len(a - b),
                "same_miss": 24 - len(a | b),
                "added_words": " ".join(sorted(b - a)),
                "lost_words": " ".join(sorted(a - b)),
            }
        )
    limits = {
        k: max(r[k] for r in checks if r[k] is not None)
        for k in ("closed_l2", "prefix_l2", "single_prefix_l2")
    }
    ok = max(limits.values()) <= cfg["numerical_tolerance"]
    primary = {f"{m}_{off}": len(wins[m, off]) for m, off in cfg["comparisons"]}
    info = {
        "outcome": "passed" if ok and primary["upper-14_single"] == 24 else "partial",
        "headline": "Matched context swaps in 100 paths for 24 new target words",
        "set_evaluations": len(states),
        "min_tokens": min(counts),
        "max_tokens": max(counts),
        "controls_pass": ok,
        "control_maxima": limits,
        "both_of_24": primary,
    }
    return info, {
        "thresholds": details,
        "summary": rows,
        "changes": matched,
        "controls": checks,
        "layers": layers,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--mode", choices=("score", "verify", "finalize"), required=True)
    args = parser.parse_args()
    run = resolve_run(args.run)
    m = validate_run(run)
    cfg = m["config"]
    if m["benchmark"] != "sense-transfer" or m["harness"] != "transformers":
        parser.error("Expected a sense transfer run")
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
    original = generate(ROOT, cfg)
    if any(index[k] != v for k, v in original.items()):
        raise ValueError("Changed transfer inventory")
    if sha(run / "raw/references.npz") != read(run / "configs/collected.json")["reference_sha256"]:
        raise ValueError("Changed sense reference vectors")
    summary, tables = metrics(run, index, cfg, *observations(run, index))
    for name, rows in tables.items():
        output = run / "summaries" / (name + ".csv")
        calculated = write_table(rows)
        if args.mode == "score":
            output.write_bytes(calculated)
        elif calculated != output.read_bytes():
            raise ValueError(f"Cannot reproduce {name}")
    if args.mode == "score":
        save(run / "summary.json", summary)
    elif read(run / "summary.json") != summary:
        raise ValueError("Summary did not reproduce")
    if args.mode == "finalize":
        m.update(status="complete", finished_at=now())
        save(run / "manifest.json", m)
    print(summary)


if __name__ == "__main__":
    main()
