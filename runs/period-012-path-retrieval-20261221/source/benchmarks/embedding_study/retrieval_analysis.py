"""Score 256 competing assignments of 100 paths, using recorded embeddings only."""

import argparse
import os
from pathlib import Path
import subprocess
import sys

os.environ["OPENBLAS_NUM_THREADS"] = "1"
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MCP = ROOT / "integrations/embedding-mcp/scripts"
sys.path.insert(0, str(MCP))
sys.path.insert(0, str(ROOT / "src"))
from many_bindings import evaluate
from unknown_query import replay_query
from retrieval_diagnosis import diagnostics
from one_pass_analysis import singles_for
from path_analysis import add_snapshot
from path_metrics import read, sha, write_table
from relation_replay import vocabulary
from local_llm_benchmarks.study import assert_run_writable, now, resolve_run, save, validate_run


def source_vectors(tag, cfg):
    run = resolve_run(cfg["source_runs"][tag])
    source = validate_run(run)["config"]
    if tag == "mcp":
        if source["model_sha256"] != cfg["model_sha256"][tag]:
            raise ValueError("Different MCP model")
        values = vocabulary(run, source)
        hashes = read(run / "configs/raw-sha256.json")
        if any(sha(run / "raw" / p) != v for p, v in hashes.items()):
            raise ValueError("MCP evidence changed")
    elif tag == "local":
        if source["assets_sha256"]["model.safetensors"] != cfg["model_sha256"][tag]:
            raise ValueError("Different FP32 checkpoint")
        index = read(run / "raw/inputs.json")
        journal = read(run / "configs/blocks.json")
        singles = singles_for(run, journal, index)
        values = dict(zip(index["texts"], singles, strict=True))
        hashes = {k + ".npz": v["sha256"] for k, v in journal.items() if k.startswith("single-")}
        hashes["inputs.json"] = sha(run / "raw/inputs.json")
        if any(sha(run / "raw" / p) != v for p, v in hashes.items()):
            raise ValueError("Local reference data changed")
    else:
        raise ValueError(tag)
    return values, hashes


def inputs(run, cfg, tag, mode):
    path = run / "raw" / f"{tag}-texts.npz"
    if mode in ("score", "preview"):
        values, hashes = source_vectors(tag, cfg)
        if mode == "score":
            np.savez_compressed(
                path, names=np.array(list(values)), vectors=np.stack(list(values.values()))
            )
            save(run / "configs" / f"{tag}-source.json", hashes)
        return values
    values, hashes = source_vectors(tag, cfg)
    if read(run / "configs" / f"{tag}-source.json") != hashes:
        raise ValueError(f"Upstream evidence changed for {tag}")
    with np.load(path, allow_pickle=False) as archive:
        if archive["names"].tolist() != list(values) or not np.array_equal(
            archive["vectors"], np.stack(list(values.values()))
        ):
            raise ValueError(f"Copied text vectors differ from {tag} originals")
        return dict(zip(archive["names"].tolist(), archive["vectors"], strict=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--mode", choices=("preview", "score", "verify", "finalize"), required=True)
    args = parser.parse_args()
    run = resolve_run(args.run)
    m = validate_run(run)
    cfg = m["config"]
    if m["benchmark"] != "path-retrieval" or m["harness"] != "offline-numpy":
        parser.error("Specify an offline path retrieval run")
    if args.mode in ("score", "finalize"):
        if m["status"] not in (("planned", "running") if args.mode == "score" else ("running",)):
            parser.error("Expected an unfinished experiment")
        assert_run_writable(run)
        if args.mode == "score":
            m.setdefault("started_at", now())
            m.update(kind="replay", status="running")
            save(run / "manifest.json", m)
    for key, digest in cfg["inputs_sha256"].items():
        if sha(ROOT / key) != digest:
            raise ValueError(f"Changed fixture {key}")
    tables = {}
    for tag in ("mcp",) if args.mode == "preview" else ("mcp", "local"):
        values = inputs(run, cfg, tag, args.mode)
        current, raw = evaluate(ROOT, values, cfg, tag)
        extended, extra = replay_query(ROOT, values, cfg, tag)
        current.update(extended)
        current.update(diagnostics(ROOT, values, tag, raw, extra, cfg))
        raw.update({"query_" + key: arr for key, arr in extra.items()})
        for key, rows in current.items():
            tables.setdefault(key, []).extend(rows)
        filename = run / "raw" / f"{tag}-results.npz"
        if args.mode == "score":
            np.savez_compressed(filename, **raw)
        elif args.mode != "preview":
            with np.load(filename, allow_pickle=False) as old:
                if set(old.files) != set(raw) or any(
                    not np.array_equal(old[k], v) for k, v in raw.items()
                ):
                    raise ValueError(f"Did not exactly reproduce {tag}")
    selected = [
        r
        for r in tables["rankings"]
        if r["normalization"] == "raw"
        and r["split"] == "new"
        and r["direction"] == "original_to_alias"
        and r["seed"] in (0, cfg["seeds"][0])
    ]
    summary = {
        "outcome": "passed"
        if all(r["top1"] == r["queries"] for r in selected if r["method"] == "combined")
        else "partial",
        "headline": "Offline retrieval of 256 sets of 100 paths per fixture",
        "direct_check_max_error": max(r["absolute_error"] for r in tables["checks"]),
        "new_24_pairs_first_seed": {
            tag: {r["method"]: r["top1"] for r in selected if r["backend"] == tag}
            for tag in dict.fromkeys(r["backend"] for r in selected)
        },
    }
    directory = ROOT / ".local" / run.name if args.mode == "preview" else run / "summaries"
    if args.mode in ("score", "preview"):
        directory.mkdir(parents=True, exist_ok=True)
        for name, rows in tables.items():
            (directory / (name + ".csv")).write_bytes(write_table(rows))
        if args.mode == "score":
            save(run / "summary.json", summary)
            save(
                run / "configs/raw-sha256.json",
                {p.name: sha(p) for p in sorted((run / "raw").glob("*.npz"))},
            )
    else:
        if summary != read(run / "summary.json"):
            raise ValueError("Summary changed")
        if read(run / "configs/raw-sha256.json") != {
            p.name: sha(p) for p in sorted((run / "raw").glob("*.npz"))
        }:
            raise ValueError("Raw archive changed")
        for key, rows in tables.items():
            if write_table(rows) != (directory / (key + ".csv")).read_bytes():
                raise ValueError(f"Cannot reproduce {key}")
        if args.mode == "finalize":
            files = [
                Path(__file__).resolve(),
                HERE / "retrieval_diagnosis.py",
                *(ROOT / key for key in cfg["inputs_sha256"]),
                *(
                    HERE / p
                    for p in (
                        "one_pass_analysis.py",
                        "one_pass_cases.py",
                        "path_cases.py",
                        "path_metrics.py",
                        "path_analysis.py",
                    )
                ),
                *(MCP / p for p in ("relation_replay.py", "path_replay.py", "folder_request.py")),
                *(ROOT / "src/local_llm_benchmarks" / p for p in ("study.py", "periods.py")),
            ]
            if not (run / "source-manifest.json").exists():
                head = subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
                ).strip()
                dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT))
                save(
                    run / "source-manifest.json", {"git_commit": head, "git_dirty": dirty, "files": {}}
                )
            add_snapshot(run, files)
            m.update(status="complete", finished_at=now())
            save(run / "manifest.json", m)
    print(summary)


if __name__ == "__main__":
    main()
