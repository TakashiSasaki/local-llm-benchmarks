"""Retrieval between sets of 100 paths with 12–36 simultaneous, independent pairings.

All representations use the same codes. A code is an evaluation fixture; it is never
passed to the single-set encoder. Linear combinations below are checked against it.
"""

import numpy as np

from path_metrics import unit
from relation_cases import full_name, specifications, stem
from relation_embedding import AssociationEncoder

SPLITS = {
    "english": ("english",),
    "japanese": ("japanese",),
    "new": ("english", "japanese"),
    "all": ("original", "english", "japanese"),
}


def fixtures(root, split):
    choices = []
    for meta, variants in specifications(root):
        if meta["depth"] != 3 or meta["layout"] != "crowded" or meta["split"] not in SPLITS[split]:
            continue
        choices.append(variants)
    k = len(choices)
    if k not in (12, 24, 36):
        raise ValueError("Unknown pair count")
    sides = []
    for a, b in [("A", "B"), ("P", "Q")]:
        fillers = choices[0][a][2 : 2 + 100 - 2 * k]
        left = [p for v in choices for p in v[a][:2]] + fillers
        flipped = [p for v in choices for p in v[b][:2]] + fillers
        if len(set(left)) != 100 or len(set(flipped)) != 100:
            raise ValueError("Duplicates break set cardinality")
        if len(set(left + flipped[: 2 * k])) != 100 + 2 * k:
            raise ValueError("Alternatives must be disjoint")
        if any(p[0] != "files" for p in left) or any(
            p[2:-1] != ("archive", "public", "reports") for p in left[: 2 * k]
        ):
            raise ValueError("Only the files group may have nontrivial covariance")
        for i in range(2 * k):
            if left[i][:-1] != flipped[i][:-1] or left[i ^ 1][-1] != flipped[i][-1]:
                raise ValueError("Unexpected non-local swap")
        sides.append((left, flipped))
    return k, sides


