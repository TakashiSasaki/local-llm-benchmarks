"""Explain which minimal directory–filename swaps dominate errors."""

import numpy as np

from path_metrics import cosine, unit
from relation_cases import stem
from unknown_query import domains


def diagnostics(root, lookup, backend, primary, followup, cfg):
    codes = primary["new_codes"]
    hamming = (codes[:, None] != codes[None, :]).sum(axis=-1)
    np.fill_diagonal(hamming, 25)
    nearest = hamming.min(axis=1)
    histogram = [
        {"backend": backend, "nearest_different_pairs": int(h), "queries": int((nearest == h).sum())}
        for h in sorted(set(nearest))
    ]
    sides = domains(root)
    features = []
    for i in range(24):
        x, y = [s[0][2 * i : 2 * i + 2] for s in sides[:2]]
        folders = [p[1] for p in x + y]
        stems = [stem(p[-1]) for p in x + y]

        def alignment(names):
            a, b, c, d = unit([lookup[n] for n in names])
            return float((a - b) @ (c - d)), cosine(a - b, c - d)

        d, cd = alignment(folders)
        f, cf = alignment(stems)
        features.append(
            {
                "backend": backend,
                "split": "english" if i < 12 else "japanese",
                "pair": i % 12,
                "directories": " / ".join(folders),
                "files": " / ".join(stems),
                "directory_delta_cos": cd,
                "file_delta_cos": cf,
                "swap_delta_cos": cd * cf,
                "swap_delta_inner": d * f,
            }
        )
    outcomes = []
    for method, seed in (("uncompressed", 0), ("association", cfg["seeds"][0]), ("path_mean", 0)):
        for center in ("raw", "prior128"):
            for direction in ("original_to_alias", "alias_to_original"):
                deltas = followup[f"{method}_{seed}_same_{direction}_{center}"][:, 5:]
                for i, row in enumerate(features):
                    outcomes.append(
                        {
                            **row,
                            "method": method,
                            "seed": seed,
                            "center": center,
                            "direction": direction,
                            "wins": int((deltas[:, i] > cfg["margin"]).sum()),
                            "queries": len(deltas),
                            "median_margin": float(np.median(deltas[:, i])),
                        }
                    )
    return {"hamming": histogram, "minimal-edits": outcomes}
