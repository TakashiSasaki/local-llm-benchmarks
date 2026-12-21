"""Test folder semantics and long-distance bindings jointly from the same raw call."""

import argparse
import os
from pathlib import Path
import sys

os.environ["OPENBLAS_NUM_THREADS"] = "1"
import numpy as np

from joint_cases import build_joint, delta_code, paths_from, features
from one_pass_analysis import read_chunks
from path_analysis import verify_archive, add_snapshot
from path_metrics import read, sha, unit, summary_pair, groups_by, distance, write_table, aggregation

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
from local_llm_benchmarks.study import ROOT, assert_run_writable, now, resolve_run, save, validate_run


def extract(run, index, journal, cfg):
    records = index["records"]
    all_outputs = {}
    targets = []
    diagnostics = []
    independent = {}
    for ids, data in read_chunks(run, journal, "joint", len(records)):
        vector_keys = [i for j in ids for i in records[j]["texts"]]
        stem_keys = [i for j in ids for i in dict.fromkeys(records[j]["ids"])]
        vectors = delta_code(vector_keys, data["vectors"], True)
        stems = delta_code(stem_keys, data["stems"], True).reshape(len(ids), 100, 768)
        for x in (vectors, stems):
            if not np.isfinite(x).all() or np.max(abs(np.linalg.norm(x, axis=-1) - 1.0)) > 1e-5:
                raise ValueError("Corrupt unit vectors")
        start = 0
        tokens = data["tokens"]
        for k, i in enumerate(ids):
            rec = records[i]
            paths = paths_from(index, rec)
            n = len(rec["texts"])
            names = [index["texts"][j] for j in rec["texts"]]
            size = sum(len(index["tokens"][j]) for j in rec["texts"])
            if size != tokens[k] or len(set(paths)) != 100:
                raise ValueError("Wrong token or path count")
            lookup = dict(zip(names, vectors[start : start + n], strict=True))
            start += n
            if paths[rec["target"]] != ("data", "red", rec["word"] + ".txt"):
                raise ValueError("Target moved")
            targets.append(stems[k, rec["target"]])
            delta = max(distance(independent.setdefault(w, lookup[w]), lookup[w]) for w in names[100:])
            diagnostics.append(
                {"id": i, "tokens": size, "packed_units": n, "max_repeated_component_l2": delta}
            )
            for seed in cfg["seeds"]:
                result = features(paths, lookup, stems[k], seed)
                if set(result) != set(cfg["methods"]):
                    raise ValueError("Unexpected readout")
                for key, v in result.items():
                    if key == "path_mean" and seed != cfg["seeds"][0]:
                        continue
                    all_outputs.setdefault((key, seed), []).append(v)
    return {k: unit(v) for k, v in all_outputs.items()}, unit(targets), diagnostics


def score_four(matrix, meta, eps):
    for name, m in (("original_to_alias", matrix), ("alias_to_original", matrix.T)):
        for i in range(4):
            # Order within the fixture is (sense, binding) = 00, 01, 10, 11.
            correct = float(m[i, i])
            binding = float(m[i, i ^ 1])
            context = float(m[i, i ^ 2])
            other = float(m[i, i ^ 3])
            margin = correct - max(binding, context, other)
            yield {
                **meta,
                "direction": name,
                "side": i // 2,
                "binding": i % 2,
                "match": correct,
                "flip_binding": binding,
                "flip_context": context,
                "flip_both": other,
                "margin": margin,
                "binding_margin": correct - binding,
                "context_margin": correct - context,
                "four": int(margin > eps),
                "four_sign": int(margin > 1e-12),
                "binding_win": int(correct - binding > eps),
                "context_win": int(correct - context > eps),
            }