def codes_for(k, cfg):
    rng = np.random.default_rng(cfg["seed"] + k)
    half = cfg["candidates"] // 2
    raw = rng.choice(2 ** (k - 1), size=half, replace=False)
    codes = ((raw[:, None] >> np.arange(k)) & 1).astype(np.int8)
    codes = np.concatenate([codes, 1 - codes])
    if len(np.unique(codes, axis=0)) != len(codes) or not (codes.sum(axis=0) == half).all():
        raise ValueError("Expect distinct and balanced assignment codes")
    perturb = {}
    for h in (1, 3, k // 2, k):
        other = codes.copy()
        for row in other:
            row[rng.choice(k, size=h, replace=False)] ^= 1
        if ((other != codes).sum(axis=1) != h).any():
            raise ValueError("Incorrect Hamming distance")
        perturb[h] = other
    return codes, perturb


def materialize(side, code):
    base, swap = side
    return [swap[i] if i < 2 * len(code) and code[i // 2] else row for i, row in enumerate(base)]


def factors(lookup, side, k):
    base, flipped = side
    raw = np.stack([lookup[full_name(p)] for p in base]).astype(np.float64)
    alternative = np.stack([lookup[full_name(p)] for p in flipped[: 2 * k]]).astype(np.float64)
    delta = (alternative - raw[: 2 * k]).reshape(k, 2, -1).sum(axis=1)
    complete = np.vstack([raw.sum(axis=0), delta])
    u = unit([lookup[p[1]] for p in base])
    v = unit([lookup[stem(p[-1])] for p in base])
    # Swapping y_i and y_j adds (x_i - x_j) tensor (y_j - y_i).
    left = np.vstack([u - u.mean(axis=0), u[: 2 * k : 2] - u[1 : 2 * k : 2]])
    right = np.vstack([v - v.mean(axis=0), v[1 : 2 * k : 2] - v[: 2 * k : 2]])
    return complete, left, right


def compress(f):
    return np.concatenate([f[:100].sum(axis=0, keepdims=True), f[100:]], axis=0)


def exact_dot(x, y):
    # <u tensor v, a tensor b> = <u,a> * <v,b>. No need to allocate 768**2 columns.
    return compress(compress((x[1] @ y[1].T) * (x[2] @ y[2].T)).T).T


def kernels(left, right):
    return left @ left.T, left @ right.T, right @ right.T


def normalized(c, g):
    norms = np.einsum("ij,ij->i", c @ g, c)
    if np.any(norms <= 1e-20) or not np.isfinite(norms).all():
        raise ValueError("Degenerate set feature")
    return c / np.sqrt(norms)[:, None]


def combine(g, h):
    return tuple(
        np.block([[a, np.zeros_like(a)], [np.zeros_like(a), b]]) for a, b in zip(g, h, strict=True)
    )


def basis_codes(codes, gram, auxiliary=None):
    rows = np.column_stack([np.ones(len(codes)), codes])
    result = normalized(rows, gram)
    if auxiliary is not None:
        result = np.hstack([result, normalized(rows, auxiliary)]) / np.sqrt(2.0)
    return result


def score_matrix(codes, foils, gram, extra=None):
    gg = gram if extra is None else combine(gram, extra)
    pools = []
    for j in (0, 2):
        a = [
            basis_codes(c, gram[j], extra[j] if extra is not None else None)
            for c in (codes, *foils.values())
        ]
        mean = a[0].mean(axis=0)
        pools.append((a, [normalized(x - mean, gg[j]) for x in a]))
    for n, normalization in enumerate(("raw", "centered")):
        left, right = pools[0][n], pools[1][n]
        pairwise = left[0] @ gg[1] @ right[0].T
        for direction, m, query, other, matrix in (
            ("original_to_alias", pairwise, left[0], right, gg[1]),
            ("alias_to_original", pairwise.T, right[0], left, gg[1].T),
        ):
            scores = {
                h: np.sum((query @ matrix) * o, axis=1) for h, o in zip(foils, other[1:], strict=True)
            }
            yield normalization, direction, m, scores


def rank_rows(labels, matrix, negatives, eps):
    best = matrix.diagonal()
    wrong = matrix.copy()
    np.fill_diagonal(wrong, -np.inf)
    margin = best - wrong.max(axis=1)
    rank = 1 + np.sum(wrong >= best[:, None] - eps, axis=1)
    raw_rank = 1 + np.sum(wrong >= best[:, None] - 1e-12, axis=1)
    row = {
        **labels,
        "queries": len(rank),
        "top1": int(np.sum(rank == 1)),
        "top10": int(np.sum(rank <= 10)),
        "mrr": float(np.mean(1 / rank)),
        "top1_sign": int(np.sum(raw_rank == 1)),
        "mrr_sign": float(np.mean(1 / raw_rank)),
        "median_rank": float(np.median(rank)),
        "median_margin": float(np.median(margin)),
        "match_cos": float(np.median(best)),
    }
    swaps = []
    for h, foil in negatives.items():
        d = best - foil
        swaps.append(
            {
                **labels,
                "changed_pairs": h,
                "queries": len(d),
                "wins": int(np.sum(d > eps)),
                "sign": int(np.sum(d > 1e-12)),
                "median_margin": float(np.median(d)),
            }
        )
    return (
        row,
        swaps,
        np.column_stack([best, margin, rank, raw_rank, *(best - x for x in negatives.values())]),
    )


def features(lookup, sides, k, seeds):
    left, right = [factors(lookup, s, k) for s in sides]
    baseline = kernels(left[0], right[0])
    yield "path_mean", 768, 0, baseline, None
    exact = (exact_dot(left, left), exact_dot(left, right), exact_dot(right, right))
    yield "uncompressed", 768**2, 0, exact, None
    from relation_embedding import projections

    for seed in seeds:
        u, v = projections(seed, 768)
        x, y = (compress((f[1] @ u) * (f[2] @ v)) for f in (left, right))
        compressed = kernels(x, y)
        yield "association", 768, seed, compressed, None
        yield "combined", 1536, seed, baseline, compressed


def evaluate(root, lookup, cfg, backend):
    rankings, swaps, validations = [], [], []
    arrays = {}
    for split in SPLITS:
        k, sides = fixtures(root, split)
        codes, perturb = codes_for(k, cfg)
        arrays[split + "_codes"] = codes
        arrays[split + "_foils"] = np.stack(list(perturb.values()))
        for name, d, seed, gram, extra in features(lookup, sides, k, cfg["seeds"]):
            key = f"{split}_{name}_{seed}"
            arrays[key + "_kernel"] = np.stack(gram if extra is None else combine(gram, extra))
            tag = {
                "backend": backend,
                "split": split,
                "pairs": k,
                "method": name,
                "dim": d,
                "seed": seed,
            }
            for norm, direction, matrix, negative in score_matrix(codes, perturb, gram, extra):
                labels = {**tag, "normalization": norm, "direction": direction}
                row, edits, detail = rank_rows(labels, matrix, negative, cfg["margin"])
                arrays[f"{key}_{norm}_{direction}"] = detail
                rankings.append(row)
                swaps.extend(edits)
                if norm != "raw" or direction != "original_to_alias" or name == "uncompressed":
                    continue
                # Check the kernel shortcut against ordinary encodings of whole sets.
                encoder = AssociationEncoder(lookup, seed or cfg["seeds"][0])
                for i, j in [(0, 0), (0, 1), (1, len(codes) // 2 + 1)]:
                    a = encoder.encode(materialize(sides[0], codes[i]))[name]
                    b = encoder.encode(materialize(sides[1], codes[j]))[name]
                    error = abs(float(a @ b - matrix[i, j]))
                    if error > 1e-10:
                        raise ValueError(f"Direct evaluation disagrees with kernel: {error}")
                    validations.append({**tag, "source": i, "candidate": j, "absolute_error": error})
    return {"rankings": rankings, "swaps": swaps, "checks": validations}, arrays
