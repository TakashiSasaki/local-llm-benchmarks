"""One-at-a-time retrieval with centroids estimated before receiving the test queries."""

import numpy as np

from many_bindings import codes_for, compress, exact_dot, factors, fixtures, materialize, normalized
from path_metrics import unit
from relation_cases import specifications, stem
from relation_embedding import projections


def independent_codes(test, seed):
    k = test.shape[1]
    rng = np.random.default_rng(seed + 481)
    used = {tuple(row) for row in test}
    calibration = []
    while len(calibration) < 256:
        row = rng.integers(0, 2, size=k, dtype=np.int8)
        if tuple(row) in used:
            continue
        calibration.append(row)
        used.add(tuple(row))
    return np.array(calibration).reshape(2, 128, k)


def domains(root):
    k, sides = fixtures(root, "new")
    if k != 24:
        raise ValueError("This follow-up has 24 orientation choices")
    rows = next(
        v["A"] for meta, v in specifications(root) if meta["layout"] == "crowded" and meta["depth"] == 3
    )
    changed = tuple(v[:48] + rows[-52:] for v in sides[1])
    if (
        any(len(set(v)) != 100 for v in changed)
        or len(set(changed[0][48:]) & set(sides[0][0][48:])) != 6
    ):
        raise ValueError("Background overlap changed")
    return [*sides, changed]


def gram_matrices(lookup, sides, seeds):
    f = [factors(lookup, side, 24) for side in sides]
    base = np.vstack([v[0] for v in f])
    content = base @ base.T
    yield "path_mean", 0, content, None
    exact = np.block([[exact_dot(a, b) for b in f] for a in f])
    yield "uncompressed", 0, exact, None
    for seed in seeds:
        x, y = projections(seed, 768)
        features = np.vstack([compress((a @ x) * (b @ y)) for _, a, b in f])
        covariance = features @ features.T
        yield "association", seed, covariance, None
        yield "combined", seed, content, covariance


def block(gram, other):
    if other is None:
        return gram
    z = np.zeros_like(gram)
    return np.block([[gram, z], [z, other]])


def vec(codes, side, g, h):
    n, k = codes.shape
    v = np.zeros((n, 3 * (k + 1)))
    start = side * (k + 1)
    v[:, start] = 1.0
    v[:, start + 1 : start + 1 + k] = codes
    content = normalized(v, g)
    if h is None:
        return content
    return np.hstack([content, normalized(v, h)]) / np.sqrt(2)


def explicit_tensor(lookup, paths):
    u = unit([lookup[p[1]] for p in paths])
    v = unit([lookup[stem(p[-1])] for p in paths])
    return unit(((u - u.mean(axis=0)).T @ (v - v.mean(axis=0))).ravel())


def replay_query(root, lookup, cfg, backend):
    codes, _ = codes_for(24, cfg)
    train = independent_codes(codes, cfg["seed"])
    foils = (codes[:, None, :] ^ np.eye(24, dtype=np.int8)[None, :, :]).reshape(-1, 24)
    sides = domains(root)
    arrays = {"calibration": train}
    summaries = []
    controls = []
    eps = cfg["margin"]
    for name, seed, g, h in gram_matrices(lookup, sides, cfg["seeds"]):
        kernel = block(g, h)
        table = [vec(codes, i, g, h) for i in (0, 1, 2)]
        neighbors = [vec(foils, i, g, h) for i in (0, 1, 2)]
        # The alias calibration group always uses the original 52 distractors.
        prior = [vec(train[j], j, g, h) for j in (0, 1)]
        if name == "uncompressed":
            for i, j in ((0, 1), (0, 2), (1, 2)):
                left = explicit_tensor(lookup, materialize(sides[i], codes[0]))
                right = explicit_tensor(lookup, materialize(sides[j], codes[1]))
                error = abs(float(left @ right - table[i][0] @ kernel @ table[j][1]))
                if error > 1e-10:
                    raise ValueError("Tensor shortcut differs from explicit covariance")
                controls.append({"backend": backend, "domain_a": i, "domain_b": j, "error": error})
        for layout, r in (("same", 1), ("changed", 2)):
            for direction, a, b in (("original_to_alias", 0, r), ("alias_to_original", r, 0)):
                left, right = table[a], table[b]
                center_index = right.mean(axis=0)
                for mode in ("raw", "index", "prior16", "prior128"):
                    if mode == "index":
                        ca = cb = center_index
                    elif mode.startswith("prior"):
                        count = int(mode[5:])
                        ca = prior[int(a > 0)][:count].mean(axis=0)
                        cb = prior[int(b > 0)][:count].mean(axis=0)
                    else:
                        ca = cb = 0
                    q = normalized(left - ca, kernel)
                    candidates = normalized(right - cb, kernel)
                    near = normalized(neighbors[b] - cb, kernel)
                    transformed = q @ kernel
                    matrix = transformed @ candidates.T
                    true = matrix.diagonal().copy()
                    np.fill_diagonal(matrix, -np.inf)
                    all_margins = true - matrix.max(axis=1)
                    strict = 1 + np.sum(matrix >= true[:, None] - eps, axis=1)
                    close_scores = np.einsum(
                        "ij,ikj->ik", transformed, near.reshape(len(codes), 24, -1)
                    )
                    near_margins = true[:, None] - close_scores
                    one = near_margins.min(axis=1)
                    wins = (near_margins > eps).sum(axis=1)
                    tag = {
                        "backend": backend,
                        "method": name,
                        "seed": seed,
                        "background": layout,
                        "direction": direction,
                        "center": mode,
                    }
                    summaries.append(
                        {
                            **tag,
                            "queries": len(codes),
                            "top1": int(np.sum(all_margins > eps)),
                            "top1_sign": int(np.sum(all_margins > 1e-12)),
                            "mrr": float(np.mean(1 / strict)),
                            "near_top1": int(np.sum(one > eps)),
                            "near_wins": int(wins.sum()),
                            "comparisons": int(near_margins.size),
                            "median_margin": float(np.median(all_margins)),
                            "median_near_margin": float(np.median(one)),
                        }
                    )
                    key = f"{name}_{seed}_{layout}_{direction}_{mode}"
                    arrays[key] = np.column_stack([true, all_margins, strict, one, wins, near_margins])
    return {"unknown-query": summaries, "tensor-checks": controls}, arrays
