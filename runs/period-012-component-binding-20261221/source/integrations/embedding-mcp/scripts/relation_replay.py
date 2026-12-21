"""Evaluate the independent MCP vectors on unseen and development pairings."""

import argparse
import os
from pathlib import Path
import sys

os.environ["OPENBLAS_NUM_THREADS"] = "1"

ROOT = Path(__file__).resolve().parents[3]
HERE = ROOT / "benchmarks/embedding_study"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "src"))
from path_metrics import aggregation, groups_by, read, sha, summary_pair, write_table
from relation_cases import audit_grams, inventory, specifications
from relation_embedding import AssociationEncoder
from path_replay import decode
from path_analysis import add_snapshot
from local_llm_benchmarks.study import assert_run_writable, now, resolve_run, save, validate_run


def vocabulary(run, cfg):
    names = read(run / "raw/inputs.json")
    if names != inventory(ROOT) or len(names) != cfg["total_texts"]:
        raise ValueError("Vocabulary differs from the registered fixture")
    items = []
    for j in (0, 1):
        job = read(run / "raw" / f"job-{j}.json")
        spec = job["response"]
        if spec["identity"]["model_sha256"] != cfg["model_sha256"]:
            raise ValueError("MCP model changed")
        pages = sorted((run / "raw").glob(f"batch-{j}-*.json"))
        offset = 0
        for path in pages:
            page = read(path)
            assert page["job_id"] == spec["job_id"] and page["state"] == "completed"
            assert page["total"] == page["done"] == job["count"]
            for item in page["items"]:
                if item["index"] != offset or len(items) != job["offset"] + offset:
                    raise ValueError("Missing or duplicated reply")
                items.append(decode(item, spec["identity"]))
                offset += 1
        if offset != job["count"] or read(pages[-1])["next_cursor"] is not None:
            raise ValueError("Full job output required")
    return dict(zip(names, items, strict=True))


def evaluate(raw, cfg):
    rows = []
    fixtures = list(specifications(ROOT))
    for meta, variants in fixtures:
        audit_grams(variants, meta["depth"])
    for seed in cfg["seeds"]:
        encoder = AssociationEncoder(raw, seed)
        for meta, variants in fixtures:
            vectors = [encoder.encode(variants[label]) for label in "ABPQ"]
            for key in vectors[0]:
                if seed != cfg["seeds"][0] and key in ("path_mean", "components"):
                    continue
                pair = summary_pair(*(v[key] for v in vectors), cfg["threshold"])
                rows.append({**meta, "seed": seed, "method": key, **pair})
                if key == "components" or (key == "adjacent" and meta["depth"] >= 1):
                    if max(pair["source_l2"], pair["candidate_l2"]) > 1e-10:
                        raise ValueError("A short-fragment negative control leaked the pairing")
    counts = list(
        aggregation(
            rows,
            ["split", "layout", "depth", "method", "seed"],
            ["both", "directions", "both_sign", "paired_preference", "paired_sign"],
            ["mean_margin", "source_l2", "contrast_cos"],
        )
    )
    # An independent semantic pair counts once, however many depths and seeds were tested.
    robust = []
    for (split, layout, method), items in groups_by(rows, "split", "layout", "method").items():
        pairs = groups_by(items, "pair")
        robust.append(
            {
                "split": split,
                "layout": layout,
                "method": method,
                "pairs": len(pairs),
                "all_depths_and_seeds": sum(all(x["both"] for x in p) for p in pairs.values()),
                "at_least_one": sum(any(x["both"] for x in p) for p in pairs.values()),
            }
        )
    return {"contrasts": rows, "by-depth": counts, "robust": robust}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--mode", choices=("score", "verify", "finalize"), required=True)
    args = parser.parse_args()
    run = resolve_run(args.run)
    m = validate_run(run)
    cfg = m["config"]
    if m["benchmark"] != "path-relations" or m["harness"] != "embedding-mcp":
        parser.error("Expected a path-relations MCP measurement")
    if args.mode != "verify":
        if m["status"] != "running":
            parser.error("Expected a running measurement")
        assert_run_writable(run)
    for key, digest in cfg["inputs_sha256"].items():
        if sha(ROOT / key) != digest:
            raise ValueError(f"Source changed: {key}")
    vectors = vocabulary(run, cfg)
    tables = evaluate(vectors, cfg)
    robustness = [r for r in tables["robust"] if r["split"] != "original" and r["method"] == "combined"]
    success = all(r["pairs"] == r["all_depths_and_seeds"] for r in robustness)
    summary = {
        "outcome": "passed" if success else "partial",
        "headline": f"{len(vectors)} MCP texts; 36 pairs x 4 depths x 3 layouts; three projection seeds",
        "new_pairs_combined": robustness,
    }
    raw_sha = {p.name: sha(p) for p in sorted((run / "raw").glob("*.json"))}
    if args.mode == "score":
        for key, rows in tables.items():
            (run / "summaries" / (key + ".csv")).write_bytes(write_table(rows))
        save(run / "summary.json", summary)
        save(run / "configs/raw-sha256.json", raw_sha)
    else:
        assert raw_sha == read(run / "configs/raw-sha256.json")
        assert summary == read(run / "summary.json")
        for key, rows in tables.items():
            if write_table(rows) != (run / "summaries" / (key + ".csv")).read_bytes():
                raise ValueError(f"Changed table {key}")
        if args.mode == "finalize":
            paths = [
                Path(__file__).resolve(),
                Path(__file__).resolve().with_name("path_replay.py"),
                Path(__file__).resolve().with_name("folder_request.py"),
                *(HERE / k for k in ("relation_embedding.py", "path_metrics.py", "path_analysis.py")),
                *(ROOT / "src/local_llm_benchmarks" / k for k in ("study.py", "periods.py")),
                *(ROOT / k for k in cfg["inputs_sha256"]),
            ]
            if not (run / "source-manifest.json").exists():
                import subprocess

                head = subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
                ).strip()
                save(run / "source-manifest.json", {"git_commit": head, "git_dirty": True, "files": {}})
            add_snapshot(run, paths)
            m.update(status="complete", finished_at=now())
            save(run / "manifest.json", m)
    print(summary)


if __name__ == "__main__":
    main()
