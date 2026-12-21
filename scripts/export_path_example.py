"""Export a 100-path model input and the original FP32 vectors from the period-012 archive."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "experiments/period-012/reports/examples"
SOURCE = "period-012-paths-20261221"


def example():
    run = ROOT / "runs" / SOURCE
    raw = run / "raw"
    index = json.loads((raw / "inputs.json").read_bytes())
    blocks = json.loads((run / "configs/blocks.json").read_bytes())
    ids = {
        i: r
        for i, r in enumerate(index["cases"])
        if r["case"] == "package" and r["variant"] in ("base", "reverse", "pair", "inside", "rotate")
    }
    paths = json.loads((ROOT / "datasets/path-sets/v1/package.json").read_bytes())["paths"]
    out = {}
    for name, info in blocks.items():
        if not name.startswith("closed-tree-"):
            continue
        f = raw / (name + ".npz")
        if hashlib.sha256(f.read_bytes()).hexdigest() != info["sha256"]:
            raise ValueError(f"Changed archive {name}")
        with np.load(f, allow_pickle=False) as a:
            for j, i in enumerate(a["ids"].tolist()):
                if i not in ids:
                    continue
                label = ids[i]["variant"]
                if label == "base" and paths != [index["elements"][t]["parts"] for t in ids[i]["ids"]]:
                    raise ValueError("Package input has changed")
                out[label] = {
                    "case_index": i,
                    "block": f.name,
                    "row": j,
                    "tokens": int(a["tokens"][j]),
                    "set": a["sets"][j, 0].tolist(),
                }
    if len(paths) != 100 or len(ids) != 5 or len(out) != 5:
        raise ValueError("Missing package variants")
    base = np.array(out["base"]["set"])
    for v in out.values():
        x = np.array(v["set"])
        if x.shape != (768,) or abs(np.linalg.norm(x) - 1) > 1e-5:
            raise ValueError("Expected 768 unit vector")
        v["l2_to_base"] = float(np.linalg.norm(x - base))
        v["cos_to_base"] = float(
            np.clip((x @ base) / (np.linalg.norm(x) * np.linalg.norm(base)), -1, 1)
        )
    return {
        "paths.json": paths,
        "embedding.json": out["base"]["set"],
        "comparisons.json": {
            "run": SOURCE,
            "method": "closed",
            "pooling": "unit mean of normalized path means",
            "zero_based": True,
            "variants": out,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    files = example()
    if not args.check:
        args.output.mkdir(parents=True, exist_ok=True)
    for name, x in files.items():
        path = args.output / name
        text = json.dumps(x, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        if args.check:
            if path.read_text(encoding="utf8") != text:
                raise ValueError(f"Example changed: {path}")
        else:
            path.write_text(text, encoding="utf8", newline="\n")
    for k, v in files["comparisons.json"]["variants"].items():
        print(k, v["tokens"], v["l2_to_base"], v["cos_to_base"])


if __name__ == "__main__":
    main()
