"""Recalculate the period-012 tables from local evidence. Never invokes a model or MCP."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from local_llm_benchmarks.study import load, validate_run

DIRECT = "benchmarks/embedding_study"
PLUGIN = "integrations/embedding-mcp/scripts"
RECIPES = {
    "mcp": ("period-012-embedding-mcp-paths-20261221", PLUGIN, "path_replay.py"),
    "recheck": ("period-012-embedding-mcp-recheck-20261221", PLUGIN, "path_recheck.py"),
    "relations": ("period-012-component-binding-20261221", PLUGIN, "relation_replay.py"),
    "masks": ("period-012-paths-20261221", DIRECT, "path_analysis.py"),
    "one-pass": ("period-012-association-one-pass-20261221", DIRECT, "one_pass_analysis.py"),
    "retrieval": ("period-012-path-retrieval-20261221", DIRECT, "retrieval_analysis.py"),
    "joint": ("period-012-joint-paths-20261221", DIRECT, "joint_analysis.py"),
    "readout": ("period-012-set-readout-20261221", DIRECT, "readout_analysis.py"),
    "triples": ("period-012-sequence-triples-20261221", DIRECT, "triple_analysis.py"),
    "siblings": ("period-012-sibling-depth-20261221", DIRECT, "sibling_analysis.py"),
    "transfer": ("period-012-sense-transfer-20261221", DIRECT, "transfer_analysis.py"),
}


def check_fixtures():
    folder = ROOT / "datasets/path-sets"
    entries = load(folder / "manifest.json")["sha256"]
    for name, digest in entries.items():
        if hashlib.sha256((folder / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Fixture changed: {name}")
    return len(entries)


def check_run(name):
    run_id, folder, script = RECIPES[name]
    run = ROOT / "runs" / run_id
    manifest = validate_run(run)
    if manifest["status"] != "complete" or not (run / "source-manifest.json").is_file():
        raise ValueError(f"Missing complete evidence for {run_id}")
    env = {**os.environ, "PYTHONUTF8": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
    command = [sys.executable, "-B", str(ROOT / folder / script), "--run", run_id, "--mode", "verify"]
    subprocess.run(command, check=True, cwd=ROOT, env=env, stdout=subprocess.DEVNULL)
    print(f"verified {run_id} ({manifest['kind']})", flush=True)
    return len(list((run / "summaries").glob("*.csv")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", choices=tuple(RECIPES))
    args = parser.parse_args()
    fixtures = check_fixtures()
    names = args.only or RECIPES
    tables = sum(check_run(key) for key in names)
    print(
        json.dumps(
            {"runs": len(names), "fixtures": fixtures, "csv_tables": tables, "fresh_inference": False}
        )
    )


if __name__ == "__main__":
    main()
