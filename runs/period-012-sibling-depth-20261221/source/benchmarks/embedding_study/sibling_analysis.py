"""Offline analysis of alternative contexts at each depth. Select on original cues only."""

import argparse
import os
from pathlib import Path
import sys

os.environ["OPENBLAS_NUM_THREADS"] = "1"
import numpy as np

from path_metrics import read, sha, unit, distance, aggregation, groups_by, write_table, branches
from path_analysis import verify_archive, standard_schedules
from sibling_cases import generate, opening

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
from local_llm_benchmarks.study import ROOT, assert_run_writable, now, resolve_run, save, validate_run


def observations(run, index):
    saved = read(run / "configs/blocks.json")
    verify_archive(run, saved)
    if saved.keys() != index["blocks"].keys():
        raise ValueError("Incomplete sibling sweep")
    states = {}
    counts = []
    for name, block in index["blocks"].items():
        with np.load(run / "raw" / (name + ".npz"), allow_pickle=False) as data:
            keys = block["ids"]
            n = len(keys)
            if list(data["ids"]) != keys or data["calls"].tolist() != [1] * n:
                raise ValueError("Unexpected number of examples or forward calls")
            v, z = data["targets"], data["sets"]
            if (
                v.shape != (n, 768)
                or z.shape != (n, 2, 768)
                or any(
                    not np.isfinite(x).all() or np.max(abs(np.linalg.norm(x, axis=-1) - 1)) > 1e-5
                    for x in (v, z)
                )
            ):
                raise ValueError("Invalid projected sibling vector")
            h = data["layers"] if block["trace"] else None
            if h is not None and (h.shape != (n, 24, 512) or not np.isfinite(h).all()):
                raise ValueError("Invalid trace")
            for k, i in enumerate(keys):
                r = index["samples"][i]
                length = sum(len(index["tokens"][p]) for p in r["ids"])
                if length != data["tokens"][k]:
                    raise ValueError("Missing or extra tokens")
                counts.append(length)
                key = (block["method"], r["n"], r["word"], r["form"], r["side"])
                if key in states:
                    raise ValueError("Duplicate observation")
                states[key] = (unit(v[k]), h[k] if h is not None else None)
    return states, counts


def contributions(score_a, score_b, threshold, eps):
    a, b = score_a - threshold, threshold - score_b
    return {
        "threshold": threshold,
        "a_margin": a,
        "b_margin": b,
        "mean_margin": (a + b) / 2,
        "both": int(min(a, b) > eps),
        "directions": int(a > eps) + int(b > eps),
        "shift": int((a + b) / 2 > eps),
    }


def compare_groups(states):
    checks = []
    for key, (v, h) in states.items():
        method, n, word, form, side = key
        if n != 100:
            continue
        x, y = states[method, 5, word, form, side]
        dz = np.linalg.norm(unit(h) - unit(y), axis=1)
        checks.append(
            {
                "method": method,
                "word": word,
                "form": form,
                "side": side,
                "target_l2": distance(v, x),
                "max_layer_l2": float(dz.max()),
                "max_at": int(np.argmax(dz)) + 1,
            }
        )
    return checks


def score_methods(states, words, refs, hidden, eps):
    scores = []
    trajectories = []
    probes = []

    def logit(method, w, f, k):
        v = states[method, 5, w, f, k][0]
        return float(v @ (refs[w][0] - refs[w][1]))

    for method in standard_schedules():
        edge, m = opening(method)
        prefix = 24 - m if edge == "upper" or m == 0 else 0
        for w in words:
            closed = logit("closed", w, "baseline", 0)
            left, right = (logit(method, w, "baseline", i) for i in range(2))
            thresholds = {
                "raw": 0.0,
                "closed": closed,
                "notes": left,
                "generic": right,
                "average": (left + right) / 2,
            }
            for form in ("original", "alias"):
                tag = {"method": method, "edge": edge, "m": m, "word": w, "form": form}
                a, b = (logit(method, w, form, k) for k in range(2))
                (v, h), (x, y) = [states[method, 5, w, form, k] for k in range(2)]
                layers = None if h is None else np.stack((h, y))
                raw = []
                branches(raw, trajectories, tag, refs[w], np.stack((v, x)), layers, hidden[w], eps)
                leak = None
                if prefix and layers is not None:
                    leak = float(np.linalg.norm(unit(h[:prefix]) - unit(y[:prefix]), axis=1).max())
                probes.append(
                    {
                        **raw[0],
                        "prior_max": leak,
                        "closed_offset": closed,
                        "notes_offset": left,
                        "generic_offset": right,
                    }
                )
                for kind, t in thresholds.items():
                    item = contributions(a, b, t, eps)
                    if kind == "raw" and item["both"] != raw[0]["both"]:
                        raise ValueError("Inconsistent sense scores")
                    scores.append({**tag, "offset": kind, **item})
    return scores, probes, trajectories