def all_tables(run, index, cfg, embeddings, targets, diagnostics):
    refs = {}
    with np.load(run / "raw/references.npz", allow_pickle=False) as data:
        for w in index["words"]:
            refs[w] = unit(unit(data["ref_" + w]).mean(axis=1))
    groups = {}
    controls = []
    words = []
    tests = []
    for i, r in enumerate(index["records"]):
        key = (r["split"], r["pair"], r["word"])
        lookup = groups.setdefault(key, {})
        label = (r["form"], r["side"], r["binding"])
        if r["order"] == "base":
            if label in lookup:
                raise ValueError("Duplicate base item")
            lookup[label] = i
            continue
        baseline = lookup[label]
        for (method, seed), matrix in embeddings.items():
            controls.append(
                {
                    "split": r["split"],
                    "word": r["word"],
                    "method": method,
                    "seed": seed,
                    "order": r["order"],
                    "set_l2": distance(matrix[baseline], matrix[i]),
                    "target_l2": distance(targets[baseline], targets[i]),
                }
            )
    if len(groups) != 24 or not all(len(v) == 8 for v in groups.values()):
        raise ValueError("Missing joint tests")
    eps = cfg["margin"]
    for (split, pair, word), ids in groups.items():
        meta = {"split": split, "pair": pair, "word": word}
        left, right = ([ids[f, s, b] for s in (0, 1) for b in (0, 1)] for f in ("original", "alias"))
        for (method, seed), matrix in embeddings.items():
            m = matrix[left] @ matrix[right].T
            tests.extend(score_four(m, {**meta, "method": method, "seed": seed}, eps))
        for form in ("original", "alias"):
            for binding in (0, 1):
                t = [targets[ids[form, s, binding]] for s in (0, 1)]
                other = max(distance(t[s], targets[ids[form, s, 1 - binding]]) for s in (0, 1))
                words.append(
                    {
                        **meta,
                        "form": form,
                        "binding": binding,
                        "different_branch_l2": other,
                        **summary_pair(*t, *refs[word], eps),
                    }
                )
    grouped = []
    for (split, method, seed), rows in groups_by(tests, "split", "method", "seed").items():
        pairs = groups_by(rows, "pair")
        grouped.append(
            {
                "split": split,
                "method": method,
                "seed": seed,
                "queries": len(rows),
                "four": sum(r["four"] for r in rows),
                "four_sign": sum(r["four_sign"] for r in rows),
                "binding_win": sum(r["binding_win"] for r in rows),
                "context_win": sum(r["context_win"] for r in rows),
                "pairs": len(pairs),
                "perfect_8": sum(all(x["four"] for x in vs) for vs in pairs.values()),
                "median_margin": float(np.median([x["margin"] for x in rows])),
            }
        )
    lexical = []
    for (form, w), observations in groups_by(words, "form", "word").items():
        if len(observations) != 4:
            raise ValueError(
                "A semantic pair must be checked in both languages and both binding states"
            )
        lexical.append(
            {
                "form": form,
                "word": w,
                "both_every_time": int(all(x["both"] for x in observations)),
                "both_ever": int(any(x["both"] for x in observations)),
                "min_a_margin": min(x["a_margin"] for x in observations),
                "min_b_margin": min(x["b_margin"] for x in observations),
            }
        )
    lexical_scores = list(
        aggregation(
            lexical, ["form"], ["both_every_time", "both_ever"], ["min_a_margin", "min_b_margin"]
        )
    )
    quality = {
        "order_or_duplicate": max(x["set_l2"] for x in controls),
        "target_reordering": max(x["target_l2"] for x in controls),
        "target_branch": max(x["different_branch_l2"] for x in words),
        "component_reuse": max(x["max_repeated_component_l2"] for x in diagnostics),
    }
    ok = all(x <= cfg["numerical_tolerance"] for x in quality.values())
    perfect = [k for k, g in groups_by(tests, "method", "seed").items() if all(x["four"] for x in g)]
    summary = {
        "outcome": "passed"
        if ok and perfect and all(r["both_every_time"] for r in lexical)
        else "partial",
        "headline": "204 one-call sets of 100 paths, two orthogonal assignments and 4-way retrieval",
        "max_tokens": max(x["tokens"] for x in diagnostics),
        "min_tokens": min(x["tokens"] for x in diagnostics),
        "controls_pass": ok,
        "controls": quality,
        "senses": lexical_scores,
        "perfect_readouts": [list(k) for k in perfect],
    }
    return summary, {
        "rankings": tests,
        "summary": grouped,
        "senses": words,
        "by-word": lexical,
        "order": controls,
        "packing": diagnostics,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--mode", choices=("score", "verify", "finalize"), required=True)
    args = parser.parse_args()
    run = resolve_run(args.run)
    m = validate_run(run)
    cfg = m["config"]
    if m["benchmark"] != "path-joint" or m["harness"] != "transformers":
        parser.error("Expected a joint run")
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
    original = build_joint(ROOT, cfg["seed"])
    if (
        any(index[k] != v for k, v in original.items())
        or sha(run / "raw/references.npz") != cfg["reference_sha256"]
    ):
        raise ValueError("Changed inputs or sense references")
    journal = read(run / "configs/blocks.json")
    verify_archive(run, journal)
    vectors, targets, details = extract(run, index, journal, cfg)
    summary, tables = all_tables(run, index, cfg, vectors, targets, details)
    arrays = {**{k + "_" + str(s): v for (k, s), v in vectors.items()}, "targets": targets}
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
                raise ValueError("Cannot reproduce joint vectors")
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