def choose(scores):
    ranks = list(
        aggregation(
            scores,
            ["method", "edge", "m", "offset", "form"],
            ["both", "directions", "shift"],
            ["mean_margin", "a_margin", "b_margin"],
        )
    )
    selected = []
    comparable = []
    for (kind, method), group in groups_by(scores, "offset", "method").items():
        cohorts = groups_by(group, "word")
        common = [k[0] for k, records in cohorts.items() if all(x["both"] for x in records)]
        a, b = [
            next(
                x for x in ranks if x["method"] == method and x["offset"] == kind and x["form"] == form
            )
            for form in ("original", "alias")
        ]
        comparable.append(
            {
                "method": method,
                "edge": a["edge"],
                "m": a["m"],
                "offset": kind,
                "original": a["both"],
                "original_dir": a["directions"],
                "original_shift": a["shift"],
                "alias": b["both"],
                "alias_dir": b["directions"],
                "alias_shift": b["shift"],
                "retained": len(common),
                "words": " ".join(common),
            }
        )
    for group in groups_by(comparable, "offset").values():
        selected.append(
            min(group, key=lambda x: (-x["original"], -x["original_dir"], x["m"], x["edge"] != "lower"))
        )
    return ranks, comparable, selected


def results(run, index, cfg):
    states, counts = observations(run, index)
    with np.load(run / "raw/references.npz", allow_pickle=False) as data:
        refs = {w: unit(unit(data["ref_" + w]).mean(axis=1)) for w in index["words"]}
        hidden = {w: unit(unit(data["layers_" + w]).mean(axis=1)) for w in index["words"]}
    checks = compare_groups(states)
    scores, probes, layers = score_methods(states, index["words"], refs, hidden, cfg["margin"])
    ranks, comparable, selected = choose(scores)
    maxima = {
        "target_l2": max(c["target_l2"] for c in checks),
        "layer_l2": max(c["max_layer_l2"] for c in checks),
        "before_opening_l2": max(r["prior_max"] for r in probes if r["prior_max"] is not None),
    }
    if (len(scores), len(checks), len(probes), len(states), len(selected)) != (5760, 72, 1152, 3528, 5):
        raise ValueError("Sibling coverage mismatch")
    ok = max(maxima.values()) <= cfg["numerical_tolerance"]
    summary = {
        "outcome": "passed" if ok and selected[0]["retained"] == len(index["words"]) else "partial",
        "headline": "48 opening schedules in five-file groups with 72 matched checks at 100 files",
        "set_evaluations": len(states),
        "max_tokens": max(counts),
        "min_tokens": min(counts),
        "control_maxima": maxima,
        "controls_pass": ok,
        "selected_on_original_cues": selected,
    }
    return summary, {
        "thresholds": scores,
        "senses": probes,
        "layers": layers,
        "isolation": checks,
        "summary": ranks,
        "comparison": comparable,
        "selected": selected,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--mode", choices=("score", "verify", "finalize"), required=True)
    args = parser.parse_args()
    run = resolve_run(args.run)
    m = validate_run(run)
    cfg = m["config"]
    if m["benchmark"] != "sibling-depth" or m["harness"] != "transformers":
        parser.error("Expected a sibling run")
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
        raise ValueError("Changed sibling inventory")
    if sha(run / "raw/references.npz") != cfg["reference_sha256"]:
        raise ValueError("Changed sense reference vectors")
    summary, tables = results(run, index, cfg)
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
